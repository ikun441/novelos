"""SQLAlchemy mappings for the NovelOS local application schema."""
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass


from backend.app.models.content import Chapter, ChapterVersion, Entity, EntityVersion, Note, Novel, ProjectType, Snapshot, WorldRuleEvidence
from backend.app.models.agents import AgentLongTermMemory, AgentProfile, AgentProjectMemory
from backend.app.models.agent_teams import AgentTeam, AgentTeamMember
from backend.app.models.proposals import Proposal, ProposalReanalysis
from backend.app.models.workflows import Workflow, WorkflowRun, WorkflowTask, WorkflowLog
from backend.app.models.blueprints import BookBlueprint, BookBlueprintRun
from backend.app.models.research import ResearchCitation, ResearchDocument
from backend.app.models.decisions import DecisionLink, DecisionRecord
from backend.app.models.volumes import ChapterVolume, VolumeChapter
from backend.app.models.reports import AnalysisReport
from backend.app.models.branches import StoryBranch, StoryBranchVersion
from backend.app.models.providers import AgentProvider
from backend.app.models.chapter_archives import ChapterDeletionArchive
from backend.app.models.characters import CharacterAppearance, CharacterDomainVersion, CharacterKnowledge, CharacterRelationship, CharacterState, CharacterStateSuggestion
from backend.app.models.system import AuditEvent, Run, Setting, Task, WritingLog
from backend.app.models.maps import WorldMap, WorldMapVersion
from backend.app.models.timelines import StoryEvent, StoryEventReference, StoryTimeline, StoryTimelineEvent
from backend.app.models.foreshadowing import Foreshadowing, ForeshadowingLink
from backend.app.models.plot import StoryPlotEdge, StoryPlotEdgeVersion, StoryPlotLevels, StoryPlotLine, StoryPlotLineVersion, StoryPlotNode, StoryPlotNodePlotLine, StoryPlotNodeReference, StoryPlotNodeVersion

__all__ = [
    "AnalysisReport",
    "AuditEvent",
    "AgentProfile",
    "AgentLongTermMemory",
    "AgentProjectMemory",
    "AgentProvider",
    "AgentTeam",
    "AgentTeamMember",
    "Base",
    "BookBlueprint",
    "BookBlueprintRun",
    "Chapter",
    "ChapterVersion",
    "ChapterVolume",
    "ChapterDeletionArchive",
    "CharacterAppearance",
    "CharacterDomainVersion",
    "CharacterKnowledge",
    "CharacterRelationship",
    "CharacterState",
    "CharacterStateSuggestion",
    "DecisionLink",
    "DecisionRecord",
    "Entity",
    "EntityVersion",
    "Foreshadowing",
    "ForeshadowingLink",
    "Note",
    "Novel",
    "ProjectType",
    "Proposal",
    "ProposalReanalysis",
    "ResearchCitation",
    "ResearchDocument",
    "Run",
    "Setting",
    "Snapshot",
    "StoryBranch",
    "StoryBranchVersion",
    "StoryEvent",
    "StoryEventReference",
    "StoryPlotEdge",
    "StoryPlotEdgeVersion",
    "StoryPlotLevels",
    "StoryPlotLine",
    "StoryPlotNode",
    "StoryPlotNodePlotLine",
    "StoryPlotNodeReference",
    "StoryPlotNodeVersion",
    "StoryTimeline",
    "StoryTimelineEvent",
    "Task",
    "VolumeChapter",
    "WritingLog",
    "Workflow",
    "WorkflowRun",
    "WorkflowTask",
    "WorkflowLog",
    "WorldMap",
    "WorldMapVersion",
    "WorldRuleEvidence",
]
