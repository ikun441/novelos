"""Named model provider management routes."""
import httpx
from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response

from backend.app.schemas.providers import (
    AgentProviderCreate, AgentProviderRecord, AgentProviderSecretWrite, AgentProviderUpdate,
)


def agent_providers_router(unit_of_work_factory, secret_store, text_generator):
    router = APIRouter(prefix="/api/agent-studio/providers", tags=["Agent Studio"])

    @router.get("", response_model=list[AgentProviderRecord])
    def list_providers():
        with unit_of_work_factory() as work:
            providers = work.providers.list()
            return [work.providers.view(provider) | {
                "has_api_key": secret_store.has_for_reference(f"agent-provider-{provider.id}")
            } for provider in providers]

    @router.post("", status_code=201, response_model=AgentProviderRecord)
    def create_provider(payload: AgentProviderCreate):
        with unit_of_work_factory() as work:
            provider = work.providers.create(payload)
            result = work.providers.view(provider)
        return result | {"has_api_key": False}

    @router.get("/{provider_id}", response_model=AgentProviderRecord)
    def get_provider(provider_id: str):
        with unit_of_work_factory() as work:
            provider = work.providers.get(provider_id)
            result = work.providers.view(provider)
        return result | {"has_api_key": secret_store.has_for_reference(f"agent-provider-{provider_id}")}

    @router.put("/{provider_id}", response_model=AgentProviderRecord)
    def update_provider(provider_id: str, payload: AgentProviderUpdate):
        with unit_of_work_factory() as work:
            provider = work.providers.update(provider_id, payload)
            result = work.providers.view(provider)
        return result | {"has_api_key": secret_store.has_for_reference(f"agent-provider-{provider_id}")}

    @router.put("/{provider_id}/secret")
    def save_provider_secret(provider_id: str, payload: AgentProviderSecretWrite):
        with unit_of_work_factory() as work:
            work.providers.get(provider_id)
        secret_store.set_for_reference(f"agent-provider-{provider_id}", payload.api_key)
        return {"has_api_key": True}

    @router.delete("/{provider_id}/secret", status_code=204)
    def delete_provider_secret(provider_id: str):
        with unit_of_work_factory() as work:
            work.providers.get(provider_id)
        secret_store.delete_for_reference(f"agent-provider-{provider_id}")
        return Response(status_code=204)

    @router.post("/{provider_id}/test")
    async def test_provider(provider_id: str):
        with unit_of_work_factory() as work:
            provider = work.providers.get(provider_id)
            settings = work.providers.view(provider)
        settings["api_key"] = secret_store.get_for_reference(f"agent-provider-{provider_id}")
        if not settings["api_key"]:
            raise HTTPException(400, "请先为此 Provider 保存 API Key。")
        try:
            async with httpx.AsyncClient(timeout=25) as client:
                await text_generator(
                    client, settings, "Respond with a concise connection confirmation.",
                    "Reply with OK.", 24,
                )
            return {"ok": True, "message": "Provider 连接成功。"}
        except httpx.HTTPStatusError as error:
            raise HTTPException(
                502, f"模型服务返回 HTTP {error.response.status_code}，请检查 Provider 配置。"
            ) from error
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as error:
            raise HTTPException(502, "无法连接 Provider，请检查地址、请求格式与网络。") from error

    @router.delete("/{provider_id}", status_code=204)
    def delete_provider(provider_id: str, revision: int = Query(ge=1)):
        with unit_of_work_factory() as work:
            work.providers.delete(provider_id, revision)
        secret_store.delete_for_reference(f"agent-provider-{provider_id}")
        return Response(status_code=204)

    return router
