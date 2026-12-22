"""Chapter proposal inbox and item-level review actions."""
from typing import Literal

from fastapi import APIRouter, Query

from backend.app.schemas.proposals import ProposalAction, ProposalCreate, ProposalDecision


def proposals_router(unit_of_work_factory):
    router = APIRouter(tags=["Proposal review"])

    @router.get("/api/novels/{novel_id}/proposal-sources")
    def list_proposal_sources(novel_id: str):
        with unit_of_work_factory() as work:
            return work.proposals.sources(novel_id)

    @router.get("/api/novels/{novel_id}/proposals")
    def list_proposals(
        novel_id: str,
        status: Literal["pending", "approved", "rejected", "revised", "superseded", "cancelled"] | None = Query(default=None),
    ):
        with unit_of_work_factory() as work:
            return work.proposals.list(novel_id, status)

    @router.post("/api/novels/{novel_id}/chapters/{chapter_id}/proposals", status_code=201)
    def create_proposal(novel_id: str, chapter_id: str, payload: ProposalCreate):
        with unit_of_work_factory() as work:
            return work.proposals.create(novel_id, chapter_id, payload)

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
