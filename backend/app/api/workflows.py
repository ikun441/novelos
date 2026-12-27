from fastapi import APIRouter, Query, Response

from backend.app.schemas.workflows import WorkflowAction, WorkflowDraft, WorkflowStart, WorkflowUpdate, validate_workflow
from backend.app.services.workflow_actions import act, start_workflow


def workflows_router(work_factory, settings_data, secrets, schedule):
    router = APIRouter(prefix="/api/novels/{novel_id}/workflows", tags=["Workflows"])

    @router.get("")
    def list_workflows(novel_id: str):
        with work_factory() as work:
            return work.workflows.list(novel_id)

    @router.post("/validate")
    def validate(novel_id: str, payload: WorkflowDraft):
        with work_factory() as work:
            return {"order": validate_workflow(work.session, novel_id, payload)}

    @router.post("", status_code=201)
    def create(novel_id: str, payload: WorkflowDraft):
        with work_factory() as work:
            return work.workflows.save(novel_id, payload)

    @router.put("/{workflow_id}")
    def update(novel_id: str, workflow_id: str, payload: WorkflowUpdate):
        with work_factory() as work:
            return work.workflows.save(novel_id, payload, workflow_id)

    @router.delete("/{workflow_id}", status_code=204)
    def delete(novel_id: str, workflow_id: str, revision: int = Query(ge=1)):
        with work_factory() as work:
            work.workflows.delete(novel_id, workflow_id, revision)
        return Response(status_code=204)

    @router.get("/{workflow_id}/runs")
    def runs(novel_id: str, workflow_id: str):
        with work_factory() as work:
            return work.workflows.history(novel_id, workflow_id)

    @router.post("/{workflow_id}/runs", status_code=202)
    async def start(novel_id: str, workflow_id: str, payload: WorkflowStart):
        with work_factory() as work:
            run = start_workflow(work, novel_id, workflow_id, payload, settings_data, secrets)
            result = work.workflows.detail(run)
        schedule(run.id)
        return result

    @router.get("/{workflow_id}/runs/{run_id}")
    def detail(novel_id: str, workflow_id: str, run_id: str):
        with work_factory() as work:
            return work.workflows.detail(work.workflows.get_run(novel_id, workflow_id, run_id))

    @router.post("/{workflow_id}/runs/{run_id}/actions")
    async def actions(novel_id: str, workflow_id: str, run_id: str, payload: WorkflowAction):
        with work_factory() as work:
            run = work.workflows.get_run(novel_id, workflow_id, run_id, lock=True)
            resume = act(work, run, payload, settings_data, secrets)
            result = work.workflows.detail(run)
        if resume:
            schedule(run.id)
        return result

    return router
