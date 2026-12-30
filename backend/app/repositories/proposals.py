"""Transactional persistence and review of Agent-authored proposals."""
from __future__ import annotations

import builtins
import json

from fastapi import HTTPException
from sqlalchemy import case, func, select, update
from sqlalchemy.orm import Session

from backend.app.models import AgentProfile, Chapter, Entity, Note, Novel, Proposal, ProposalReanalysis, Run, Task
from backend.app.repositories.mutations import affected_rows
from backend.app.repositories.writing import record_values
from backend.app.schemas.proposals import ProposalAction, ProposalCreate, ProposalDecision, ProposalEvidence
from backend.app.schemas.writing import ChapterPatch, EntityUpdate
from backend.app.services.rejected_suggestions import ensure_new_suggestion


class ProposalRepository:
    def __init__(self, session: Session, identifier, now, audit, chapters, entities, decisions):
        self.session = session
        self.identifier = identifier
        self.now = now
        self.audit = audit
        self.chapters = chapters
        self.entities = entities
        self.decisions = decisions

    def get(self, proposal_id: str) -> Proposal:
        proposal = self.session.get(Proposal, proposal_id)
        if proposal is None:
            raise HTTPException(404, "提案不存在，或已被删除。")
        return proposal

    def target(self, proposal: Proposal) -> Chapter | Entity:
        target = (self.session.get(Entity, proposal.entity_id) if proposal.entity_id is not None
                  else self.session.get(Chapter, proposal.chapter_id))
        if target is None or target.novel_id != proposal.novel_id:
            raise HTTPException(409, "提案目标已不可用。")
        return target

    def view(self, proposal: Proposal | str) -> dict:
        if isinstance(proposal, str):
            proposal = self.get(proposal)
        result = record_values(proposal)
        result["evidence"] = json.loads(result.pop("evidence_json"))
        target = self.target(proposal)
        result["target_type"] = {"chapter_body": "chapter", "character_content": "character",
                                 "world_content": "world"}[proposal.change_type]
        result["target_title"] = target.title if isinstance(target, Chapter) else target.name
        result["current_revision"] = target.revision
        result["is_stale"] = target.revision != proposal.base_revision or target.content != proposal.original_content
        return result

    def list(self, novel_id: str, status: str | None = None) -> list[dict]:
        if self.session.get(Novel, novel_id) is None:
            raise HTTPException(404, "作品不存在，或已被删除。")
        statement = select(Proposal).where(Proposal.novel_id == novel_id)
        if status:
            statement = statement.where(Proposal.status == status)
        rows = self.session.scalars(statement.order_by(Proposal.created_at.desc(), Proposal.id.desc()).limit(200))
        return [self.view(item) for item in rows]

    def inbox(self, novel_id: str, status: str | None, offset: int, limit: int) -> dict:
        if self.session.get(Novel, novel_id) is None:
            raise HTTPException(404, "作品不存在，或已被删除。")
        scope = Proposal.novel_id == novel_id
        counts = dict(self.session.execute(select(Proposal.status, func.count()).where(scope).group_by(Proposal.status)).all())
        statement = select(Proposal.id, Proposal.title, Proposal.change_type, Proposal.agent_name, Proposal.status, Proposal.created_at).where(scope)
        if status:
            statement = statement.where(Proposal.status == status)
        rows = self.session.execute(statement.order_by(Proposal.created_at.desc(), Proposal.id.desc()).offset(offset).limit(limit))
        return {
            "items": [dict(row) for row in rows.mappings()], "pending_count": counts.get("pending", 0),
            "total": counts.get(status, 0) if status else sum(counts.values()),
        }

    def detail(self, proposal_id: str, novel_id: str) -> dict:
        proposal = self.get(proposal_id)
        if proposal.novel_id != novel_id:
            raise HTTPException(404, "当前作品中不存在此提案。")
        result = self.view(proposal)
        target = self.target(proposal)
        if isinstance(target, Chapter):
            result["chapter_title"] = target.title
        else:
            result["entity_kind"] = target.kind
            result["archived"] = target.status == "已归档"
            result["category_changed"] = (target.kind == "角色") != (result["target_type"] == "character")
        if result["is_stale"] and proposal.status == "pending":
            result["current_content"] = target.content
        latest = self.latest_review(proposal_id)
        if latest:
            run = self.session.get(Run, latest.run_id)
            if run is None or run.novel_id != novel_id:
                raise HTTPException(409, "重新分析记录与当前作品不匹配。")
            task = run.tasks[0] if len(run.tasks) == 1 else None
            result["reanalysis"] = {
                "run_id": run.id, "status": run.status, "target_revision": latest.target_revision,
                "replacement_id": latest.replacement_id, "created_at": latest.created_at,
                "output": task.output if task and task.status == "completed" and run.status == "completed" else None,
                "error": task.error if task else None,
            }
        return result

    def latest_review(self, proposal_id: str) -> ProposalReanalysis | None:
        return self.session.scalar(select(ProposalReanalysis).where(
            ProposalReanalysis.proposal_id == proposal_id,
        ).order_by(ProposalReanalysis.created_at.desc(), ProposalReanalysis.run_id.desc()).limit(1))

    def sources(self, novel_id: str, role: str = "writer") -> builtins.list[dict]:
        if self.session.get(Novel, novel_id) is None:
            raise HTTPException(404, "作品不存在，或已被删除。")
        context = case((func.json_valid(Run.context_json), Run.context_json), else_="null")
        rows = self.session.execute(select(Task, Run).join(Run, Task.run_id == Run.id).where(
            Run.novel_id == novel_id, Run.mode == "model", Run.status == "completed",
            func.json_type(context) == "object", func.json_type(context, "$.proposal_review").is_(None),
            # One world task can advise either category. Keep bound entries
            # out of the other category's composer. Preserve the writer API.
            (Task.role != "world") | func.json_extract(context, "$.tool_request.task_id").is_distinct_from(Task.id),
            Task.role == role, Task.status == "completed",
            Task.output != "",
        ).order_by(Run.created_at.desc(), Task.position, Task.id).limit(30))
        return [{
            "task_id": task.id, "run_id": run.id, "prompt": run.prompt[:160],
            "agent_name": self._agent_identity(task)[1], "output_preview": task.output.strip()[:240],
            "finished_at": task.finished_at,
        } for task, run in rows if task.output.strip()]

    @staticmethod
    def _agent_identity(task) -> tuple[str | None, str]:
        try:
            snapshot = json.loads(task.agent_profile_snapshot_json or "{}")
        except (TypeError, ValueError):
            snapshot = {}
        if not isinstance(snapshot, dict):
            snapshot = {}
        agent_id = snapshot.get("id")
        agent_name = snapshot.get("name")
        return (
            agent_id if isinstance(agent_id, str) and agent_id else None,
            agent_name if isinstance(agent_name, str) and agent_name.strip() else task.role,
        )

    def create(self, novel_id: str, target_id: str, payload: ProposalCreate, *, entity=False, review=None,
               tool_permit=None) -> dict:
        locked = self.session.execute(update(Novel).where(Novel.id == novel_id).values(updated_at=Novel.updated_at))
        if not affected_rows(locked):
            raise HTTPException(404, "作品不存在，或已被删除。")
        target: Entity | Chapter | None = (self.session.get(Entity, target_id) if entity
                                          else self.session.get(Chapter, target_id))
        if target is None or target.novel_id != novel_id:
            raise HTTPException(404, "提案目标不属于当前作品，或已被删除。")
        if target.revision != payload.target_revision:
            raise HTTPException(409, "提案目标已变化，请刷新并比较最新内容后再创建提案。")
        evidence_items = list(payload.evidence)
        if isinstance(target, Entity):
            if target.status == "已归档":
                raise HTTPException(409, "已归档设定不能提交提案。")
            if len(payload.suggested_content) > 20000 or len(evidence_items) > 99:
                raise HTTPException(422, "设定说明最多 20000 字，最多附加 99 条证据。")
            target_type = "character" if target.kind == "角色" else "world"
            change_type = target_type + "_content"
            evidence_items.insert(0, ProposalEvidence(source_type="entity", source_id=target.id, label="提案目标设定"))
        else:
            target_type, change_type = "chapter", "chapter_body"
        task = self.session.get(Task, payload.task_id)
        if task is None:
            raise HTTPException(404, "来源任务不存在，或已被删除。")
        run = self.session.get(Run, task.run_id)
        if run is None or run.novel_id != novel_id:
            raise HTTPException(422, "来源任务必须属于当前作品。")
        try:
            context = json.loads(run.context_json)
        except (TypeError, ValueError):
            context = None
        if not isinstance(context, dict):
            raise HTTPException(409, "来源任务缺少有效的上下文快照。")
        if "proposal_review" in context and (review is None or review.run_id != run.id):
            raise HTTPException(409, "请在原提案中核对重新分析结果后创建替代提案。")
        grant = context.get("tool_request")
        if entity and isinstance(grant, dict) and grant.get("task_id") == task.id:
            if tool_permit is None or tool_permit.metadata() != grant:
                raise HTTPException(409, "此任务已绑定单次提案授权，不能再用作手动提案来源。")
        required_role = "world" if entity else "writer"
        if (run.mode != "model" or task.role != required_role or run.status != "completed"
                or task.status != "completed" or not task.output.strip()):
            raise HTTPException(409, f"请使用模型模式下已完成且包含产物的 {required_role} 任务。")
        source: Chapter | Entity | Note | Task | None
        for evidence in payload.evidence:
            if evidence.source_type == "chapter":
                source = self.session.get(Chapter, evidence.source_id)
                if source is None or source.novel_id != novel_id:
                    raise HTTPException(422, "提案证据章节必须属于当前作品。")
                if evidence.excerpt and evidence.excerpt not in source.content:
                    raise HTTPException(422, "提案章节证据摘录必须存在于当前章节正文中。")
            elif evidence.source_type == "entity":
                source = self.session.get(Entity, evidence.source_id)
                if source is None or source.novel_id != novel_id:
                    raise HTTPException(422, "提案证据设定必须属于当前作品。")
                if evidence.excerpt and evidence.excerpt not in source.content:
                    raise HTTPException(422, "提案设定证据摘录必须存在于来源内容中。")
            elif evidence.source_type == "note":
                source = self.session.get(Note, evidence.source_id)
                if source is None or source.novel_id != novel_id:
                    raise HTTPException(422, "提案证据灵感必须属于当前作品。")
                if evidence.excerpt and evidence.excerpt not in source.content:
                    raise HTTPException(422, "提案灵感证据摘录必须存在于来源内容中。")
            elif evidence.source_type == "task":
                source = self.session.get(Task, evidence.source_id)
                source_run = self.session.get(Run, source.run_id) if source is not None else None
                if source is None or source_run is None or source_run.novel_id != novel_id:
                    raise HTTPException(422, "提案证据任务必须属于当前作品。")
                if evidence.excerpt and evidence.excerpt not in source.output:
                    raise HTTPException(422, "提案任务证据摘录必须存在于来源产物中。")
        ensure_new_suggestion(self.session, novel_id, target_id, payload.suggested_content, evidence_items,
                              target_type=target_type)
        agent_id, agent_name = self._agent_identity(task)
        if agent_id and self.session.get(AgentProfile, agent_id) is None:
            agent_id = None
        stamp = self.now()
        proposal = Proposal(
            id=self.identifier("proposal"), novel_id=novel_id,
            chapter_id=None if entity else target_id, entity_id=target_id if entity else None,
            task_id=task.id, agent_profile_id=agent_id, agent_name=agent_name or task.role,
            title=payload.title, change_type=change_type, reason=payload.reason,
            original_content=target.content, suggested_content=payload.suggested_content,
            evidence_json=json.dumps([item.model_dump() for item in evidence_items], ensure_ascii=False),
            base_revision=target.revision, status="pending", created_at=stamp, updated_at=stamp,
        )
        self.session.add(proposal)
        self.session.flush()
        self.audit.record("proposal.created", "proposal", proposal.id, {
            "novel_id": novel_id, ("entity_id" if entity else "chapter_id"): target_id, "task_id": task.id,
            "base_revision": target.revision,
        })
        return self.view(proposal)

    def decide(self, proposal_id: str, payload: ProposalDecision) -> dict:
        # Serialize before creating a history row. Concurrent decisions must
        # see the committed proposal/revision, not collide on snapshot insert.
        self.session.execute(update(Proposal).where(Proposal.id == proposal_id).values(updated_at=Proposal.updated_at))
        self.session.expire_all()
        proposal = self.get(proposal_id)
        if proposal.status != "pending":
            raise HTTPException(409, "此提案已处理，不能重复审批。")
        decision = payload.decision
        reason = payload.reason
        target = self.target(proposal)
        if (target.revision != payload.target_revision or target.revision != proposal.base_revision
                or target.content != proposal.original_content):
            raise HTTPException(409, "提案目标已变化。请重新比较当前版本后再创建新提案。")
        accepted = proposal.suggested_content if decision == "approve" else payload.content
        if accepted is None or not accepted.strip() or accepted == target.content:
            raise HTTPException(422, "最终稿为空或与当前内容相同，无需创建新版本。")
        if isinstance(target, Entity):
            if target.status == "已归档" or (target.kind == "角色") != (proposal.change_type == "character_content"):
                raise HTTPException(409, "目标已归档或类别发生变化，请重新核对设定。")
            if len(accepted) > 20000:
                raise HTTPException(422, "设定说明不能超过 20000 字。")
            self.entities.update(target.id, EntityUpdate(
                name=target.name, kind=target.kind, content=accepted, revision=proposal.base_revision,
            ))
        else:
            chapter_payload = ChapterPatch.model_validate({
                "title": target.title, "content": accepted, "status": target.status,
                "revision": proposal.base_revision, "source": "agent",
                "summary": {"approve": "批准 Agent 正文提案", "revise": "修改后批准 Agent 正文提案",
                            "partial": "部分接受 Agent 正文提案"}[decision],
            })
            self.chapters.update(target.id, chapter_payload, action="proposal.applied")
        return self._finish_without_apply(
            proposal, "approved" if decision == "approve" else "revised",
            decision, reason, accepted_content=accepted,
        )

    def act(self, proposal_id: str, payload: ProposalAction) -> dict:
        proposal = self.get(proposal_id)
        if proposal.status != "pending":
            raise HTTPException(409, "此提案已处理，不能重复操作。")
        stamp = self.now()
        if payload.decision == "reanalyse":
            changed = self.session.execute(update(Proposal).where(
                Proposal.id == proposal.id, Proposal.status == "pending",
            ).values(
                reanalysis_count=Proposal.reanalysis_count + 1,
                reanalysis_requested_at=stamp, decision_type=payload.decision,
                decision_reason=payload.reason, updated_at=stamp,
            ).execution_options(synchronize_session=False))
            if affected_rows(changed) != 1:
                raise HTTPException(409, "提案已在其他窗口处理，请刷新后查看。")
            self.session.expire(proposal)
            self.audit.record("proposal.reanalysis_requested", "proposal", proposal.id, {
                "task_id": proposal.task_id, "reanalysis_count": proposal.reanalysis_count,
            })
            self.session.flush()
            return self.view(proposal)
        status = {"reject": "rejected", "cancel": "cancelled", "supersede": "superseded"}[payload.decision]
        return self._finish_without_apply(proposal, status, payload.decision, payload.reason)

    def _finish_without_apply(self, proposal, status, decision, reason, accepted_content=None):
        stamp = self.now()
        changed = self.session.execute(update(Proposal).where(
            Proposal.id == proposal.id, Proposal.status == "pending",
        ).values(
            status=status, decision_type=decision, decision_reason=reason,
            accepted_content=accepted_content, updated_at=stamp, decided_at=stamp,
        ).execution_options(synchronize_session=False))
        if affected_rows(changed) != 1:
            raise HTTPException(409, "提案已在其他窗口处理，请刷新后查看。")
        self.session.expire(proposal)
        self.audit.record("proposal." + decision, "proposal", proposal.id, {
            "novel_id": proposal.novel_id,
            "status": status, **({"entity_id": proposal.entity_id} if proposal.entity_id else {"chapter_id": proposal.chapter_id}),
            "base_revision": proposal.base_revision,
            "result_revision": proposal.base_revision + 1 if accepted_content is not None else None,
        })
        self.session.flush()
        result = self.view(proposal)
        if status != "cancelled":
            self.decisions.from_proposal(result)
        return result
