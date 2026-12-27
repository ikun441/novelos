"""Project-isolated report history, queue and conditional terminal transitions."""
import json

from fastapi import HTTPException
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from backend.app.models import AnalysisReport, Novel
from backend.app.schemas.reports import ReportSummary


ACTIVE = ("queued", "running")
SUMMARY_COLUMNS = tuple(getattr(AnalysisReport, name) for name in ReportSummary.model_fields)


class ReportRepository:
    def __init__(self, session: Session, identifier, now, audit):
        self.session = session
        self.identifier = identifier
        self.now = now
        self.audit = audit

    def get(self, novel_id, report_id):
        report = self.session.get(AnalysisReport, report_id)
        if report is None or report.novel_id != novel_id:
            raise HTTPException(404, "未找到本书的分析报告。")
        return report

    def list(self, novel_id, scope, target_id, limit, offset):
        if not self.session.scalar(select(Novel.id).where(Novel.id == novel_id)):
            raise HTTPException(404, "作品不存在，或已被删除。")
        filters = [AnalysisReport.novel_id == novel_id]
        if scope:
            filters.append(AnalysisReport.scope == scope)
        if target_id:
            filters.append(AnalysisReport.target_id == target_id)
        total = self.session.scalar(select(func.count()).select_from(AnalysisReport).where(*filters))
        items = self.session.execute(select(*SUMMARY_COLUMNS).where(*filters).order_by(
            AnalysisReport.status.in_(ACTIVE).desc(), AnalysisReport.created_at.desc(), AnalysisReport.id.desc(),
        ).limit(limit).offset(offset)).mappings().all()
        return {"novel_id": novel_id, "total": total, "items": items}

    def require_idle(self, novel_id):
        if self.session.scalar(select(AnalysisReport.id).where(
            AnalysisReport.novel_id == novel_id, AnalysisReport.status.in_(ACTIVE),
        )):
            raise HTTPException(409, "本书已有进行中的分析，请等待完成或先取消。")

    def create(self, novel_id, payload, plan, previous_id):
        stamp = self.now()
        report = AnalysisReport(
            id=self.identifier("report"), novel_id=novel_id, previous_id=previous_id,
            scope=payload.scope, target_id=payload.target_id, title=plan.title, focus=payload.focus.strip(),
            profile_id=payload.profile_id, profile_name=plan.profile["name"], model=plan.settings["model"],
            grants_json=json.dumps(plan.grants, ensure_ascii=False), source_digest=plan.source_digest,
            sources_json=json.dumps(plan.sources, ensure_ascii=False), source_count=len(plan.sources),
            status="queued", worker_id=None, content="", error="", created_at=stamp, updated_at=stamp,
        )
        self.session.add(report)
        self.session.flush()
        self._audit(report.id, novel_id, report.status)
        return report

    def _audit(self, report_id, novel_id, status):
        self.audit.record("report." + status, "analysis_report", report_id, {"novel_id": novel_id, "status": status})

    def _transition(self, *conditions, status, worker_id=None, content="", error=""):
        rows = self.session.execute(update(AnalysisReport).where(*conditions).values(
            status=status, worker_id=worker_id, content=content, error=error, updated_at=self.now(),
        ).returning(AnalysisReport.id, AnalysisReport.novel_id).execution_options(synchronize_session=False)).all()
        for report_id, novel_id in rows:
            self._audit(report_id, novel_id, status)
        return bool(rows)

    def claim(self, report_id):
        worker_id = self.identifier("report-worker")
        changed = self._transition(AnalysisReport.id == report_id, AnalysisReport.status == "queued",
                                   status="running", worker_id=worker_id)
        return worker_id if changed else None

    def owned(self, report_id, worker_id):
        return self.session.scalar(select(AnalysisReport).where(
            AnalysisReport.id == report_id, AnalysisReport.worker_id == worker_id, AnalysisReport.status == "running",
        ))

    def finish(self, report_id, worker_id, status, *, content="", error=""):
        return self._transition(AnalysisReport.id == report_id, AnalysisReport.worker_id == worker_id,
                                AnalysisReport.status == "running", status=status, content=content, error=error)

    def cancel(self, novel_id, report_id):
        return self._transition(AnalysisReport.novel_id == novel_id, AnalysisReport.id == report_id,
                                AnalysisReport.status.in_(ACTIVE), status="cancelled")

    def interrupt_stale_runs(self):
        self._transition(AnalysisReport.status.in_(ACTIVE), status="interrupted",
                         error="服务已中断，请核对来源后重新分析。")
