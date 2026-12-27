"""Explicit multi-version experiments, scoped to a single novel."""
from contextlib import contextmanager
from typing import Annotated

from fastapi import APIRouter, Path

from backend.app.schemas.branches import (
    BranchCreate, BranchDetail, BranchEdit, BranchFork, BranchList, BranchMerge, BranchOptions, BranchRebase,
    BranchVersion,
)


PathId = Annotated[str, Path(min_length=1, max_length=200, pattern=r"^[^\x00]+$")]


def branches_router(work_factory):
    router = APIRouter(prefix="/api/novels/{novel_id}/branches", tags=["Story branches"])

    @contextmanager
    def transaction(*, write=False):
        with work_factory() as work:
            work.session.connection().exec_driver_sql("BEGIN IMMEDIATE" if write else "BEGIN")
            yield work.branches

    @router.get("/options", response_model=BranchOptions)
    def branch_options(novel_id: PathId):
        with transaction() as branches:
            return branches.options(novel_id)

    @router.get("", response_model=BranchList)
    def list_branches(novel_id: PathId):
        with transaction() as branches:
            return branches.list_branches(novel_id)

    @router.post("", response_model=BranchDetail, status_code=201)
    def create_branch(novel_id: PathId, payload: BranchCreate):
        with transaction(write=True) as branches:
            return branches.create(novel_id, payload)

    @router.get("/{branch_id}", response_model=BranchDetail)
    def branch_detail(novel_id: PathId, branch_id: PathId):
        with transaction() as branches:
            return branches.detail(branches.get(novel_id, branch_id))

    @router.get("/{branch_id}/versions/{revision}", response_model=BranchVersion)
    def branch_version(novel_id: PathId, branch_id: PathId, revision: Annotated[int, Path(ge=1, le=2**53 - 1)]):
        with transaction() as branches:
            return branches.version(novel_id, branch_id, revision)

    @router.post("/{branch_id}/fork", response_model=BranchDetail, status_code=201)
    def fork_branch(novel_id: PathId, branch_id: PathId, payload: BranchFork):
        with transaction(write=True) as branches:
            return branches.fork(novel_id, branch_id, payload)

    @router.put("/{branch_id}", response_model=BranchDetail)
    def edit_branch(novel_id: PathId, branch_id: PathId, payload: BranchEdit):
        with transaction(write=True) as branches:
            return branches.edit(novel_id, branch_id, payload)

    @router.post("/{branch_id}/merge", response_model=BranchDetail)
    def merge_branch(novel_id: PathId, branch_id: PathId, payload: BranchMerge):
        with transaction(write=True) as branches:
            return branches.apply(novel_id, branch_id, payload)

    @router.post("/{branch_id}/rebase", response_model=BranchDetail)
    def rebase_branch(novel_id: PathId, branch_id: PathId, payload: BranchRebase):
        with transaction(write=True) as branches:
            return branches.apply(novel_id, branch_id, payload)

    return router
