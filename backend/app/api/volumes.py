"""Read or atomically replace a novel's volume structure."""
from fastapi import APIRouter

from backend.app.schemas.volumes import VolumeStructure, VolumeStructureUpdate


def volumes_router(work_factory):
    router = APIRouter(prefix="/api/novels/{novel_id}/volumes", tags=["Chapter volumes"])

    @router.get("", response_model=VolumeStructure)
    def get_volumes(novel_id: str):
        with work_factory() as work:
            work.session.connection().exec_driver_sql("BEGIN")
            return work.volumes.get(novel_id)

    @router.put("", response_model=VolumeStructure)
    def save_volumes(novel_id: str, payload: VolumeStructureUpdate):
        with work_factory() as work:
            return work.volumes.save(novel_id, payload)

    return router
