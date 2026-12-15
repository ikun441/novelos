"""Author profile endpoints; database transactions belong to the host application."""
from fastapi import APIRouter
from backend.app.services.profile import ProfileUpdate, normalize_avatar


def profile_router(unit_of_work_factory):
    router = APIRouter(prefix="/api/profile", tags=["Author profile"])

    @router.get("")
    def get_author_profile():
        with unit_of_work_factory() as unit_of_work:
            return unit_of_work.profile.get()

    @router.put("")
    def put_author_profile(payload: ProfileUpdate):
        avatar = normalize_avatar(payload.avatar_data_url)
        with unit_of_work_factory() as unit_of_work:
            return unit_of_work.profile.update(payload.nickname, avatar, payload.revision)

    return router
