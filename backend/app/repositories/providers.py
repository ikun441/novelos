"""Transactional storage for named model provider settings."""
from fastapi import HTTPException
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from backend.app.models import AgentProfile, AgentProvider
from backend.app.repositories.agent_project_memory import reconcile_recipients
from backend.app.repositories.mutations import affected_rows
from backend.app.repositories.writing import AuditRepository
from backend.app.schemas.providers import AgentProviderCreate, AgentProviderUpdate


class AgentProviderRepository:
    def __init__(self, session: Session, identifier, now, audit: AuditRepository):
        self.session = session
        self.identifier = identifier
        self.now = now
        self.audit = audit

    @staticmethod
    def view(provider: AgentProvider) -> dict:
        return {
            "id": provider.id,
            "name": provider.name,
            "base_url": provider.base_url,
            "model": provider.model,
            "api_format": provider.api_format,
            "streaming": provider.streaming,
            "revision": provider.revision,
            "created_at": provider.created_at,
            "updated_at": provider.updated_at,
        }

    def get(self, provider_id: str) -> AgentProvider:
        provider = self.session.get(AgentProvider, provider_id)
        if provider is None:
            raise HTTPException(404, "模型 Provider 不存在，或已被删除。")
        return provider

    def list(self) -> list[AgentProvider]:
        return list(self.session.scalars(select(AgentProvider).order_by(AgentProvider.name, AgentProvider.id)))

    @staticmethod
    def _values(payload: AgentProviderCreate | AgentProviderUpdate) -> dict:
        return {
            "name": payload.name,
            "base_url": payload.base_url,
            "model": payload.model,
            "api_format": payload.api_format,
            "streaming": payload.streaming,
        }

    def create(self, payload: AgentProviderCreate) -> AgentProvider:
        stamp = self.now()
        provider = AgentProvider(
            id=self.identifier("agent-provider"), **self._values(payload),
            revision=1, created_at=stamp, updated_at=stamp,
        )
        self.session.add(provider)
        self.session.flush()
        self.audit.record("agent_provider.created", "agent_provider", provider.id, {"revision": 1})
        return provider

    def update(self, provider_id: str, payload: AgentProviderUpdate) -> AgentProvider:
        provider = self.get(provider_id)
        changed = self.session.execute(update(AgentProvider).where(
            AgentProvider.id == provider.id, AgentProvider.revision == payload.revision,
        ).values(
            **self._values(payload), revision=AgentProvider.revision + 1, updated_at=self.now(),
        ).execution_options(synchronize_session=False))
        if affected_rows(changed) != 1:
            raise HTTPException(409, "Provider 配置已在其他窗口更新，请重新加载后再保存。")
        self.session.flush()
        self.session.refresh(provider)
        reconcile_recipients(self.session, self.audit, provider.updated_at, AgentProfile.provider_id == provider.id)
        self.audit.record("agent_provider.updated", "agent_provider", provider.id, {"revision": provider.revision})
        return provider

    def delete(self, provider_id: str, revision: int) -> None:
        provider = self.get(provider_id)
        if self.session.scalar(select(AgentProfile.id).where(AgentProfile.provider_id == provider.id).limit(1)):
            raise HTTPException(409, "仍有 Agent 档案使用此 Provider，请先解除关联。")
        changed = self.session.execute(delete(AgentProvider).where(
            AgentProvider.id == provider.id, AgentProvider.revision == revision,
        ).execution_options(synchronize_session=False))
        if affected_rows(changed) != 1:
            raise HTTPException(409, "Provider 配置已在其他窗口更新，请重新加载后再删除。")
        self.audit.record("agent_provider.deleted", "agent_provider", provider.id, {"revision": revision})
