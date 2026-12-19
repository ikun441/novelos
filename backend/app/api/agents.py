"""Agent configuration profile routes."""
from fastapi import APIRouter, Query
from fastapi.responses import Response

from backend.app.schemas.agents import AgentProfileCreate, AgentProfileRecord, AgentProfileUpdate


def agent_profiles_router(unit_of_work_factory):
    router = APIRouter(prefix="/api/agent-studio/agents", tags=["Agent Studio"])

    @router.get("", response_model=list[AgentProfileRecord])
    def list_profiles():
        with unit_of_work_factory() as work:
            return work.agents.list()

    @router.post("", status_code=201, response_model=AgentProfileRecord)
    def create_profile(payload: AgentProfileCreate):
        with unit_of_work_factory() as work:
            return work.agents.create(payload)

    @router.get("/{profile_id}", response_model=AgentProfileRecord)
    def get_profile(profile_id: str):
        with unit_of_work_factory() as work:
            return work.agents.view(work.agents.get(profile_id))

    @router.put("/{profile_id}", response_model=AgentProfileRecord)
    def update_profile(profile_id: str, payload: AgentProfileUpdate):
        with unit_of_work_factory() as work:
            return work.agents.update(profile_id, payload)

    @router.delete("/{profile_id}", status_code=204)
    def delete_profile(profile_id: str, revision: int = Query(ge=1)):
        with unit_of_work_factory() as work:
            work.agents.delete(profile_id, revision)
        return Response(status_code=204)

    return router
