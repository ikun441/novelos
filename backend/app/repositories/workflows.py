import json

from fastapi import HTTPException
from sqlalchemy import select, update

from backend.app.models import Novel, Workflow, WorkflowLog, WorkflowRun, WorkflowTask
from backend.app.repositories.mutations import affected_rows
from backend.app.schemas.workflows import WorkflowDraft, validate_workflow


ACTIVE = ("queued", "running", "waiting", "paused", "interrupted")


class WorkflowRepository:
    def __init__(self, session, identifier, now, audit):
        self.session = session
        self.identifier = identifier
        self.now = now
        self.audit = audit

    def get(self, novel_id, workflow_id, *, lock=False, revision=None):
        filters = (Workflow.novel_id == novel_id, Workflow.id == workflow_id)
        if lock:
            self.session.execute(update(Workflow).where(*filters).values(
                updated_at=Workflow.updated_at,
            ))
        workflow = self.session.scalar(select(Workflow).where(*filters).execution_options(populate_existing=True))
        if workflow is None:
            raise HTTPException(404, "当前作品中不存在该工作流。")
        if revision is not None and workflow.revision != revision:
            raise HTTPException(409, "工作流版本已变化，请刷新后比较。")
        return workflow

    @staticmethod
    def view(workflow):
        return json.loads(workflow.definition_json) | {
            "id": workflow.id, "novel_id": workflow.novel_id, "revision": workflow.revision,
            "created_at": workflow.created_at, "updated_at": workflow.updated_at,
        }

    def list(self, novel_id):
        if self.session.get(Novel, novel_id) is None:
            raise HTTPException(404, "作品不存在。")
        rows = self.session.scalars(select(Workflow).where(Workflow.novel_id == novel_id).order_by(
            Workflow.updated_at.desc(), Workflow.id,
        ))
        return [self.view(row) for row in rows]

    def save(self, novel_id, payload, workflow_id=None):
        if workflow_id:
            workflow = self.get(novel_id, workflow_id, lock=True, revision=payload.revision)
            workflow.revision += 1
        else:
            workflow = Workflow(id=self.identifier("workflow"), novel_id=novel_id,
                                revision=1, created_at=self.now())
        validate_workflow(self.session, novel_id, payload)
        workflow.definition_json = payload.model_dump_json(exclude={"revision"})
        workflow.updated_at = self.now()
        self.session.add(workflow)
        self.audit.record("workflow.updated" if workflow_id else "workflow.created", "workflow", workflow.id, {
            "novel_id": novel_id, "revision": workflow.revision, "node_count": len(payload.nodes),
        })
        return self.view(workflow)

    def ensure_idle(self, workflow_id):
        if self.session.scalar(select(WorkflowRun.id).where(
            WorkflowRun.workflow_id == workflow_id, WorkflowRun.status.in_(ACTIVE),
        )):
            raise HTTPException(409, "该工作流尚有活动运行，请先处理或取消。")

    def delete(self, novel_id, workflow_id, revision):
        workflow = self.get(novel_id, workflow_id, lock=True, revision=revision)
        self.ensure_idle(workflow_id)
        self.audit.record("workflow.deleted", "workflow", workflow_id, {"novel_id": novel_id, "revision": revision})
        self.session.delete(workflow)

    def tasks(self, run_id):
        rows = self.session.scalars(select(WorkflowTask).where(
            WorkflowTask.run_id == run_id,
        ).order_by(WorkflowTask.position))
        return {task.node_id: task for task in rows}

    def get_run(self, novel_id, workflow_id, run_id, *, lock=False):
        filters = (WorkflowRun.novel_id == novel_id, WorkflowRun.workflow_id == workflow_id, WorkflowRun.id == run_id)
        if lock:
            self.session.execute(update(WorkflowRun).where(*filters).values(updated_at=WorkflowRun.updated_at))
        run = self.session.scalar(select(WorkflowRun).where(*filters).execution_options(populate_existing=True))
        if not run:
            raise HTTPException(404, "此作品的工作流中不存在该次运行。")
        return run

    @staticmethod
    def summary(run):
        return {key: getattr(run, key) for key in (
            "id", "novel_id", "workflow_id", "workflow_revision", "status", "created_at", "updated_at",
        )}

    def history(self, novel_id, workflow_id):
        self.get(novel_id, workflow_id)
        rows = self.session.execute(select(
            WorkflowRun.id, WorkflowRun.novel_id, WorkflowRun.workflow_id, WorkflowRun.workflow_revision,
            WorkflowRun.status, WorkflowRun.created_at, WorkflowRun.updated_at,
        ).where(WorkflowRun.workflow_id == workflow_id, WorkflowRun.novel_id == novel_id).order_by(
            WorkflowRun.created_at.desc(), WorkflowRun.id.desc(),
        ).limit(30))
        return [self.summary(row) for row in rows]

    def detail(self, run):
        nodes = {node.id: node for node in WorkflowDraft.model_validate_json(run.definition_json).nodes}
        tasks = [{
            "node_id": task.node_id, "title": nodes[task.node_id].title, "kind": nodes[task.node_id].kind,
            "status": task.status, "attempts": task.attempts, "output": task.output,
            "error": task.error, "updated_at": task.updated_at,
        } for task in self.tasks(run.id).values()]
        logs = self.session.execute(select(
            WorkflowLog.node_id, WorkflowLog.message, WorkflowLog.created_at,
        ).where(WorkflowLog.run_id == run.id).order_by(WorkflowLog.id.desc()).limit(500)).mappings().all()
        return self.summary(run) | {"tasks": tasks, "logs": list(reversed(logs))}

    def log(self, run, message, task=None, action=None):
        run.updated_at = self.now()
        if task:
            task.updated_at = run.updated_at
        self.session.add(WorkflowLog(
            run_id=run.id, node_id=task.node_id if task else None, message=message, created_at=run.updated_at,
        ))
        if action:
            self.audit.record("workflow_run." + action, "workflow_run", run.id, {
                "novel_id": run.novel_id, "revision": run.workflow_revision, "status": run.status,
                "node_id": task.node_id if task else None,
            })

    def create_run(self, workflow, order, grants):
        stamp = self.now()
        run = WorkflowRun(
            id=self.identifier("workflow-run"), workflow_id=workflow.id, novel_id=workflow.novel_id,
            workflow_revision=workflow.revision, definition_json=workflow.definition_json,
            grants_json=json.dumps(grants, ensure_ascii=False), status="queued", created_at=stamp, updated_at=stamp,
        )
        self.session.add(run)
        self.session.flush()
        for position, node_id in enumerate(order):
            self.session.add(WorkflowTask(run_id=run.id, node_id=node_id, position=position,
                                          status="pending", output="", error="", attempts=0,
                                          sources_json="[]", updated_at=stamp))
        self.log(run, "已保存工作流快照与节点任务。", action="started")
        return run

    def queued_ids(self, limit: int, active: tuple[str, ...], before: str | None = None) -> tuple[str, ...]:
        query = select(WorkflowRun.id).where(WorkflowRun.status == "queued", WorkflowRun.worker_id.is_(None))
        if active:
            query = query.where(WorkflowRun.id.not_in(active))
        if before is not None:
            query = query.where(WorkflowRun.updated_at <= before)
        return tuple(self.session.scalars(query.order_by(WorkflowRun.created_at, WorkflowRun.id).limit(limit)))

    def claim(self, run_id):
        token = self.identifier("worker")
        claimed = self.session.execute(update(WorkflowRun).where(
            WorkflowRun.id == run_id, WorkflowRun.status == "queued", WorkflowRun.worker_id.is_(None),
        ).values(worker_id=token, status="running", updated_at=self.now()))
        if affected_rows(claimed) != 1:
            return None
        if self.session.scalar(select(WorkflowTask.node_id).where(
            WorkflowTask.run_id == run_id, WorkflowTask.status == "running",
        )) is not None:
            self.interrupt(self.session.get(WorkflowRun, run_id))
            return None
        return token

    def owned(self, run_id, token):
        if not token:
            return None
        matched = self.session.execute(update(WorkflowRun).where(
            WorkflowRun.id == run_id, WorkflowRun.worker_id == token,
            WorkflowRun.status.in_(("running", "paused")),
        ).values(updated_at=WorkflowRun.updated_at))
        return self.session.get(WorkflowRun, run_id) if affected_rows(matched) else None

    def timeout(self, run):
        run.status, run.worker_id = "failed", None
        message = "工作流本次执行超时，已停止调度。已发出的请求可能仍计费，请确认后重试。"
        for task in self.tasks(run.id).values():
            if task.status == "running":
                task.status, task.error = "failed", message
                self.log(run, message, task)
        self.log(run, message, action="timed_out")

    def interrupt(self, run):
        run.status = "interrupted"
        run.worker_id = None
        for task in self.tasks(run.id).values():
            if task.status == "running":
                task.status = "pending"
                self.log(run, "节点执行中断，恢复前需确认可能重复的模型请求。", task)
        self.log(run, "服务中断，已保留完成的节点，请确认后恢复。", action="interrupted")

    def interrupt_stale_runs(self):
        tasks = select(WorkflowTask.node_id).where(WorkflowTask.run_id == WorkflowRun.id)
        started = tasks.where((WorkflowTask.status != "pending") | (WorkflowTask.attempts > 0)).exists()
        unfinished = tasks.where(
            WorkflowTask.status.in_(("running", "failed")) |
            ((WorkflowTask.status == "pending") & (WorkflowTask.attempts > 0))
        ).exists()
        for run in self.session.scalars(select(WorkflowRun).where(
            (WorkflowRun.status == "running") |
            ((WorkflowRun.status == "queued") & (WorkflowRun.worker_id.is_not(None) | started | ~tasks.exists())) |
            ((WorkflowRun.status == "paused") & (WorkflowRun.worker_id.is_not(None) | unfinished)),
        )).all():
            self.interrupt(run)
