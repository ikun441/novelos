"""Transactional Agent profile persistence."""
import json

from fastapi import HTTPException
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from backend.app.models import AgentProfile
from backend.app.repositories.writing import AuditRepository
from backend.app.schemas.agents import AgentProfileCreate, AgentProfileUpdate


class AgentProfileRepository:
    def __init__(self, session: Session, identifier, now, audit: AuditRepository):
        self.session = session
        self.identifier = identifier
        self.now = now
        self.audit = audit

    @staticmethod
    def view(profile: AgentProfile) -> dict:
        return {
            "id": profile.id,
            "name": profile.name,
            "role": profile.role,
            "description": profile.description,
            "system_prompt": profile.system_prompt,
            "model": profile.model,
            "model_params": json.loads(profile.model_params_json),
            "failure_policy": profile.failure_policy,
            "enabled": profile.enabled,
            "revision": profile.revision,
            "created_at": profile.created_at,
            "updated_at": profile.updated_at,
        }

    def get(self, profile_id: str) -> AgentProfile:
        profile = self.session.get(AgentProfile, profile_id)
        if profile is None:
            raise HTTPException(404, "Agent 配置不存在，或已被删除。")
        return profile

    def list(self) -> list[dict]:
        profiles = self.session.scalars(select(AgentProfile).order_by(
            AgentProfile.enabled.desc(), AgentProfile.role, AgentProfile.name, AgentProfile.id,
        ))
        return [self.view(profile) for profile in profiles]

    @staticmethod
    def _values(payload: AgentProfileCreate | AgentProfileUpdate) -> dict:
        return {
            "name": payload.name,
            "role": payload.role,
            "description": payload.description,
            "system_prompt": payload.system_prompt,
            "model": payload.model,
            "model_params_json": json.dumps(
                payload.model_params.model_dump(exclude_none=True),
                ensure_ascii=False,
                allow_nan=False,
                sort_keys=True,
            ),
            "failure_policy": payload.failure_policy,
            "enabled": payload.enabled,
        }

    def create(self, payload: AgentProfileCreate) -> dict:
        stamp = self.now()
        profile = AgentProfile(
            id=self.identifier("agent-profile"),
            **self._values(payload),
            revision=1,
            created_at=stamp,
            updated_at=stamp,
        )
        self.session.add(profile)
        self.session.flush()
        self.audit.record("agent_profile.created", "agent_profile", profile.id, {
            "role": profile.role, "revision": profile.revision,
        })
        return self.view(profile)

    def update(self, profile_id: str, payload: AgentProfileUpdate) -> dict:
        profile = self.get(profile_id)
        changed = self.session.execute(update(AgentProfile).where(
            AgentProfile.id == profile.id,
            AgentProfile.revision == payload.revision,
        ).values(
            **self._values(payload),
            revision=AgentProfile.revision + 1,
            updated_at=self.now(),
        ).execution_options(synchronize_session=False))
        if changed.rowcount != 1:
            raise HTTPException(409, "Agent 配置已在其他窗口更新，请重新加载后再保存。")
        self.session.flush()
        self.session.refresh(profile)
        self.audit.record("agent_profile.updated", "agent_profile", profile.id, {
            "role": profile.role, "revision": profile.revision,
        })
        return self.view(profile)

    def delete(self, profile_id: str, revision: int) -> None:
        profile = self.get(profile_id)
        changed = self.session.execute(delete(AgentProfile).where(
            AgentProfile.id == profile.id,
            AgentProfile.revision == revision,
        ).execution_options(synchronize_session=False))
        if changed.rowcount != 1:
            raise HTTPException(409, "Agent 配置已在其他窗口更新，请重新加载后再删除。")
        self.audit.record("agent_profile.deleted", "agent_profile", profile.id, {
            "role": profile.role, "revision": revision,
        })
