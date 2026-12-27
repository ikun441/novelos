from fastapi import HTTPException

from backend.app.repositories.workflows import ACTIVE
from backend.app.schemas.workflows import WorkflowDraft
from backend.app.services.workflow_access import authorize, check_snapshot


def start_workflow(work, novel_id, workflow_id, payload, settings_data, secrets):
    if not payload.confirm_run:
        raise HTTPException(422, "请确认启动工作流及可能的模型费用。")
    workflow = work.workflows.get(novel_id, workflow_id, lock=True, revision=payload.revision)
    work.workflows.ensure_idle(workflow_id)
    draft = WorkflowDraft.model_validate_json(workflow.definition_json)
    order, snapshots, _, _ = authorize(work, novel_id, draft, settings_data, secrets)
    return work.workflows.create_run(workflow, order, snapshots)


def act(work, run, payload, settings_data, secrets):
    repo = work.workflows
    tasks = repo.tasks(run.id)
    action = payload.action
    allowed = {
        "pause": ("queued", "running", "waiting"), "resume": ("paused", "interrupted"),
        "retry": ("failed",), "cancel": ACTIVE, "approve": ("waiting",), "reject": ("waiting",),
    }
    if run.status not in allowed[action]:
        raise HTTPException(409, "运行状态已变化，请刷新后重试。")
    if action == "pause":
        run.status = "paused"
        repo.log(run, "已暂停调度，已发出的请求可继续完成。", action="paused")
        return False
    if action in ("resume", "retry"):
        if run.status in ("interrupted", "failed") and not payload.confirm_retry:
            raise HTTPException(422, "请确认重试可能重复产生模型费用。")
        if action == "retry":
            repo.ensure_idle(run.workflow_id)
        check_snapshot(work, run, settings_data, secrets)
        for task in tasks.values():
            if task.status == "failed":
                task.status, task.error = "pending", ""
                repo.log(run, "节点已重新排队。", task)
        run.status = "running" if run.worker_id else "queued"
        repo.log(run, "用户确认重试。" if action == "retry" else "用户恢复运行。",
                 action="retried" if action == "retry" else "resumed")
        return not run.worker_id
    target = tasks.get(payload.node_id)
    if action != "cancel" and (not target or target.status != "waiting"):
        raise HTTPException(409, "该节点当前未等待审批。")
    if action == "approve":
        check_snapshot(work, run, settings_data, secrets)
        target.status = "completed"
        run.status = "queued"
        repo.log(run, "作者通过此节点，未修改正式数据。", target, action="approved")
        return True
    if action == "reject":
        target.status = "rejected"
        run.status = "rejected"
        repo.log(run, "作者拒绝审批，运行已终止。", target, action="rejected")
    else:
        run.status = "cancelled"
        repo.log(run, "作者取消运行。", action="cancelled")
    run.worker_id = None
    for task in tasks.values():
        if task.status in ("pending", "running", "waiting"):
            task.status = "cancelled"
            task.updated_at = repo.now()
    return False
