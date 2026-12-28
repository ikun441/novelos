from fastapi import HTTPException

from backend.app.repositories.blueprints import ACTIVE
from backend.app.schemas.blueprints import BlueprintAction, BlueprintGenerate
from backend.app.services.blueprint_access import resolve_profiles, stored_grants


def start_generation(work, blueprint, payload: BlueprintGenerate, settings_data, secrets):
    if not payload.confirm_run:
        raise HTTPException(422, "请确认启动整书蓝图生成及可能的模型费用。")
    _, _, snapshots = resolve_profiles(work, blueprint, settings_data, secrets)
    return work.blueprints.create_run(blueprint, payload.stage, snapshots)


def act(work, blueprint, payload: BlueprintAction, settings_data, secrets):
    repo = work.blueprints
    run = repo.latest_run(blueprint)
    if run is None or run.id != payload.run_id:
        raise HTTPException(409, "当前蓝图运行已变更或不存在，请刷新。")
    if payload.action == "pause":
        if run.status not in ("queued", "running"):
            raise HTTPException(409, "当前运行不能暂停，请刷新后重试。")
        repo.save_run(run, status="paused")
        return False
    if payload.action == "cancel":
        if run.status not in ACTIVE:
            raise HTTPException(409, "当前运行已结束，请刷新后重试。")
        repo.save_run(run, status="cancelled", worker_id=None, error="作者取消了本次生成。")
        return False
    if payload.action == "resume" and run.status not in ("paused", "interrupted"):
        raise HTTPException(409, "当前运行不能恢复，请刷新后重试。")
    if payload.action == "retry" and run.status != "failed":
        raise HTTPException(409, "只有失败的运行可以重试。")
    if run.status in ("failed", "interrupted") and not payload.confirm_retry:
        raise HTTPException(422, "请确认继续生成可能重复产生模型费用。")
    if blueprint.revision != run.blueprint_revision:
        raise HTTPException(409, "草稿已编辑，请按最新版本重新生成。")
    resolve_profiles(work, blueprint, settings_data, secrets, expected=stored_grants(run.grants_json))
    if run.worker_id:
        repo.save_run(run, status="running", error="")
        return False
    repo.save_run(run, status="queued", error="")
    return True
