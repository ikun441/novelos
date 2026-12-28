"""Serial, revocable report generation; never writes into manuscript or canon."""
import asyncio
import json
import logging

import httpx
from fastapi import HTTPException

from backend.app.services.agent_configuration import agent_instructions
from backend.app.services.report_access import INSTRUCTIONS, digest, resolve_profile
from backend.app.services.report_prompts import ReportInputsChanged, generate_report, prepare_report
from backend.app.services.report_sources import report_materials


logger = logging.getLogger("novelos.reports")
FAILED = "分析未完成，请检查模型、输出长度与网络后重试。"


def _inputs(work, report, settings_data, secrets):
    try:
        profile, settings, grants = resolve_profile(work, report.novel_id, report.profile_id, settings_data, secrets)
        if digest(grants) != digest(json.loads(report.grants_json)):
            raise ReportInputsChanged()
        material = report_materials(work.session, report.novel_id, report.scope, report.target_id, set(grants["capabilities"]))
    except (HTTPException, ValueError, TypeError, KeyError, RecursionError):
        raise ReportInputsChanged() from None
    if digest(material) != report.source_digest:
        raise ReportInputsChanged()
    return profile, settings, material["materials"]


def _identity(report):
    return tuple(getattr(report, field) for field in (
        "novel_id", "profile_id", "scope", "target_id", "focus", "grants_json",
        "source_digest", "sources_json", "model",
    ))


async def execute_report(report_id, work_factory, settings_data, secrets, generate_text):
    with work_factory() as work:
        worker_id = work.reports.claim(report_id)
    if not worker_id:
        return

    def load():
        with work_factory() as work:
            work.session.connection().exec_driver_sql("BEGIN")
            report = work.reports.owned(report_id, worker_id)
            if not report:
                return None
            profile, settings, materials = _inputs(work, report, settings_data, secrets)
            system = agent_instructions(profile) + INSTRUCTIONS
            prompts = prepare_report(materials, report.scope, report.focus, system)
            return report.scope, report.focus, system, profile["model_params"], settings, prompts, _identity(report)

    def check(output=None):
        with work_factory() as work:
            work.session.connection().exec_driver_sql("BEGIN IMMEDIATE" if output is not None else "BEGIN")
            report = work.reports.owned(report_id, worker_id)
            if not report:
                return False
            if _identity(report) != identity:
                raise ReportInputsChanged()
            _, current, _ = _inputs(work, report, settings_data, secrets)
            if settings != current:
                raise ReportInputsChanged()
            if output is not None:
                work.reports.finish(report_id, worker_id, "completed", content=output)
            return True

    def stop(status, reason):
        with work_factory() as work:
            work.reports.finish(report_id, worker_id, status, error=reason)

    try:
        prepared = await asyncio.to_thread(load)
        if not prepared:
            return
        scope, focus, system, params, settings, prompts, identity = prepared
        async with httpx.AsyncClient(timeout=900) as client:
            async def request(prompt, intermediate):
                if not await asyncio.to_thread(check):
                    raise asyncio.CancelledError
                limit = params.get("max_output_tokens") or 4000
                if intermediate:
                    limit = min(limit, 1800)
                async with asyncio.timeout(900):
                    result = await generate_text(client, settings, system, prompt, limit, params)
                if isinstance(result, str) and settings["api_key"] in result:
                    raise ValueError("Unexpected provider credentials in response")
                if intermediate and not await asyncio.to_thread(check):
                    raise asyncio.CancelledError
                return result

            output = await generate_report(prompts, scope, focus, system, request)
            await asyncio.to_thread(check, output)
    except asyncio.CancelledError:
        stop("interrupted", "服务已中断，请核对来源后重新分析。")
        raise
    except ReportInputsChanged as error:
        stop("failed", error.detail)
    except HTTPException:
        stop("failed", FAILED)
    except Exception as error:
        logger.error("Analysis failed: %s", type(error).__name__)
        stop("failed", FAILED)
