"""Persisted Agent configuration profiles."""
from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Index, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.models import Base


class AgentProfile(Base):
    __tablename__ = "agent_profiles"
    __table_args__ = (
        CheckConstraint("length(name) BETWEEN 1 AND 120 AND length(trim(name)) >= 1", name="ck_agent_profiles_name"),
        CheckConstraint("length(role) BETWEEN 1 AND 80 AND length(trim(role)) >= 1", name="ck_agent_profiles_role"),
        CheckConstraint("length(description) <= 1000", name="ck_agent_profiles_description"),
        CheckConstraint("length(system_prompt) BETWEEN 1 AND 20000 AND length(trim(system_prompt)) >= 1", name="ck_agent_profiles_prompt"),
        CheckConstraint("length(work_goal) <= 2000", name="ck_agent_profiles_work_goal"),
        CheckConstraint("length(behavior_constraints) <= 4000", name="ck_agent_profiles_behavior_constraints"),
        CheckConstraint("length(output_format) <= 2000", name="ck_agent_profiles_output_format"),
        CheckConstraint("avatar_url IS NULL OR (length(avatar_url) <= 500000 AND substr(avatar_url, 1, 23) = 'data:image/webp;base64,')", name="ck_agent_profiles_avatar"),
        CheckConstraint("model IS NULL OR (length(model) BETWEEN 1 AND 120 AND length(trim(model)) >= 1)", name="ck_agent_profiles_model"),
        CheckConstraint("json_valid(model_params_json) AND json_type(model_params_json) = 'object'", name="ck_agent_profiles_model_params"),
        CheckConstraint("failure_policy IN ('stop', 'continue', 'retry')", name="ck_agent_profiles_failure_policy"),
        CheckConstraint("enabled IN (0, 1)", name="ck_agent_profiles_enabled"),
        CheckConstraint("session_memory_enabled IN (0, 1)", name="ck_agent_profiles_session_memory"),
        CheckConstraint("typeof(revision) = 'integer' AND revision >= 1", name="ck_agent_profiles_revision"),
        Index("ix_agent_profiles_enabled_role", "enabled", "role", "name", "id"),
        Index("ix_agent_profiles_novel_enabled_role", "novel_id", "enabled", "role", "name", "id"),
        Index("ix_agent_profiles_provider_id", "provider_id"),
        Index("ux_agent_profiles_id_novel", "id", "novel_id", unique=True),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    novel_id: Mapped[str | None] = mapped_column(
        Text, ForeignKey(
            "novels.id", ondelete="CASCADE", name="fk_agent_profiles_novel_id_novels",
        ),
    )
    provider_id: Mapped[str | None] = mapped_column(
        Text, ForeignKey(
            "agent_providers.id", ondelete="RESTRICT", name="fk_agent_profiles_provider_id_agent_providers",
        ),
    )
    name: Mapped[str] = mapped_column(Text, nullable=False)
    role: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    system_prompt: Mapped[str] = mapped_column(Text, nullable=False)
    work_goal: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    behavior_constraints: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    output_format: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    session_memory_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="1")
    avatar_url: Mapped[str | None] = mapped_column(Text)
    model: Mapped[str | None] = mapped_column(Text)
    model_params_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}", server_default="{}")
    capabilities_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]", server_default="[]")
    failure_policy: Mapped[str] = mapped_column(Text, nullable=False, default="stop", server_default="stop")
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="1")
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)


class AgentLongTermMemory(Base):
    __tablename__ = "agent_long_term_memories"
    __table_args__ = (
        CheckConstraint("typeof(content) = 'text' AND length(content) <= 2000 AND instr(content, char(0)) = 0",
                        name="ck_long_term_content"),
        CheckConstraint("typeof(revision) = 'integer' AND revision >= 1", name="ck_long_term_revision"),
    )

    profile_id: Mapped[str] = mapped_column(Text, ForeignKey("agent_profiles.id", ondelete="CASCADE"), primary_key=True)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)


class AgentProjectMemory(Base):
    __tablename__ = "agent_project_memories"
    __table_args__ = (
        CheckConstraint("typeof(content) = 'text' AND length(content) <= 4000 AND instr(content, char(0)) = 0", name="ck_agent_memory_content"),
        CheckConstraint("enabled IN (0, 1) AND (enabled = 0 OR length(trim(content)) > 0)", name="ck_agent_memory_enabled"),
        CheckConstraint("typeof(revision) = 'integer' AND revision >= 1", name="ck_agent_memory_revision"),
        CheckConstraint(
            "(enabled = 0 AND recipient_digest IS NULL) OR (enabled = 1 AND typeof(recipient_digest) = 'text' "
            "AND length(recipient_digest) = 64 AND recipient_digest NOT GLOB '*[^0-9a-f]*' "
            "AND instr(recipient_digest, char(0)) = 0)", name="ck_agent_memory_recipient",
        ),
        Index("ix_agent_memory_profile", "profile_id"),
    )

    novel_id: Mapped[str] = mapped_column(Text, ForeignKey("novels.id", ondelete="CASCADE"), primary_key=True)
    profile_id: Mapped[str] = mapped_column(Text, ForeignKey("agent_profiles.id", ondelete="CASCADE"), primary_key=True)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")
    recipient_digest: Mapped[str | None] = mapped_column(Text)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)
