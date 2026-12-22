"""Novel-scoped Agent team configuration routes."""
from fastapi import APIRouter, Query
from fastapi.responses import Response

from backend.app.schemas.agents import AgentTeamCreate, AgentTeamRecord, AgentTeamUpdate


def agent_teams_router(unit_of_work_factory):
    router = APIRouter(prefix="/api/agent-studio/teams", tags=["Agent Studio"])

    @router.get("", response_model=list[AgentTeamRecord])
    def list_teams(novel_id: str = Query(min_length=1, max_length=120)):
        with unit_of_work_factory() as work:
            return work.agent_teams.list(novel_id)

    @router.post("", status_code=201, response_model=AgentTeamRecord)
    def create_team(payload: AgentTeamCreate):
        with unit_of_work_factory() as work:
            return work.agent_teams.create(payload)

    @router.get("/{team_id}", response_model=AgentTeamRecord)
    def get_team(team_id: str, novel_id: str = Query(min_length=1, max_length=120)):
        with unit_of_work_factory() as work:
            return work.agent_teams.view(work.agent_teams.get(team_id, novel_id))

    @router.put("/{team_id}", response_model=AgentTeamRecord)
    def update_team(
        team_id: str, payload: AgentTeamUpdate,
        novel_id: str = Query(min_length=1, max_length=120),
    ):
        with unit_of_work_factory() as work:
            return work.agent_teams.update(team_id, novel_id, payload)

    @router.delete("/{team_id}", status_code=204)
    def delete_team(
        team_id: str, revision: int = Query(ge=1),
        novel_id: str = Query(min_length=1, max_length=120),
    ):
        with unit_of_work_factory() as work:
            work.agent_teams.delete(team_id, novel_id, revision)
        return Response(status_code=204)

    return router
