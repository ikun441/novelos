"""Structured character state, knowledge, appearance, and relationship records."""
from sqlalchemy import Boolean, ForeignKey, Integer, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.models import Base


class CharacterState(Base):
    __tablename__ = "character_states"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    character_id: Mapped[str] = mapped_column(Text, ForeignKey("entities.id", ondelete="CASCADE"), unique=True)
    location_entity_id: Mapped[str | None] = mapped_column(Text, ForeignKey("entities.id", ondelete="SET NULL"))
    story_time: Mapped[str] = mapped_column(Text, default="")
    trigger_chapter_id: Mapped[str | None] = mapped_column(Text, ForeignKey("chapters.id", ondelete="SET NULL"))
    faction_entity_id: Mapped[str | None] = mapped_column(Text, ForeignKey("entities.id", ondelete="SET NULL"))
    action: Mapped[str] = mapped_column(Text, default="")
    goal: Mapped[str] = mapped_column(Text, default="")
    mental_state: Mapped[str] = mapped_column(Text, default="")
    recent_event_entity_id: Mapped[str | None] = mapped_column(Text, ForeignKey("entities.id", ondelete="SET NULL"))
    next_appearance_chapter_id: Mapped[str | None] = mapped_column(Text, ForeignKey("chapters.id", ondelete="SET NULL"))
    variables_json: Mapped[str] = mapped_column(Text, default="[]")
    revision: Mapped[int] = mapped_column(Integer, default=1)
    updated_at: Mapped[str] = mapped_column(Text)


class CharacterKnowledge(Base):
    __tablename__ = "character_knowledge"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    character_id: Mapped[str] = mapped_column(Text, ForeignKey("entities.id", ondelete="CASCADE"))
    title: Mapped[str] = mapped_column(Text)
    description: Mapped[str] = mapped_column(Text, default="")
    awareness: Mapped[str] = mapped_column(Text)
    certainty: Mapped[int] = mapped_column(Integer, default=100)
    target_type: Mapped[str | None] = mapped_column(Text)
    target_id: Mapped[str | None] = mapped_column(Text)
    source_chapter_id: Mapped[str | None] = mapped_column(Text, ForeignKey("chapters.id", ondelete="SET NULL"))
    story_time: Mapped[str] = mapped_column(Text, default="")
    reason: Mapped[str] = mapped_column(Text, default="")
    revision: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[str] = mapped_column(Text)
    updated_at: Mapped[str] = mapped_column(Text)


class CharacterAppearance(Base):
    __tablename__ = "character_appearances"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    character_id: Mapped[str] = mapped_column(Text, ForeignKey("entities.id", ondelete="CASCADE"))
    chapter_id: Mapped[str | None] = mapped_column(Text, ForeignKey("chapters.id", ondelete="SET NULL"))
    event_entity_id: Mapped[str | None] = mapped_column(Text, ForeignKey("entities.id", ondelete="SET NULL"))
    story_time: Mapped[str] = mapped_column(Text, default="")
    appearance_type: Mapped[str] = mapped_column(Text, default="actual")
    role_in_scene: Mapped[str] = mapped_column(Text, default="")
    summary: Mapped[str] = mapped_column(Text, default="")
    revision: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[str] = mapped_column(Text)
    updated_at: Mapped[str] = mapped_column(Text)


class CharacterRelationship(Base):
    __tablename__ = "character_relationships"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    novel_id: Mapped[str] = mapped_column(Text, ForeignKey("novels.id", ondelete="CASCADE"))
    left_character_id: Mapped[str] = mapped_column(Text, ForeignKey("entities.id", ondelete="CASCADE"))
    right_character_id: Mapped[str] = mapped_column(Text, ForeignKey("entities.id", ondelete="CASCADE"))
    relation_type: Mapped[str] = mapped_column(Text)
    strength: Mapped[int] = mapped_column(Integer, default=50)
    is_public: Mapped[bool] = mapped_column(Boolean, default=True)
    left_perception: Mapped[str] = mapped_column(Text, default="")
    right_perception: Mapped[str] = mapped_column(Text, default="")
    start_story_time: Mapped[str] = mapped_column(Text, default="")
    end_story_time: Mapped[str] = mapped_column(Text, default="")
    change_reason: Mapped[str] = mapped_column(Text, default="")
    event_entity_id: Mapped[str | None] = mapped_column(Text, ForeignKey("entities.id", ondelete="SET NULL"))
    status: Mapped[str] = mapped_column(Text, default="active")
    revision: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[str] = mapped_column(Text)
    updated_at: Mapped[str] = mapped_column(Text)


class CharacterDomainVersion(Base):
    __tablename__ = "character_domain_versions"
    __table_args__ = (UniqueConstraint("character_id", "record_type", "record_id", "revision", name="ux_character_domain_version_owner"),)

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    character_id: Mapped[str] = mapped_column(Text, ForeignKey("entities.id", ondelete="CASCADE"))
    record_type: Mapped[str] = mapped_column(Text)
    record_id: Mapped[str] = mapped_column(Text)
    revision: Mapped[int] = mapped_column(Integer)
    snapshot_json: Mapped[str] = mapped_column(Text)
    reason: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[str] = mapped_column(Text)


class CharacterStateSuggestion(Base):
    __tablename__ = "character_state_suggestions"
    __table_args__ = (UniqueConstraint("run_id", name="ux_character_state_suggestion_run"),)

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    character_id: Mapped[str] = mapped_column(Text, ForeignKey("entities.id", ondelete="CASCADE"))
    run_id: Mapped[str | None] = mapped_column(Text, ForeignKey("runs.id", ondelete="SET NULL"), nullable=True)
    base_revision: Mapped[int] = mapped_column(Integer)
    changes_json: Mapped[str] = mapped_column(Text)
    reason: Mapped[str] = mapped_column(Text)
    evidence: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, default="pending")
    applied_revision: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[str] = mapped_column(Text)
    updated_at: Mapped[str] = mapped_column(Text)
