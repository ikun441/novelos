"""Transactional Agent profile persistence."""
import json

from fastapi import HTTPException
from sqlalchemy import delete, or_, select, update
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session

from backend.app.models import AgentLongTermMemory, AgentProfile, AgentProjectMemory, AgentProvider, Novel
from backend.app.repositories.agent_project_memory import consent_matches, current_recipient, reconcile_recipients
from backend.app.repositories.agent_task_memory import long_term_digest
from backend.app.repositories.mutations import affected_rows
from backend.app.repositories.writing import AuditRepository
from backend.app.schemas.agents import AgentLongTermMemoryUpdate, AgentProfileCreate, AgentProfileUpdate, AgentProjectMemoryUpdate


class AgentProfileRepository:
    def __init__(self, session: Session, identifier, now, audit: AuditRepository):
        self.session = session
        self.identifier = identifier
        self.now = now
        self.audit = audit

    @staticmethod
    def view(profile: AgentProfile, *, include_avatar: bool = True) -> dict:
        values = {
            "id": profile.id,
            "novel_id": profile.novel_id,
            "name": profile.name,
            "role": profile.role,
            "description": profile.description,
            "system_prompt": profile.system_prompt,
            "work_goal": profile.work_goal,
            "behavior_constraints": profile.behavior_constraints,
            "output_format": profile.output_format,
            "session_memory_enabled": profile.session_memory_enabled,
            "model": profile.model,
            "provider_id": profile.provider_id,
            "model_params": json.loads(profile.model_params_json),
            "capabilities": json.loads(profile.capabilities_json),
            "failure_policy": profile.failure_policy,
            "enabled": profile.enabled,
            "revision": profile.revision,
            "created_at": profile.created_at,
            "updated_at": profile.updated_at,
        }
        if include_avatar:
            values["avatar_url"] = profile.avatar_url
        return values

    def get(self, profile_id: str, novel_id: str | None = None) -> AgentProfile:
        if novel_id is not None and self.session.get(Novel, novel_id) is None:
            raise HTTPException(404, "作品不存在，或已被删除。")
        profile = self.session.get(AgentProfile, profile_id)
        if profile is None:
            raise HTTPException(404, "Agent 配置不存在，或已被删除。")
        if novel_id is not None and profile.novel_id not in (None, novel_id):
            raise HTTPException(404, "Agent 配置不存在，或不属于当前作品。")
        return profile

    def list(self, novel_id: str | None = None) -> list[dict]:
        statement = select(AgentProfile)
        if novel_id is not None:
            if self.session.get(Novel, novel_id) is None:
                raise HTTPException(404, "作品不存在，或已被删除。")
            statement = statement.where(
                or_(AgentProfile.novel_id.is_(None), AgentProfile.novel_id == novel_id)
            )
        profiles = self.session.scalars(statement.order_by(
            AgentProfile.enabled.desc(), AgentProfile.role, AgentProfile.name, AgentProfile.id,
        ))
        return [self.view(profile) for profile in profiles]

    def provider_ids(self, profile_ids: set[str]) -> tuple[str, ...]:
        if not profile_ids:
            return ()
        return tuple(self.session.scalars(select(AgentProfile.provider_id).where(
            AgentProfile.id.in_(profile_ids), AgentProfile.provider_id.is_not(None),
        )))

    def _validate_novel_id(self, novel_id: str | None) -> None:
        if novel_id is not None and self.session.get(Novel, novel_id) is None:
            raise HTTPException(422, "Agent 档案所属作品不存在。")

    @staticmethod
    def _values(payload: AgentProfileCreate | AgentProfileUpdate) -> dict:
        return {
            "name": payload.name,
            "role": payload.role,
            "description": payload.description,
            "system_prompt": payload.system_prompt,
            "work_goal": payload.work_goal,
            "behavior_constraints": payload.behavior_constraints,
            "output_format": payload.output_format,
            "session_memory_enabled": payload.session_memory_enabled,
            "model": payload.model,
            "provider_id": payload.provider_id,
            "model_params_json": json.dumps(
                payload.model_params.model_dump(exclude_none=True),
                ensure_ascii=False,
                allow_nan=False,
                sort_keys=True,
            ),
            "capabilities_json": json.dumps(payload.capabilities, ensure_ascii=False, separators=(",", ":")),
            "failure_policy": payload.failure_policy,
            "enabled": payload.enabled,
        }

    def create(self, payload: AgentProfileCreate) -> dict:
        self._validate_novel_id(payload.novel_id)
        if payload.provider_id is not None and self.session.get(AgentProvider, payload.provider_id) is None:
            raise HTTPException(422, "Agent 档案所选 Provider 不存在。")
        stamp = self.now()
        profile = AgentProfile(
            id=self.identifier("agent-profile"),
            novel_id=payload.novel_id,
            **self._values(payload),
            revision=1,
            created_at=stamp,
            updated_at=stamp,
        )
        self.session.add(profile)
        self.session.flush()
        self.audit.record("agent_profile.created", "agent_profile", profile.id, {
            "novel_id": profile.novel_id, "role": profile.role, "revision": profile.revision,
        })
        return self.view(profile)

    def update(
        self, profile_id: str, payload: AgentProfileUpdate, novel_id: str | None = None,
    ) -> dict:
        profile = self.get(profile_id, novel_id)
        if "novel_id" in payload.model_fields_set and payload.novel_id != profile.novel_id:
            raise HTTPException(422, "Agent 档案创建后不能更改所属作品；请为目标范围新建档案。")
        if payload.provider_id is not None and self.session.get(AgentProvider, payload.provider_id) is None:
            raise HTTPException(422, "Agent 档案所选 Provider 不存在。")
        values = self._values(payload)
        for field in ("provider_id", "work_goal", "behavior_constraints", "output_format", "session_memory_enabled"):
            if field not in payload.model_fields_set:
                values.pop(field)
        changed = self.session.execute(update(AgentProfile).where(
            AgentProfile.id == profile.id,
            AgentProfile.revision == payload.revision,
        ).values(
            **values,
            revision=AgentProfile.revision + 1,
            updated_at=self.now(),
        ).execution_options(synchronize_session=False))
        if affected_rows(changed) != 1:
            raise HTTPException(409, "Agent 配置已在其他窗口更新，请重新加载后再保存。")
        self.session.flush()
        self.session.refresh(profile)
        reconcile_recipients(self.session, self.audit, profile.updated_at, AgentProfile.id == profile.id)
        self.audit.record("agent_profile.updated", "agent_profile", profile.id, {
            "role": profile.role, "capabilities": json.loads(profile.capabilities_json),
            "revision": profile.revision,
        })
        return self.view(profile)

    def reconcile_memory_recipients(self) -> None:
        reconcile_recipients(self.session, self.audit, self.now())

    def memory_destination(self, profile_id: str, novel_id: str) -> dict:
        profile = self.get(profile_id, novel_id)
        return {
            "novel_id": novel_id, "profile_id": profile_id, "profile_revision": profile.revision,
            "recipient": current_recipient(self.session, novel_id, profile),
        }

    def project_memory(self, profile_id: str, novel_id: str) -> dict:
        destination = self.memory_destination(profile_id, novel_id)
        memory = self.session.get(AgentProjectMemory, (novel_id, profile_id), populate_existing=True)
        return {
            **destination,
            "content": memory.content if memory else "", "enabled": consent_matches(memory, destination["recipient"]),
            "revision": memory.revision if memory else 0, "updated_at": memory.updated_at if memory else None,
        }

    def _lock_memory_owner(self, profile_id: str, novel_id: str, revision: int) -> AgentProfile:
        self.session.execute(update(AgentProfile).where(AgentProfile.id == profile_id).values(
            updated_at=AgentProfile.updated_at,
        ).execution_options(synchronize_session=False))
        self.session.expire_all()
        profile = self.get(profile_id, novel_id)
        if profile.revision != revision:
            raise HTTPException(409, "Agent 档案已变化，请刷新档案后重新核对记忆。")
        return profile

    def long_term_memory(self, profile_id: str, novel_id: str) -> dict:
        profile = self.get(profile_id, novel_id)
        memory = self.session.get(AgentLongTermMemory, profile_id, populate_existing=True)
        return {
            "novel_id": novel_id, "profile_id": profile.id, "profile_revision": profile.revision,
            "shared": profile.novel_id is None, "content": memory.content if memory else "",
            "revision": memory.revision if memory else 0, "updated_at": memory.updated_at if memory else None,
            "digest": long_term_digest(novel_id, profile.revision, memory) if memory and memory.content else None,
        }

    def update_long_term_memory(self, profile_id: str, novel_id: str, payload: AgentLongTermMemoryUpdate) -> dict:
        profile = self._lock_memory_owner(profile_id, novel_id, payload.profile_revision)
        if payload.shared != (profile.novel_id is None):
            raise HTTPException(409, "档案共享范围不一致，请核对后再保存长期记忆。")
        values = {"content": payload.content, "revision": payload.revision + 1, "updated_at": self.now()}
        if payload.revision == 0:
            changed = self.session.execute(insert(AgentLongTermMemory).values(
                profile_id=profile.id, **values,
            ).on_conflict_do_nothing(index_elements=["profile_id"]))
        else:
            changed = self.session.execute(update(AgentLongTermMemory).where(
                AgentLongTermMemory.profile_id == profile.id, AgentLongTermMemory.revision == payload.revision,
            ).values(**values).execution_options(synchronize_session=False))
        if affected_rows(changed) != 1:
            raise HTTPException(409, "长期记忆已在其他窗口更新，请重新载入后核对。")
        self.audit.record("agent_long_term_memory.updated", "agent_profile", profile.id, {
            "novel_id": profile.novel_id, "revision": values["revision"], "characters": len(payload.content),
        })
        return self.long_term_memory(profile.id, novel_id)

    def update_project_memory(self, profile_id: str, novel_id: str, payload: AgentProjectMemoryUpdate) -> dict:
        profile = self._lock_memory_owner(profile_id, novel_id, payload.profile_revision)
        if payload.enabled and (not profile.enabled or "read_project" not in json.loads(profile.capabilities_json)):
            raise HTTPException(403, "启用作品记忆需要启用此 Agent 并授予作品资料读取权限。")
        if payload.enabled:
            recipient = current_recipient(self.session, novel_id, profile)
            if not recipient or payload.recipient_digest != recipient["digest"]:
                raise HTTPException(409, "请重新载入作品记忆并核对模型接收端，再确认发送。")
        values = {
            "content": payload.content, "enabled": payload.enabled,
            "recipient_digest": payload.recipient_digest if payload.enabled else None,
            "revision": payload.revision + 1, "updated_at": self.now(),
        }
        if payload.revision == 0:
            changed = self.session.execute(insert(AgentProjectMemory).values(
                novel_id=novel_id, profile_id=profile_id, **values,
            ).on_conflict_do_nothing(index_elements=["novel_id", "profile_id"]))
        else:
            changed = self.session.execute(update(AgentProjectMemory).where(
                AgentProjectMemory.novel_id == novel_id, AgentProjectMemory.profile_id == profile_id,
                AgentProjectMemory.revision == payload.revision,
            ).values(**values).execution_options(synchronize_session=False))
        if affected_rows(changed) != 1:
            raise HTTPException(409, "作品记忆已在其他窗口更新，请重新载入后核对。")
        self.audit.record("agent_project_memory.updated", "agent_project_memory", novel_id, {
            "novel_id": novel_id, "profile_id": profile_id, "revision": values["revision"],
            "enabled": payload.enabled, "characters": len(payload.content),
        })
        return self.project_memory(profile_id, novel_id)

    def update_avatar(self, profile_id: str, avatar_url: str | None, revision: int, novel_id: str | None = None) -> dict:
        profile = self.get(profile_id, novel_id)
        changed = self.session.execute(update(AgentProfile).where(
            AgentProfile.id == profile.id, AgentProfile.revision == revision,
        ).values(
            avatar_url=avatar_url, revision=AgentProfile.revision + 1, updated_at=self.now(),
        ).execution_options(synchronize_session=False))
        if affected_rows(changed) != 1:
            raise HTTPException(409, "Agent 配置已在其他窗口更新，请重新加载后再更换头像。")
        self.session.flush()
        self.session.refresh(profile)
        self.audit.record("agent_profile.avatar_updated", "agent_profile", profile.id, {
            "revision": profile.revision, "has_avatar": avatar_url is not None,
        })
        return self.view(profile)

    def delete(self, profile_id: str, revision: int, novel_id: str | None = None) -> None:
        profile = self.get(profile_id, novel_id)
        changed = self.session.execute(delete(AgentProfile).where(
            AgentProfile.id == profile.id,
            AgentProfile.revision == revision,
        ).execution_options(synchronize_session=False))
        if affected_rows(changed) != 1:
            raise HTTPException(409, "Agent 配置已在其他窗口更新，请重新加载后再删除。")
        self.audit.record("agent_profile.deleted", "agent_profile", profile.id, {
            "role": profile.role, "revision": revision,
        })
