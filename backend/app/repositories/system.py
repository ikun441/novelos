import json
from datetime import timedelta

from fastapi import HTTPException
from sqlalchemy import Insert, Update, func, select, true, update
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import selectinload

from backend.app.models import AgentProfile, AgentProvider, AgentTeam, AgentTeamMember, Chapter, Entity, Novel, Run, Setting, Task, WritingLog
from backend.app.repositories.agent_project_memory import check_project_memory, freeze_project_memory, reconcile_recipients
from backend.app.repositories.agent_task_memory import bind_task_memory, check_task_memory
from backend.app.repositories.mutations import affected_rows
from backend.app.repositories.writing import record_values
from backend.app.schemas.writing import RunContextSelection
from backend.app.services.agent_capabilities import profile_capabilities
from backend.app.services.agent_team_snapshot import team_dependencies, validate_team_recovery_state
from backend.app.services.agent_tools import bind_tool, check_tool, tool_receipt
from backend.app.services.profile import DEFAULT_PROFILE
from backend.app.services.proposal_reanalysis import check_entity_review
from backend.app.services.run_context import research_sources, resolve_run_context
from backend.app.services.map_context import check_map_access, freeze_map_access
from backend.app.services.version_context import check_version_access, freeze_version_access
from backend.app.services.story_context import check_story_access, freeze_story_access


class SettingsRepository:
    def __init__(self, session, now, audit):
        self.session = session
        self.now = now
        self.audit = audit

    def values(self):
        return dict(self.session.execute(select(Setting.key, Setting.value)).all())

    def save(self, changes):
        for key, value in changes.items():
            statement = insert(Setting).values(key=key, value=value)
            self.session.execute(statement.on_conflict_do_update(
                index_elements=[Setting.key], set_={"value": statement.excluded.value}
            ))
        if {"base_url", "model", "api_format"}.intersection(changes):
            reconcile_recipients(self.session, self.audit, self.now(), AgentProfile.provider_id.is_(None))


class ProfileRepository:
    def __init__(self, session, audit):
        self.session = session
        self.audit = audit

    def get(self):
        setting = self.session.get(Setting, "author_profile")
        return json.loads(setting.value) if setting else dict(DEFAULT_PROFILE)

    def update(self, nickname, avatar, expected_revision):
        setting = self.session.get(Setting, "author_profile")
        current = json.loads(setting.value) if setting else dict(DEFAULT_PROFILE)
        if current["revision"] != expected_revision:
            raise HTTPException(409, "作者资料已在其他窗口更新，请刷新后重试。")
        result = {"nickname": nickname, "avatar_url": avatar, "revision": expected_revision + 1}
        value = json.dumps(result, ensure_ascii=False)
        statement: Insert | Update
        if setting is None:
            statement = insert(Setting).values(key="author_profile", value=value).on_conflict_do_nothing(
                index_elements=[Setting.key],
            )
        else:
            statement = update(Setting).where(
                Setting.key == "author_profile", Setting.value == setting.value
            ).values(value=value).execution_options(synchronize_session=False)
        if affected_rows(self.session.execute(statement)) != 1:
            raise HTTPException(409, "作者资料已在其他窗口更新，请刷新后重试。")
        if setting is not None:
            self.session.expire(setting)
        self.audit.record("profile.updated", "profile", "author", {"revision": result["revision"]})
        return result


