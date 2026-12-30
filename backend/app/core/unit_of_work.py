"""SQLAlchemy session scope and repositories for one atomic application operation."""
from sqlalchemy import event
from sqlalchemy.orm import Session

from backend.app.core.database import make_engine
from backend.app.models import Novel
from backend.app.repositories.system import (
    ProfileRepository,
    RunRepository,
    SettingsRepository,
    StatisticsRepository,
)
from backend.app.repositories.agents import AgentProfileRepository
from backend.app.repositories.agent_teams import AgentTeamRepository
from backend.app.repositories.proposals import ProposalRepository
from backend.app.repositories.workflows import WorkflowRepository
from backend.app.repositories.blueprints import BlueprintRepository
from backend.app.repositories.research import ResearchRepository
from backend.app.repositories.decisions import DecisionRepository
from backend.app.repositories.volumes import VolumeRepository
from backend.app.repositories.reports import ReportRepository
from backend.app.repositories.branches import BranchRepository
from backend.app.repositories.providers import AgentProviderRepository
from backend.app.repositories.characters import CharacterRepository
from backend.app.repositories.maps import WorldMapRepository
from backend.app.repositories.world_rules import WorldRuleEvidenceRepository
from backend.app.repositories.timelines import StoryTimelineRepository
from backend.app.repositories.foreshadowing import ForeshadowingRepository
from backend.app.repositories.plot import StoryPlotRepository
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
        self.workflows = WorkflowRepository(self.session, identifier, now, self.audit)
        self.blueprints = BlueprintRepository(self.session, identifier, now, self.audit)
        self.research = ResearchRepository(self.session, identifier, now, self.audit)
        self.decisions = DecisionRepository(self.session, identifier, now, self.audit)
        self.volumes = VolumeRepository(self.session, identifier, now, self.audit)
        self.reports = ReportRepository(self.session, identifier, now, self.audit)
        self.branches = BranchRepository(self, identifier, now)
        self.agents = AgentProfileRepository(self.session, identifier, now, self.audit)
        self.agent_teams = AgentTeamRepository(self.session, identifier, now, self.audit)
        self.providers = AgentProviderRepository(self.session, identifier, now, self.audit)
        self.novels = NovelRepository(self.session, identifier, now, words, self.audit)
        self.chapters = ChapterRepository(self.session, identifier, now, words, self.audit)
        self.entities = EntityRepository(self.session, identifier, now, self.audit)
        self.proposals = ProposalRepository(
            self.session, identifier, now, self.audit, self.chapters, self.entities, self.decisions
        )
        self.notes = NoteRepository(self.session, identifier, now)
        self.characters = CharacterRepository(self.session, identifier, now, self.audit)
        self.maps = WorldMapRepository(self.session, identifier, now, self.audit)
        self.rule_evidence = WorldRuleEvidenceRepository(
            self.session, identifier, now, self.audit
        )
        self.timelines = StoryTimelineRepository(self.session, identifier, now, self.audit)
        self.foreshadowing = ForeshadowingRepository(self.session, identifier, now, self.audit)
        self.plot = StoryPlotRepository(self.session, identifier, now, self.audit)
        self.settings = SettingsRepository(self.session, now, self.audit)
        self.profile = ProfileRepository(self.session, self.audit)
        self.runs = RunRepository(self.session, identifier, now, self.audit)
        self.statistics = StatisticsRepository(self.session)
        event.listen(self.session, "before_flush", self._delete_novel_maps)

    def _delete_novel_maps(self, session, _flush_context, _instances):
        novel_ids = [record.id for record in session.deleted if isinstance(record, Novel)]
        for novel_id in novel_ids:
            self.maps.delete_for_novel(novel_id)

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
