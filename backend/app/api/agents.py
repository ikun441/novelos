"""Agent configuration profile routes."""
from fastapi import APIRouter, Query
from fastapi.responses import Response

from backend.app.schemas.agents import AgentAvatarUpdate, AgentProfileCreate, AgentProfileRecord, AgentProfileUpdate
from backend.app.services.profile import normalize_avatar


def agent_profiles_router(unit_of_work_factory):
    router = APIRouter(prefix="/api/agent-studio/agents", tags=["Agent Studio"])

    @router.get("", response_model=list[AgentProfileRecord])
    def list_profiles(
        novel_id: str | None = Query(default=None, min_length=1, max_length=120),
    ):
        with unit_of_work_factory() as work:
            return work.agents.list(novel_id)

    @router.post("", status_code=201, response_model=AgentProfileRecord)
    def create_profile(payload: AgentProfileCreate):
        with unit_of_work_factory() as work:
            return work.agents.create(payload)

    @router.get("/{profile_id}", response_model=AgentProfileRecord)
    def get_profile(
        profile_id: str, novel_id: str | None = Query(default=None, min_length=1, max_length=120),
    ):
        with unit_of_work_factory() as work:
            return work.agents.view(work.agents.get(profile_id, novel_id))

    @router.put("/{profile_id}", response_model=AgentProfileRecord)
    def update_profile(
        profile_id: str, payload: AgentProfileUpdate,
        novel_id: str | None = Query(default=None, min_length=1, max_length=120),
    ):
        with unit_of_work_factory() as work:
            return work.agents.update(profile_id, payload, novel_id)

    @router.put("/{profile_id}/avatar", response_model=AgentProfileRecord)
    def update_avatar(
        profile_id: str, payload: AgentAvatarUpdate,
        novel_id: str | None = Query(default=None, min_length=1, max_length=120),
    ):
        avatar = normalize_avatar(payload.avatar_data_url)
        with unit_of_work_factory() as work:
            return work.agents.update_avatar(profile_id, avatar, payload.revision, novel_id)

    @router.delete("/{profile_id}", status_code=204)
    def delete_profile(
        profile_id: str, revision: int = Query(ge=1),
        novel_id: str | None = Query(default=None, min_length=1, max_length=120),
    ):
        with unit_of_work_factory() as work:
            work.agents.delete(profile_id, revision, novel_id)
        return Response(status_code=204)

    return router
