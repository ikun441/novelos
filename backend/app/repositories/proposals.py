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
from backend.app.schemas.proposals import ProposalAction, ProposalCreate, ProposalDecision
from backend.app.schemas.writing import ChapterPatch
from backend.app.services.rejected_suggestions import ensure_new_suggestion


class ProposalRepository:
    def __init__(self, session: Session, identifier, now, audit, chapters, decisions):
        self.session = session
        self.identifier = identifier
        self.now = now
        self.audit = audit
        self.chapters = chapters
        self.decisions = decisions

    def get(self, proposal_id: str) -> Proposal:
        proposal = self.session.get(Proposal, proposal_id)
        if proposal is None:
            raise HTTPException(404, "提案不存在，或已被删除。")
        return proposal

    def view(self, proposal: Proposal | str) -> dict:
        if isinstance(proposal, str):
            proposal = self.get(proposal)
        result = record_values(proposal)
        result["evidence"] = json.loads(result.pop("evidence_json"))
        chapter = self.session.get(Chapter, proposal.chapter_id)
        result["current_revision"] = chapter.revision if chapter is not None else None
        result["is_stale"] = chapter is None or chapter.revision != proposal.base_revision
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
        statement = select(Proposal.id, Proposal.title, Proposal.agent_name, Proposal.status, Proposal.created_at).where(scope)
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
        chapter = self.session.get(Chapter, proposal.chapter_id)
        if chapter is None or chapter.novel_id != novel_id:
            raise HTTPException(409, "目标章节已不可用。")
        result["chapter_title"] = chapter.title
        if result["is_stale"] and proposal.status == "pending":
            result["current_content"] = chapter.content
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

    def sources(self, novel_id: str) -> builtins.list[dict]:
        if self.session.get(Novel, novel_id) is None:
            raise HTTPException(404, "作品不存在，或已被删除。")
        context = case((func.json_valid(Run.context_json), Run.context_json), else_="null")
        rows = self.session.execute(select(Task, Run).join(Run, Task.run_id == Run.id).where(
            Run.novel_id == novel_id, Run.mode == "model", Run.status == "completed",
            func.json_type(context) == "object", func.json_type(context, "$.proposal_review").is_(None),
            Task.role == "writer", Task.status == "completed",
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

    def create(self, novel_id: str, chapter_id: str, payload: ProposalCreate, *, review=None) -> dict:
        locked = self.session.execute(update(Novel).where(Novel.id == novel_id).values(updated_at=Novel.updated_at))
        if not affected_rows(locked):
            raise HTTPException(404, "作品不存在，或已被删除。")
        chapter = self.session.get(Chapter, chapter_id)
        task = self.session.get(Task, payload.task_id)
        if chapter is None or chapter.novel_id != novel_id:
            raise HTTPException(404, "目标章节不属于当前作品，或已被删除。")
        if chapter.revision != payload.target_revision:
            raise HTTPException(409, "目标章节已变化，请刷新并比较最新正文后再创建提案。")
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
        if (run.mode != "model" or task.role != "writer" or run.status != "completed"
                or task.status != "completed" or not task.output.strip()):
            raise HTTPException(409, "只有模型模式下已完成且包含产物的 writer 任务可以创建章节提案。")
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
        ensure_new_suggestion(self.session, novel_id, chapter_id, payload.suggested_content, payload.evidence)
        agent_id, agent_name = self._agent_identity(task)
        if agent_id and self.session.get(AgentProfile, agent_id) is None:
            agent_id = None
        stamp = self.now()
        proposal = Proposal(
            id=self.identifier("proposal"), novel_id=novel_id, chapter_id=chapter_id,
            task_id=task.id, agent_profile_id=agent_id, agent_name=agent_name or task.role,
            title=payload.title, change_type="chapter_body", reason=payload.reason,
            original_content=chapter.content, suggested_content=payload.suggested_content,
            evidence_json=json.dumps([item.model_dump() for item in payload.evidence], ensure_ascii=False),
            base_revision=chapter.revision, status="pending", created_at=stamp, updated_at=stamp,
        )
        self.session.add(proposal)
        self.session.flush()
        self.audit.record("proposal.created", "proposal", proposal.id, {
            "novel_id": novel_id, "chapter_id": chapter_id, "task_id": task.id,
            "base_revision": chapter.revision,
        })
        return self.view(proposal)

    def decide(self, proposal_id: str, payload: ProposalDecision) -> dict:
        proposal = self.get(proposal_id)
        if proposal.status != "pending":
            raise HTTPException(409, "此提案已处理，不能重复审批。")
        decision = payload.decision
        reason = payload.reason
        chapter = self.session.get(Chapter, proposal.chapter_id)
        if chapter is None or chapter.novel_id != proposal.novel_id:
            raise HTTPException(409, "提案目标章节已不存在，无法安全应用。")
        if chapter.revision != payload.target_revision or chapter.revision != proposal.base_revision:
            raise HTTPException(409, "目标章节已变化。请重新比较当前正文后再创建新提案或重新整理内容。")
        accepted = proposal.suggested_content if decision == "approve" else payload.content
        if accepted is None:
            raise HTTPException(422, "请提供要写入的最终正文。")
        if accepted == chapter.content:
            raise HTTPException(422, "最终稿与当前章节相同，无需创建新版本。")
        chapter_payload = ChapterPatch.model_validate({
            "title": chapter.title, "content": accepted, "status": chapter.status,
            "revision": proposal.base_revision, "source": "agent",
            "summary": {"approve": "批准 Agent 正文提案", "revise": "修改后批准 Agent 正文提案",
                        "partial": "部分接受 Agent 正文提案"}[decision],
        })
        self.chapters.update(chapter.id, chapter_payload, action="proposal.applied")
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
            "status": status, "chapter_id": proposal.chapter_id,
            "base_revision": proposal.base_revision,
            "result_revision": proposal.base_revision + 1 if accepted_content is not None else None,
        })
        self.session.flush()
        result = self.view(proposal)
        if status != "cancelled":
            self.decisions.from_proposal(result)
        return result