class RunRepository:
    def __init__(self, session, identifier, now, audit):
        self.session = session
        self.identifier = identifier
        self.now = now
        self.audit = audit

    def get(self, run_id):
        run = self.session.get(Run, run_id, populate_existing=True)
        if run is None:
            raise HTTPException(404, "内容不存在，或已被删除。")
        return run

    def view(self, run, include_context_payload=False):
        if isinstance(run, str):
            run = self.get(run)
        result = record_values(run)
        try:
            context_data = json.loads(result.pop("context_json", "{}") or "{}")
        except (TypeError, ValueError):
            context_data = {}
        if not isinstance(context_data, dict):
            context_data = {}
        preview = context_data.get("preview")
        result["context"] = preview if isinstance(preview, dict) and preview.get("selected") else None
        team_snapshot = context_data.get("agent_team")
        result["agent_team"] = team_snapshot if isinstance(team_snapshot, dict) else None
        result["is_proposal_review"] = context_data.get("proposal_review") is True
        result["task_memory_requested"] = "task_memory_targets" in context_data
        if "tool_request" in context_data:
            result["agent_tool"] = tool_receipt(context_data, run.status)
        result["team_parallel"] = isinstance(team_snapshot, dict) and team_snapshot.get("team_parallel") is True
        if include_context_payload:
            result["_context_payload"] = context_data.get("included", [])
            result["_story_recipients"] = context_data.get("story_recipients")
            result["_map_recipients"] = context_data.get("map_recipients")
            result["_version_recipients"] = context_data.get("version_recipients")
            result["_workspace_model_config"] = context_data.get("workspace_model")
            result["_project_memory_grants"] = context_data.get("project_memory_grants", {})
            result["_task_memory_targets"] = context_data.get("task_memory_targets", [])
            result["_tool_request"] = context_data.get("tool_request")
            result["_tool_result"] = context_data.get("tool_result")
        result["resumed_as_id"] = self.session.scalar(select(Run.id).where(
            Run.resumed_from_id == run.id
        ))
        result["can_resume"] = bool(
            run.status == "interrupted" and run.recovery_supported
            and not run.images_requested and not result["task_memory_requested"] and "tool_request" not in context_data
            and not run.applied and not result["resumed_as_id"]
        )
        tasks = []
        for task in sorted(run.tasks, key=lambda item: item.position):
            task_data = record_values(task)
            snapshot_json = task_data.pop("agent_profile_snapshot_json", None)
            if snapshot_json:
                try:
                    snapshot = json.loads(snapshot_json)
                except (TypeError, ValueError):
                    snapshot = None
                if isinstance(snapshot, dict):
                    task_data["agent_profile"] = {
                        key: snapshot.get(key) for key in ("id", "name", "role", "revision")
                    }
                    if include_context_payload:
                        task_data["_agent_profile_config"] = snapshot
            tasks.append(task_data)
        return result | {
            "tasks": tasks
        }

    def recent(self, limit=30):
        runs = self.session.scalars(
            select(Run).options(selectinload(Run.tasks)).order_by(Run.created_at.desc()).limit(limit)
        )
        return [self.view(run) for run in runs]

    def for_character(self, character_id, limit=50):
        runs = self.session.scalars(
            select(Run).options(selectinload(Run.tasks))
            .where(Run.character_id == character_id)
            .order_by(Run.created_at.desc(), Run.id.desc()).limit(limit)
        )
        return [self.view(run) for run in runs]

    def create(self, payload, mode, model_settings=None, *, review_suggestion=None, review_reason=None,
               available_provider_ids=frozenset()):
        if payload.task_memories:
            raise HTTPException(422, "含任务记忆时必须通过协作入口派发。")
        if payload.tool_request:
            raise HTTPException(422, "工具授权必须通过协作入口派发。")
        result, _, _ = self.enqueue(
            payload, mode, model_settings, review_suggestion=review_suggestion, review_reason=review_reason,
            available_provider_ids=available_provider_ids,
        )
        return result

    def enqueue(self, payload, mode, model_settings=None, *, review_suggestion=None, review_reason=None,
                available_provider_ids=frozenset()):
        character_id = getattr(payload, "character_id", None)
        if payload.task_memories and (mode != "model" or character_id is not None or review_suggestion is not None):
            raise HTTPException(403, "任务记忆仅用于固定角色或团队模型协作。")
        if character_id:
            character = self.session.get(Entity, character_id)
            if character is None or character.kind != "角色" or character.novel_id != payload.novel_id:
                raise HTTPException(422, "分析人物必须属于当前作品。")
        locked = affected_rows(self.session.execute(update(Novel).where(Novel.id == payload.novel_id).values(
            updated_at=Novel.updated_at
        )))
        if locked != 1:
            raise HTTPException(404, "内容不存在，或已被删除。")
        context = resolve_run_context(
            self.session, payload.novel_id, payload.context, for_run=True,
            character_id=character_id, review_suggestion=review_suggestion,
        )
        active = self.session.scalar(select(Run.id).where(
            Run.novel_id == payload.novel_id, Run.status.in_(("running", "queued"))
        ).limit(1))
        if active:
            raise HTTPException(409, "该作品已有协作进行中，请等待完成或取消。")
        stamp = self.now()
        team = None
        team_members = []
        if payload.team_id:
            if payload.agent_profile_ids:
                raise HTTPException(422, "使用 Agent 团队时，请清除单独的角色档案选择。")
            team = self.session.scalar(select(AgentTeam).options(
                selectinload(AgentTeam.members).selectinload(AgentTeamMember.profile)
            ).where(AgentTeam.id == payload.team_id, AgentTeam.novel_id == payload.novel_id))
            if team is None:
                raise HTTPException(404, "此作品中不存在该 Agent 团队。")
            team_members = list(team.members)
            if not team_members:
                raise HTTPException(422, "Agent 团队没有可执行的成员。")
        roles = list(dict.fromkeys(payload.roles))
        profile_ids = payload.agent_profile_ids
        if set(profile_ids) - set(roles):
            raise HTTPException(422, "只能为本次参与的角色指定 Agent 档案。")
        requested_profile_ids = set(profile_ids.values()) | {member.profile_id for member in team_members}
        profiles = self.session.scalars(select(AgentProfile).where(AgentProfile.id.in_(requested_profile_ids))).all() if requested_profile_ids else []
        profiles_by_id = {profile.id: profile for profile in profiles}
        if set(profiles_by_id) != requested_profile_ids:
            raise HTTPException(422, "所选 Agent 档案不存在。")
        if any(profile.novel_id not in (None, payload.novel_id) for profile in profiles):
            raise HTTPException(422, "所选 Agent 档案属于其他作品，不能用于当前协作。")
        if any(not profile.enabled for profile in profiles):
            raise HTTPException(422, "已停用的 Agent 档案不能用于新任务。")
        profile_snapshots = {}
        providers = self.session.scalars(select(AgentProvider).where(
            AgentProvider.id.in_({profile.provider_id for profile in profiles if profile.provider_id})
        )).all() if any(profile.provider_id for profile in profiles) else []
        providers_by_id = {provider.id: provider for provider in providers}
        for task_role, profile_id in profile_ids.items():
            profile = profiles_by_id[profile_id]
            provider = providers_by_id.get(profile.provider_id) if profile.provider_id else None
            if profile.provider_id and provider is None:
                raise HTTPException(422, "所选 Agent 的 Provider 不存在。")
            profile_snapshots[task_role] = {
                "id": profile.id,
                "name": profile.name,
                "role": profile.role,
                "revision": profile.revision,
                "system_prompt": profile.system_prompt,
                "work_goal": profile.work_goal,
                "behavior_constraints": profile.behavior_constraints,
                "output_format": profile.output_format,
                "session_memory_enabled": profile.session_memory_enabled,
                "model": profile.model,
                "provider": ({
                    "id": provider.id,
                    "name": provider.name,
                    "base_url": provider.base_url,
                    "model": provider.model,
                    "api_format": provider.api_format,
                    "streaming": provider.streaming,
                    "revision": provider.revision,
                    "secret_ref": f"agent-provider-{provider.id}",
                } if provider else None),
                "model_params": json.loads(profile.model_params_json),
                "capabilities": json.loads(profile.capabilities_json),
                "failure_policy": profile.failure_policy,
            }
        team_ordered_members = []
        team_snapshot = None
        if team is not None:
            if any(not profiles_by_id[member.profile_id].enabled for member in team_members):
                raise HTTPException(422, "已停用的 Agent 档案不能用于新团队任务。")
            remaining_members = sorted(team_members, key=lambda member: (member.position, member.profile_id))
            resolved_members: set[str] = set()
            while remaining_members:
                ready_index = next((index for index, member in enumerate(remaining_members)
                                    if set(json.loads(member.depends_on_json)).issubset(resolved_members)), None)
                if ready_index is None:
                    raise HTTPException(422, "Agent 团队依赖已失效或形成循环，请修复团队配置。")
                member = remaining_members.pop(ready_index)
                team_ordered_members.append(member)
                resolved_members.add(member.profile_id)
            task_ids = {member.profile_id: self.identifier("task") for member in team_ordered_members}
            for member in team_ordered_members:
                profile = profiles_by_id[member.profile_id]
                provider = providers_by_id.get(profile.provider_id) if profile.provider_id else None
                if profile.provider_id and provider is None:
                    raise HTTPException(422, "所选 Agent 的 Provider 不存在。")
                dependencies = json.loads(member.depends_on_json)
                profile_snapshots[task_ids[member.profile_id]] = {
                    "id": profile.id, "name": profile.name, "role": profile.role,
                    "revision": profile.revision, "system_prompt": profile.system_prompt,
                    "work_goal": profile.work_goal,
                    "behavior_constraints": profile.behavior_constraints,
                    "output_format": profile.output_format,
                    "session_memory_enabled": profile.session_memory_enabled,
                    "model": profile.model,
                    "provider": ({
                        "id": provider.id, "name": provider.name, "base_url": provider.base_url,
                        "model": provider.model, "api_format": provider.api_format,
                        "streaming": provider.streaming, "revision": provider.revision,
                        "secret_ref": f"agent-provider-{provider.id}",
                    } if provider else None),
                    "model_params": json.loads(profile.model_params_json),
                    "capabilities": json.loads(profile.capabilities_json),
                    "failure_policy": profile.failure_policy,
                    "team_member": {
                        "responsibility": member.responsibility,
                        "position": member.position,
                        "depends_on_profile_ids": dependencies,
                        "depends_on_task_ids": [task_ids[profile_id] for profile_id in dependencies],
                    },
                }
            team_snapshot = {
                "id": team.id, "name": team.name, "revision": team.revision,
                "leader_profile_id": team.leader_profile_id,
                "team_parallel": payload.team_parallel,
                "members": [{
                    "profile_id": member.profile_id,
                    "name": profiles_by_id[member.profile_id].name,
                    "role": profiles_by_id[member.profile_id].role,
                    "responsibility": member.responsibility,
                    "position": member.position,
                    "depends_on": json.loads(member.depends_on_json),
                } for member in team_ordered_members],
            }
        if payload.context.decision_ids and (mode != "model" or not any(
            "read_decisions" in snapshot["capabilities"] for snapshot in profile_snapshots.values()
        )):
            raise HTTPException(403, "请先选择已授权读取创作决策的 Agent 档案。")
        story_recipients = None
        if payload.context.has_story_selection:
            if mode != "model":
                raise HTTPException(403, "手选剧情资料仅适用于已授权的模型档案。")
            story_recipients = freeze_story_access(
                context["preview"], profile_snapshots.values(), available_provider_ids,
                bool((model_settings or {}).get("api_key")), payload.expected_story_recipients,
            )
        map_recipients = None
        if payload.context.world_map:
            if mode != "model":
                raise HTTPException(403, "手选地图仅适用于已授权的模型档案。")
            if context["preview"].get("map_snapshot") != payload.expected_map_snapshot:
                raise HTTPException(409, "地图或所选材料已变化，请重新核对上下文预览。")
            map_recipients = freeze_map_access(
                profile_snapshots.values(), available_provider_ids,
                bool((model_settings or {}).get("api_key")), payload.expected_map_recipients,
            )
        version_recipients = None
        if payload.context.chapter_versions:
            if mode != "model":
                raise HTTPException(403, "章节历史仅适用于已授权的模型档案。")
            if context["preview"].get("version_snapshot") != payload.expected_version_snapshot:
                raise HTTPException(409, "章节历史或所选材料已变化，请重新核对上下文预览。")
            version_recipients = freeze_version_access(
                profile_snapshots.values(), available_provider_ids,
                bool((model_settings or {}).get("api_key")), payload.expected_version_recipients,
            )
        if payload.context.research_documents:
            for snapshot in profile_snapshots.values():
                provider_config = snapshot["provider"]
                has_model = (provider_config["id"] in available_provider_ids if provider_config
                             else bool((model_settings or {}).get("api_key")))
                snapshot["research_recipient"] = (
                    mode == "model" and has_model and "read_research_documents" in profile_capabilities(snapshot)
                )
            if not any(snapshot["research_recipient"] for snapshot in profile_snapshots.values()):
                raise HTTPException(403, "未发送研究资料：没有同时配置可用模型密钥且获准读取研究资料的参与角色。")
        if context["preview"].get("story_snapshot") != payload.expected_story_snapshot:
            raise HTTPException(409, "剧情线、时间段或所选材料已变化，请重新核对上下文预览。")
        if payload.images and not any(
            "read_images" in snapshot["capabilities"]
            for snapshot in profile_snapshots.values()
        ) and (team is not None or not roles):
            raise HTTPException(403, "图片未发送：所选 Agent 档案均未授权读取本次运行附带的图片。")
        if payload.images and team is None and not any(
            task_role not in profile_snapshots
            or "read_images" in profile_snapshots[task_role]["capabilities"]
            for task_role in roles
        ):
            raise HTTPException(403, "图片未发送：所选 Agent 档案均未授权读取本次运行附带的图片。")
        context_data = {"included": context["included"], "preview": context["preview"]}
        if story_recipients is not None:
            context_data["story_recipients"] = story_recipients
        if map_recipients is not None:
            context_data["map_recipients"] = map_recipients
        if version_recipients is not None:
            context_data["version_recipients"] = version_recipients
        memory_grants = freeze_project_memory(
            self.session, payload.novel_id, profile_snapshots.values(), context["included"], mode,
            review_suggestion is not None or character_id is not None, model_settings,
        )
        if memory_grants:
            context_data["project_memory_grants"] = memory_grants
        if review_suggestion is not None:
            context_data["proposal_review"] = True
            context_data["review_reason"] = review_reason
        if team_snapshot is not None:
            context_data["agent_team"] = team_snapshot
        if model_settings is not None:
            context_data["workspace_model"] = {
                key: model_settings[key] for key in ("base_url", "model", "api_format", "streaming")
            }
        if team is not None:
            tasks = [Task(
                id=task_ids[member.profile_id], role=profiles_by_id[member.profile_id].role,
                position=position, status="queued",
                agent_profile_snapshot_json=json.dumps(
                    profile_snapshots[task_ids[member.profile_id]],
                    ensure_ascii=False, separators=(",", ":"), allow_nan=False,
                ),
            ) for position, member in enumerate(team_ordered_members)]
        else:
            tasks = [Task(
                id=self.identifier("task"), role=role, position=position, status="queued",
                agent_profile_snapshot_json=(
                    json.dumps(profile_snapshots[role], ensure_ascii=False, separators=(",", ":"), allow_nan=False)
                    if role in profile_snapshots else None
                ),
            ) for position, role in enumerate(roles)]
        run = Run(
            id=self.identifier("run"), novel_id=payload.novel_id, character_id=character_id,
            prompt=payload.prompt, mode=mode, status="queued", images_requested=bool(payload.images),
            recovery_supported=not (payload.images or payload.task_memories or payload.tool_request)
            and (mode == "local" or model_settings is not None),
            created_at=stamp, updated_at=stamp,
            context_json=json.dumps(context_data, ensure_ascii=False, separators=(",", ":")),
            tasks=tasks,
        )
        self.session.add(run)
        self.session.flush()
        batch = None
        if payload.task_memories:
            internal = self.view(run, include_context_payload=True)
            batch = bind_task_memory(internal, payload, available_provider_ids, bool((model_settings or {}).get("api_key")))
            context_data["task_memory_targets"] = sorted(task_id for task_id, _ in batch.entries)
            run.context_json = json.dumps(context_data, ensure_ascii=False, separators=(",", ":"))
            try:
                size = check_task_memory(self.session, self.view(run, include_context_payload=True), batch)
            except (KeyError, TypeError, ValueError, AttributeError) as error:
                raise HTTPException(409, "角色、团队、长期记忆或模型接收端已变化，请重新核对任务记忆后再启动。") from error
            if size > 8000:
                raise HTTPException(422, "任务记忆与所选长期记忆合计最多 8000 字，重复引用按任务分别计算。")
            for task_id, note in batch.entries:
                if note.long_term:
                    self.audit.record("agent_long_term_memory.selected", "task", task_id, {
                        "novel_id": payload.novel_id, "run_id": run.id, "revision": note.long_term.revision,
                    })
        tool_permit = None
        if payload.tool_request:
            tool_permit = bind_tool(
                self.session, self.view(run, include_context_payload=True), payload.tool_request,
                available_provider_ids, bool((model_settings or {}).get("api_key")),
            )
            context_data["tool_request"] = tool_permit.metadata()
            run.context_json = json.dumps(context_data, ensure_ascii=False, separators=(",", ":"))
            self.audit.record("agent_tool.authorized", "task", tool_permit.task_id, {
                "novel_id": payload.novel_id, "run_id": run.id, **tool_permit.target(),
                "profile_id": tool_permit.request.profile_id, "revision": tool_permit.request.profile_revision,
            })
        self.audit.record("run.created", "run", run.id, {
            "novel_id": payload.novel_id, "mode": mode, "roles": [task.role for task in tasks],
            "character_id": character_id,
            "context_items": len(context["preview"]["selected"]),
            "estimated_tokens": context["preview"]["estimated_tokens"],
            "agent_profiles": [
                {"role": profile["role"], "profile_id": profile["id"], "revision": profile["revision"]}
                for profile in profile_snapshots.values()
            ],
            "agent_team": ({"team_id": team.id, "revision": team.revision,
                            "team_parallel": payload.team_parallel} if team else None),
        })
        return self.view(run), batch, tool_permit

    def _transition(self, run_id, expected, status, action):
        changed = affected_rows(self.session.execute(update(Run).where(
            Run.id == run_id, Run.status.in_(expected)
        ).values(status=status, updated_at=self.now()).execution_options(synchronize_session=False)))
        self.session.expire_all()
        if changed:
            self.audit.record(action, "run", run_id)
        return bool(changed)

    def start(self, run_id):
        return self._transition(run_id, ("queued",), "running", "run.started")

    def _running(self, run_id):
        return select(Run.id).where(Run.id == run_id, Run.status == "running").exists()

    def is_running(self, run_id):
        return self.session.scalar(select(self._running(run_id)))

    def start_task(self, run_id, task_id):
        changed = affected_rows(self.session.execute(update(Task).where(
            Task.id == task_id, Task.run_id == run_id, Task.status == "queued", self._running(run_id)
        ).values(status="running", started_at=self.now()).execution_options(synchronize_session=False)))
        self.session.expire_all()
        return bool(changed)

    def finish_task(self, run_id, task_id, output):
        changed = affected_rows(self.session.execute(update(Task).where(
            Task.id == task_id, Task.run_id == run_id, Task.status == "running", self._running(run_id)
        ).values(status="completed", output=output, finished_at=self.now()).execution_options(synchronize_session=False)))
        self.session.expire_all()
        return bool(changed)

    def fail_task(self, run_id, task_id, message, continue_run=False):
        changed = affected_rows(self.session.execute(update(Task).where(
            Task.id == task_id, Task.run_id == run_id, Task.status == "running", self._running(run_id)
        ).values(status="failed", error=message, finished_at=self.now())
          .execution_options(synchronize_session=False)))
        self.session.expire_all()
        if changed != 1:
            return False
        if continue_run:
            self.audit.record("run.task_failed_continued", "run", run_id, {"task_id": task_id})
            return True
        return self.fail_run(run_id)

    def fail_run(self, run_id):
        if not self._transition(run_id, ("running",), "failed", "run.failed"):
            return False
        stamp = self.now()
        self.session.execute(update(Task).where(
            Task.run_id == run_id, Task.status == "running"
        ).values(status="cancelled", finished_at=stamp).execution_options(synchronize_session=False))
        self.session.execute(update(Task).where(Task.run_id == run_id, Task.status == "queued").values(
            status="skipped", finished_at=stamp
        ).execution_options(synchronize_session=False))
        self.session.expire_all()
        return True

    def skip_task(self, run_id, task_id):
        changed = affected_rows(self.session.execute(update(Task).where(
            Task.id == task_id, Task.run_id == run_id, Task.status == "queued", self._running(run_id)
        ).values(
            status="skipped", error="依赖任务未成功完成。", finished_at=self.now(),
        ).execution_options(synchronize_session=False)))
        self.session.expire_all()
        if changed:
            self.audit.record("run.task_skipped", "run", run_id, {
                "task_id": task_id, "reason": "dependency_not_completed",
            })
        return bool(changed)

    def complete(self, run_id, allow_task_errors=False):
        pending = select(Task.id).where(Task.run_id == run_id, Task.status.in_(("queued", "running"))).exists()
        failed = select(Task.id).where(Task.run_id == run_id, Task.status == "failed").exists()
        completed = select(Task.id).where(Task.run_id == run_id, Task.status == "completed").exists()
        has_tasks = select(Task.id).where(Task.run_id == run_id).exists()
        failure_condition = true() if allow_task_errors else ~failed
        changed = affected_rows(self.session.execute(update(Run).where(
            Run.id == run_id, Run.status == "running", ~pending, has_tasks, completed,
            failure_condition,
        ).values(status="completed", updated_at=self.now()).execution_options(synchronize_session=False)))
        self.session.expire_all()
        if changed:
            self.audit.record("run.completed", "run", run_id)
        return bool(changed)

    def fail_run_without_output(self, run_id):
        return self.fail_run(run_id)

    def cancel(self, run_id):
        self.get(run_id)
        if self._transition(run_id, ("queued", "running"), "cancelled", "run.cancelled"):
            self.session.execute(update(Task).where(
                Task.run_id == run_id, Task.status.in_(("queued", "running"))
            ).values(status="cancelled", finished_at=self.now()).execution_options(synchronize_session=False))
            self.session.expire_all()
        return self.view(run_id)

    def resume(self, run_id, novel_id):
        locked = affected_rows(self.session.execute(update(Novel).where(Novel.id == novel_id).values(
            updated_at=Novel.updated_at
        )))
        self.session.expire_all()
        original = self.get(run_id)
        if locked != 1 or original.novel_id != novel_id:
            raise HTTPException(404, "当前作品中不存在此协作。")
        original_view = self.view(original, include_context_payload=True)
        if not original_view["can_resume"]:
            raise HTTPException(409, "此协作无法继续：仅支持无图片、无临时任务记忆、无一次性工具授权且尚未续跑的可恢复中断记录。")
        active = self.session.scalar(select(Run.id).where(
            Run.novel_id == novel_id, Run.status.in_(("queued", "running"))
        ).limit(1))
        if active:
            raise HTTPException(409, "该作品已有协作进行中，请等待完成或取消。")
        if not original_view["tasks"]:
            raise HTTPException(409, "协作缺少任务记录，请重新创建。")
        if original.mode == "model" and not original_view.get("_workspace_model_config"):
            raise HTTPException(409, "协作缺少冻结模型配置，请重新创建。")
        try:
            dependencies = team_dependencies(original_view)
            check_project_memory(self.session, original_view)
            check_story_access(original_view)
            check_map_access(self.session, original_view, reload_source=True)
            check_version_access(self.session, original_view)
            if dependencies:
                self._check_team_recovery(original_view)
                validate_team_recovery_state(original_view, dependencies)
            elif any((original_view["context"] or {}).get(key) for key in ("story_snapshot", "map_snapshot", "version_snapshot")):
                self._check_profile_recovery(original_view)
        except (KeyError, TypeError, ValueError, AttributeError) as error:
            raise HTTPException(409, "团队成员、配置、作品记忆、所选资料或任务依赖快照已失效，请重新创建协作。") from error
        selection = (original_view["context"] or {}).get("selection")
        documents = selection.get("research_documents", []) if isinstance(selection, dict) else []
        frozen_research = [
            source for source in original_view["_context_payload"] or []
            if isinstance(source, dict) and source.get("type") == "research_document"
        ]
        if documents or frozen_research:
            if original.mode != "model" or original_view["is_proposal_review"] or not any(
                (task.get("_agent_profile_config") or {}).get("research_recipient") is True
                for task in original_view["tasks"]
            ):
                raise HTTPException(409, "此协作不支持携带研究资料续跑。")
            try:
                references = RunContextSelection(research_documents=documents).research_documents
            except ValueError as error:
                raise HTTPException(409, "研究资料选择已失效，请重新勾选后新建协作。") from error
            if frozen_research != research_sources(self.session, novel_id, references):
                raise HTTPException(409, "研究资料快照已变化，请重新勾选后新建协作。")
        for task in original_view["tasks"]:
            profile_snapshot = task.get("_agent_profile_config")
            if profile_snapshot:
                profile = self.session.get(AgentProfile, profile_snapshot["id"])
                if (profile is None or not profile.enabled
                        or profile.novel_id not in (None, novel_id)
                        or profile.revision != profile_snapshot["revision"]):
                    raise HTTPException(409, "Agent 档案已修改、停用或删除，请使用当前配置新建协作。")
                if profile_snapshot.get("research_recipient") is True:
                    current_grants = profile_capabilities({"capabilities": json.loads(profile.capabilities_json)})
                    if not frozen_research or "read_research_documents" not in current_grants.intersection(
                        profile_capabilities(profile_snapshot)
                    ):
                        raise HTTPException(409, "研究资料或 Agent 读取权限已变化，请重新核对后新建协作。")
                provider_snapshot = profile_snapshot.get("provider")
                if provider_snapshot:
                    provider = self.session.get(AgentProvider, provider_snapshot["id"])
                    if provider is None or provider.revision != provider_snapshot["revision"]:
                        raise HTTPException(409, "Agent Provider 已修改或删除，请新建协作。")
            if task["status"] not in (("completed", "interrupted", "failed", "skipped") if dependencies else ("completed", "interrupted", "failed")):
                raise HTTPException(409, "协作任务状态不支持恢复，请重新创建。")
            if task["status"] == "completed" and not task["output"]:
                raise HTTPException(409, "已完成任务缺少产物，请重新创建。")
            if task["status"] == "failed" and (
                not profile_snapshot or profile_snapshot.get("failure_policy") != "continue"
            ):
                raise HTTPException(409, "失败任务不支持中断恢复，请重新创建。")
        task_ids = {task["id"]: self.identifier("task") for task in original_view["tasks"]}
        profile_snapshots = {}
        for task in original_view["tasks"]:
            snapshot = task.get("_agent_profile_config")
            if snapshot is not None:
                if dependencies:
                    snapshot["team_member"]["depends_on_task_ids"] = [task_ids[required] for required in dependencies[task["id"]]]
                profile_snapshots[task["id"]] = json.dumps(snapshot, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        stamp = self.now()
        resumed = Run(
            id=self.identifier("run"), novel_id=novel_id, character_id=original.character_id,
            prompt=original.prompt, mode=original.mode, status="queued", applied=0,
            images_requested=False, recovery_supported=True, resumed_from_id=original.id,
            context_json=original.context_json, created_at=stamp, updated_at=stamp,
            tasks=[Task(
                id=task_ids[task.id], role=task.role, position=task.position,
                status="queued" if task.status == "interrupted" else task.status,
                output=task.output if task.status == "completed" else "",
                error=task.error if task.status in ("failed", "skipped") else None,
                started_at=task.started_at if task.status in ("completed", "failed", "skipped") else None,
                finished_at=task.finished_at if task.status in ("completed", "failed", "skipped") else None,
                agent_profile_snapshot_json=profile_snapshots.get(task.id),
            ) for task in sorted(original.tasks, key=lambda item: item.position)],
        )
        self.session.add(resumed)
        self.session.flush()
        self.session.expire_all()
        self.audit.record("run.resumed", "run", resumed.id, {
            "novel_id": novel_id, "resumed_from_id": original.id,
            "queued_tasks": sum(task.status == "queued" for task in resumed.tasks),
            "reused_tasks": sum(task.status == "completed" for task in resumed.tasks),
        })
        return self.view(resumed)

    def _check_team_recovery(self, run):
        snapshot = run["agent_team"]
        team = self.session.scalar(select(AgentTeam).options(selectinload(AgentTeam.members)).where(
            AgentTeam.id == snapshot["id"], AgentTeam.novel_id == run["novel_id"],
        ))
        if team is None or any(snapshot[key] != getattr(team, key) for key in ("name", "revision", "leader_profile_id")):
            raise ValueError("团队已修改或删除。")
        members = {member.profile_id: member for member in team.members}
        if set(members) != {member["profile_id"] for member in snapshot["members"]}:
            raise ValueError("团队成员已变化。")
        for frozen in snapshot["members"]:
            member = members[frozen["profile_id"]]
            if (frozen["responsibility"] != member.responsibility or frozen["position"] != member.position
                    or frozen["depends_on"] != json.loads(member.depends_on_json)):
                raise ValueError("团队职责或依赖已变化。")
        self._check_profile_recovery(run)

    def _check_profile_recovery(self, run):
        for task in run["tasks"]:
            frozen = task.get("_agent_profile_config")
            if frozen is None:
                continue
            profile = self.session.get(AgentProfile, frozen["id"])
            if (type(frozen.get("session_memory_enabled")) is not bool
                    or profile is None or not profile.enabled or profile.novel_id not in (None, run["novel_id"])
                    or any(frozen[key] != getattr(profile, key) for key in (
                        "name", "role", "revision", "system_prompt", "model", "failure_policy",
                        "work_goal", "behavior_constraints", "output_format", "session_memory_enabled",
                    )) or frozen["capabilities"] != json.loads(profile.capabilities_json)
                    or frozen["model_params"] != json.loads(profile.model_params_json)):
                raise ValueError("Agent 档案与冻结配置不一致。")
            provider = self.session.get(AgentProvider, profile.provider_id) if profile.provider_id else None
            expected_provider = ({
                key: getattr(provider, key) for key in ("id", "name", "base_url", "model", "api_format", "streaming", "revision")
            } | {"secret_ref": f"agent-provider-{provider.id}"}) if provider is not None else None
            if (profile.provider_id and provider is None) or frozen["provider"] != expected_provider:
                raise ValueError("Agent Provider 与冻结配置不一致。")

    def authorize_run(self, run_id, frozen, task_id=None, *, task_memory=None, tool_permit=None):
        locked = affected_rows(self.session.execute(update(Run).where(
            Run.id == run_id, Run.status == "running"
        ).values(updated_at=Run.updated_at).execution_options(synchronize_session=False)))
        self.session.expire_all()
        if locked != 1:
            return False
        current = self.view(run_id, include_context_payload=True)
        try:
            if any(current.get(key) != frozen.get(key) for key in (
                "novel_id", "agent_team", "mode", "is_proposal_review", "_project_memory_grants", "_workspace_model_config",
                "task_memory_requested", "_task_memory_targets", "_tool_request", "_tool_result", "_story_recipients",
                "_map_recipients", "_version_recipients",
            )):
                raise ValueError("运行授权快照已变化。")
            original_tasks = {task["id"]: task for task in frozen["tasks"]}
            if set(original_tasks) != {task["id"] for task in current["tasks"]}:
                raise ValueError("运行任务已变化。")
            for task in current["tasks"]:
                original = original_tasks[task["id"]]
                if any(task.get(key) != original.get(key) for key in ("role", "position", "_agent_profile_config")):
                    raise ValueError("任务授权快照已变化。")
            if any(task.agent_profile_snapshot_json is not None and not original_tasks[task.id].get("_agent_profile_config")
                   for task in self.get(run_id).tasks):
                raise ValueError("任务授权快照无效。")
            check_project_memory(self.session, current)
            if (current["context"] or {}).get("story_snapshot") != (frozen["context"] or {}).get("story_snapshot"):
                raise ValueError("剧情资料快照已变化。")
            check_story_access(current)
            if (current["context"] or {}).get("map_snapshot") != (frozen["context"] or {}).get("map_snapshot"):
                raise ValueError("地图资料快照已变化。")
            check_map_access(self.session, current)
            if (current["context"] or {}).get("version_snapshot") != (frozen["context"] or {}).get("version_snapshot"):
                raise ValueError("章节历史快照已变化。")
            check_version_access(self.session, current)
            check_task_memory(self.session, current, task_memory)
            if team_dependencies(current):
                self._check_team_recovery(current)
            else:
                self._check_profile_recovery(current)
            check_tool(self.session, current, tool_permit)
            check_entity_review(self.session, current)
        except (KeyError, TypeError, ValueError, AttributeError):
            target = next((task for task in current["tasks"]
                           if task["status"] in ("queued", "running") and (task_id is None or task["id"] == task_id)), None)
            if target is not None:
                self.session.execute(update(Task).where(
                    Task.id == target["id"], Task.run_id == run_id, Task.status.in_(("queued", "running"))
                ).values(
                    status="failed", error=("Agent 授权、团队配置、提案目标或引用章节已变化，已停止协作；未提交提案，请刷新后重新确认。"
                                            if tool_permit else "Agent 授权或团队配置已变化，已停止协作；在途结果未采用，请核对配置后新建。"),
                    finished_at=self.now(),
                ).execution_options(synchronize_session=False))
            if self.fail_run(run_id):
                self.audit.record("run.authorization_revoked", "run", run_id, {"task_id": task_id})
            return False
        return True

    def interrupt(self, run_id):
        if self._transition(run_id, ("queued", "running"), "interrupted", "run.interrupted"):
            self.session.execute(update(Task).where(
                Task.run_id == run_id, Task.status.in_(("queued", "running"))
            ).values(status="interrupted", error="服务中断，请查看协作记录中的续跑选项；不满足条件时请重新创建任务。", finished_at=self.now())
              .execution_options(synchronize_session=False))
            self.session.expire_all()

    def claim_apply(self, run_id):
        run_view = self.view(run_id)
        if "agent_tool" in run_view:
            raise HTTPException(409, "已授权提案工具的协作不可整轮写入，请单独审阅提案。")
        if run_view["is_proposal_review"]:
            raise HTTPException(409, "重新分析产物须回到提案收件箱单独审阅。")
        changed = affected_rows(self.session.execute(update(Run).where(
            Run.id == run_id, Run.status == "completed", Run.applied == 0
        ).values(applied=1).execution_options(synchronize_session=False)))
        self.session.expire_all()
        if changed != 1:
            raise HTTPException(409, "任务未完成或成果已保存。")
        run = self.view(run_id)
        if (
            not run["tasks"]
            or any(task["status"] not in {"completed", "failed", "skipped"} for task in run["tasks"])
            or any(task["status"] == "completed" and not task["output"] for task in run["tasks"])
            or not any(task["status"] == "completed" and task["output"] for task in run["tasks"])
        ):
            raise HTTPException(409, "协作任务没有可采用的完整产物。")
        return run


class StatisticsRepository:
    def __init__(self, session):
        self.session = session

    def summary(self, today, daily_goal, novels):
        history = dict(self.session.execute(select(WritingLog.day, WritingLog.count)).all())
        week = [{"day": (today - timedelta(days=6-index)).isoformat(),
                 "count": history.get((today - timedelta(days=6-index)).isoformat(), 0)}
                for index in range(7)]
        streak = 0
        cursor = today if history.get(today.isoformat(), 0) else today - timedelta(days=1)
        while history.get(cursor.isoformat(), 0) > 0:
            streak += 1
            cursor -= timedelta(days=1)
        completed = self.session.scalar(select(func.count()).select_from(Chapter).where(
            Chapter.status == "已完成", Chapter.updated_at >= (today - timedelta(days=6)).isoformat()
        ))
        return {"today": history.get(today.isoformat(), 0), "goal": daily_goal, "week": week,
                "streak": streak, "completed_week": completed,
                "total_words": sum(novel["word_count"] for novel in novels),
                "total_chapters": sum(novel["chapter_count"] for novel in novels)}
