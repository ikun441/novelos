"""SQLAlchemy session scope and repositories for one atomic application operation."""
from sqlalchemy.orm import Session

from backend.app.core.database import make_engine
from backend.app.repositories.system import (
    ProfileRepository,
    RunRepository,
    SettingsRepository,
    StatisticsRepository,
)
from backend.app.repositories.characters import CharacterRepository
from backend.app.repositories.writing import (
    AuditRepository,
    ChapterRepository,
    EntityRepository,
    NoteRepository,
    NovelRepository,
)


class UnitOfWork:
    def __init__(self, database_path, now, identifier, words):
        self.engine = make_engine(database_path)
        self.session = Session(self.engine, expire_on_commit=False)
        self.audit = AuditRepository(self.session, identifier, now)
        self.novels = NovelRepository(self.session, identifier, now, words, self.audit)
        self.chapters = ChapterRepository(self.session, identifier, now, words, self.audit)
        self.notes = NoteRepository(self.session, identifier, now)
        self.entities = EntityRepository(self.session, identifier, now, self.audit)
        self.characters = CharacterRepository(self.session, identifier, now, self.audit)
        self.settings = SettingsRepository(self.session)
        self.profile = ProfileRepository(self.session, self.audit)
        self.runs = RunRepository(self.session, identifier, now, self.audit)
        self.statistics = StatisticsRepository(self.session)

    def __enter__(self):
        return self

    def __exit__(self, error_type, error, traceback):
        try:
            if error_type is None:
                self.session.commit()
            else:
                self.session.rollback()
        finally:
            self.session.close()
            self.engine.dispose()
        return False
