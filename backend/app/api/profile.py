"""Author profile endpoints; database transactions belong to the host application."""
from fastapi import APIRouter
from backend.app.services.profile import ProfileUpdate, read_profile, update_profile


def profile_router(database_factory):
    router = APIRouter(prefix="/api/profile", tags=["Author profile"])

    @router.get("")
    def get_author_profile():
        with database_factory() as connection:
            return read_profile(connection)

    @router.put("")
    def put_author_profile(payload: ProfileUpdate):
        with database_factory() as connection:
            return update_profile(connection, payload)

    return router
