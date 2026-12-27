"""Read-only Agent analyses with explicit scope, preview and traceable reruns."""
from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from starlette.concurrency import run_in_threadpool

from backend.app.schemas.reports import (
    TARGET_SCOPES, ReportDetail, ReportDraft, ReportOptions, ReportPage, ReportPreview, ReportRequest, ReportRerun, Scope,
)
from backend.app.services.report_access import detail, prepare_plan, report_options


def reports_router(work_factory, settings_data, secrets, schedule, stop):
    router = APIRouter(prefix="/api/novels/{novel_id}/reports", tags=["Analysis reports"])

    @router.get("/options", response_model=ReportOptions, response_model_exclude_unset=True)
    def options(novel_id: str):
        with work_factory() as work:
            work.session.connection().exec_driver_sql("BEGIN")
            return report_options(work, novel_id, settings_data, secrets)

    @router.post("/preview", response_model=ReportPreview)
    def preview(novel_id: str, payload: ReportDraft):
        with work_factory() as work:
            work.session.connection().exec_driver_sql("BEGIN")
            return prepare_plan(work, novel_id, payload, settings_data, secrets).preview(novel_id)

    @router.get("", response_model=ReportPage)
    def history(novel_id: str, scope: Scope | Literal[""] = "", target_id: str = Query("", max_length=120),
                limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0, le=2**53 - 1)):
        if target_id and (scope not in TARGET_SCOPES or not target_id.strip() or "\x00" in target_id):
            raise HTTPException(422, "请选择有效的分析范围和目标。")
        with work_factory() as work:
            work.session.connection().exec_driver_sql("BEGIN")
            return work.reports.list(novel_id, scope, target_id, limit, offset)

    @router.get("/{report_id}", response_model=ReportDetail)
    def get(novel_id: str, report_id: str):
        with work_factory() as work:
            work.session.connection().exec_driver_sql("BEGIN")
            return detail(work, work.reports.get(novel_id, report_id))

    def enqueue(novel_id, payload, previous_id=None):
        with work_factory() as work:
            work.session.connection().exec_driver_sql("BEGIN IMMEDIATE")
            if previous_id:
                previous = work.reports.get(novel_id, previous_id)
                payload = ReportRequest(scope=previous.scope, target_id=previous.target_id, focus=previous.focus,
                                        profile_id=payload.profile_id, expected_snapshot=payload.expected_snapshot)
            work.reports.require_idle(novel_id)
            plan = prepare_plan(work, novel_id, payload, settings_data, secrets)
            if payload.expected_snapshot != plan.snapshot:
                raise HTTPException(409, "分析来源、档案或模型配置已变化，请重新核对预览。")
            report = work.reports.create(novel_id, payload, plan, previous_id)
            return detail(work, report, created=True)

    @router.post("", status_code=202, response_model=ReportDetail)
    async def create(novel_id: str, payload: ReportRequest):
        result = await run_in_threadpool(enqueue, novel_id, payload)
        schedule(result["id"])
        return result

    @router.post("/{report_id}/rerun", status_code=202, response_model=ReportDetail)
    async def rerun(novel_id: str, report_id: str, payload: ReportRerun):
        result = await run_in_threadpool(enqueue, novel_id, payload, report_id)
        schedule(result["id"])
        return result

    @router.post("/{report_id}/cancel", response_model=ReportDetail)
    async def cancel(novel_id: str, report_id: str):
        with work_factory() as work:
            changed = work.reports.cancel(novel_id, report_id)
        if changed:
            stop(report_id)
        return await run_in_threadpool(get, novel_id, report_id)

    return router
