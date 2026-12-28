from fastapi import APIRouter, HTTPException

from backend.app.schemas.blueprints import (
    BlueprintAction, BlueprintAdoptionPreview, BlueprintAdoptionRequest, BlueprintAdoptionResult,
    BlueprintCreate, BlueprintGenerate, BlueprintModuleUpdate, BlueprintProfilesUpdate,
    BlueprintPublish, BlueprintRevision, Stage,
)
from backend.app.services.blueprint_access import assigned_profiles
from backend.app.services.blueprint_actions import act, start_generation
from backend.app.services.blueprint_adoption import adopt_entries, preview_adoption


def blueprints_router(work_factory, settings_data, secrets, schedule):
    router = APIRouter(prefix="/api/novels/{novel_id}/blueprints", tags=["Book Blueprints"])

    @router.get("")
    def list_blueprints(novel_id: str):
        with work_factory() as work:
            return work.blueprints.list(novel_id)

    @router.post("", status_code=201)
    def create_blueprint(novel_id: str, payload: BlueprintCreate):
        with work_factory() as work:
            assigned_profiles(work, novel_id, payload.profiles)
            return work.blueprints.create(novel_id, payload)

    @router.get("/{blueprint_id}")
    def get_blueprint(novel_id: str, blueprint_id: str):
        with work_factory() as work:
            return work.blueprints.view(work.blueprints.get(novel_id, blueprint_id))

    @router.put("/{blueprint_id}/profiles")
    def update_profiles(novel_id: str, blueprint_id: str, payload: BlueprintProfilesUpdate):
        if not payload.confirm_update:
            raise HTTPException(422, "请确认保存六个阶段的 Agent 分工。")
        with work_factory() as work:
            blueprint = work.blueprints.get(novel_id, blueprint_id, payload.revision, idle=True)
            assigned_profiles(work, novel_id, payload.profiles)
            work.blueprints.update_profiles(blueprint, payload.profiles)
            return work.blueprints.view(blueprint)

    @router.post("/{blueprint_id}/generate", status_code=202)
    async def generate(novel_id: str, blueprint_id: str, payload: BlueprintGenerate):
        with work_factory() as work:
            blueprint = work.blueprints.get(novel_id, blueprint_id, payload.revision, idle=True)
            run = start_generation(work, blueprint, payload, settings_data, secrets)
            result = work.blueprints.view(blueprint)
        schedule(run.id)
        return result

    @router.post("/{blueprint_id}/actions")
    async def actions(novel_id: str, blueprint_id: str, payload: BlueprintAction):
        with work_factory() as work:
            blueprint = work.blueprints.get(novel_id, blueprint_id, payload.revision)
            resume = act(work, blueprint, payload, settings_data, secrets)
            result = work.blueprints.view(blueprint)
        if resume:
            schedule(payload.run_id)
        return result

    @router.put("/{blueprint_id}/modules/{stage}")
    def module(novel_id: str, blueprint_id: str, stage: Stage, payload: BlueprintModuleUpdate):
        with work_factory() as work:
            blueprint = work.blueprints.get(novel_id, blueprint_id, payload.revision, idle=True)
            work.blueprints.update_modules(blueprint, stage, payload.content, payload.decision)
            return work.blueprints.view(blueprint)

    @router.post("/{blueprint_id}/accept-all")
    def accept_all(novel_id: str, blueprint_id: str, payload: BlueprintRevision):
        with work_factory() as work:
            blueprint = work.blueprints.get(novel_id, blueprint_id, payload.revision, idle=True)
            work.blueprints.accept_all(blueprint)
            return work.blueprints.view(blueprint)

    @router.post("/{blueprint_id}/publish")
    def publish(novel_id: str, blueprint_id: str, payload: BlueprintPublish):
        if not payload.confirm_publish:
            raise HTTPException(422, "请确认保存为正式蓝图框架。")
        with work_factory() as work:
            blueprint = work.blueprints.get(novel_id, blueprint_id, payload.revision, idle=True)
            work.blueprints.publish(blueprint, payload.stages)
            return work.blueprints.view(blueprint)

    @router.get("/{blueprint_id}/adoption", response_model=BlueprintAdoptionPreview)
    def adoption(novel_id: str, blueprint_id: str):
        with work_factory() as work:
            blueprint = work.blueprints.get(novel_id, blueprint_id)
            return preview_adoption(work, blueprint)

    @router.post("/{blueprint_id}/adoption", response_model=BlueprintAdoptionResult)
    def create_entries(novel_id: str, blueprint_id: str, payload: BlueprintAdoptionRequest):
        with work_factory() as work:
            blueprint = work.blueprints.get(novel_id, blueprint_id, payload.revision, idle=True)
            return adopt_entries(work, blueprint, payload)

    return router
