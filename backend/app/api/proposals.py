"""Proposal inbox and item-level review actions."""
from typing import Literal

from fastapi import APIRouter, Query

from backend.app.schemas.proposals import (
    EntityProposalCreate, ProposalAction, ProposalCreate, ProposalDecision, ProposalReanalysisRequest, ProposalReanalysisTarget,
)
from backend.app.services.proposal_reanalysis import promote_review, start_review


ProposalStatus = Literal["pending", "approved", "rejected", "revised", "superseded", "cancelled"]


def proposals_router(unit_of_work_factory, settings_data, secret_store, schedule_run):
    router = APIRouter(tags=["Proposal review"])

    @router.get("/api/novels/{novel_id}/proposal-sources")
    def list_proposal_sources(novel_id: str, role: Literal["writer", "world"] = "writer"):
        with unit_of_work_factory() as work:
            return work.proposals.sources(novel_id, role)

    @router.get("/api/novels/{novel_id}/proposals")
    def list_proposals(
        novel_id: str,
        status: ProposalStatus | None = Query(default=None),
    ):
        with unit_of_work_factory() as work:
            return work.proposals.list(novel_id, status)

    @router.get("/api/novels/{novel_id}/proposal-inbox")
    def proposal_inbox(
        novel_id: str, status: ProposalStatus | None = None,
        offset: int = Query(default=0, ge=0), limit: int = Query(default=30, ge=1, le=100),
    ):
        with unit_of_work_factory() as work:
            return work.proposals.inbox(novel_id, status, offset, limit)

    @router.get("/api/novels/{novel_id}/proposals/{proposal_id}")
    def proposal_detail(novel_id: str, proposal_id: str):
        with unit_of_work_factory() as work:
            return work.proposals.detail(proposal_id, novel_id)

    @router.post("/api/proposals/{proposal_id}/reanalyses", status_code=202)
    async def reanalyse_proposal(proposal_id: str, payload: ProposalReanalysisRequest):
        with unit_of_work_factory() as work:
            run = start_review(work, proposal_id, payload, settings_data(work.settings.values()), secret_store)
        schedule_run(run["id"])
        return run

    @router.post("/api/proposals/{proposal_id}/reanalyses/{run_id}/replacement", status_code=201)
    def replace_proposal(proposal_id: str, run_id: str, payload: ProposalReanalysisTarget):
        with unit_of_work_factory() as work:
            return promote_review(work, proposal_id, run_id, payload)

    @router.post("/api/novels/{novel_id}/chapters/{chapter_id}/proposals", status_code=201)
    def create_proposal(novel_id: str, chapter_id: str, payload: ProposalCreate):
        with unit_of_work_factory() as work:
            return work.proposals.create(novel_id, chapter_id, payload)

    @router.post("/api/novels/{novel_id}/entities/{entity_id}/proposals", status_code=201)
    def create_entity_proposal(novel_id: str, entity_id: str, payload: EntityProposalCreate):
        with unit_of_work_factory() as work:
            return work.proposals.create(novel_id, entity_id, payload, entity=True)

    @router.get("/api/proposals/{proposal_id}")
    def get_proposal(proposal_id: str):
        with unit_of_work_factory() as work:
            return work.proposals.view(proposal_id)

    @router.post("/api/proposals/{proposal_id}/decision")
    def decide_proposal(proposal_id: str, payload: ProposalDecision):
        with unit_of_work_factory() as work:
            return work.proposals.decide(proposal_id, payload)

    @router.post("/api/proposals/{proposal_id}/actions")
    def act_on_proposal(proposal_id: str, payload: ProposalAction):
        with unit_of_work_factory() as work:
            return work.proposals.act(proposal_id, payload)

    return router
