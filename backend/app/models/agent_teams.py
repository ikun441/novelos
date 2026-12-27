"""Novel-scoped Agent teams and their authored task dependencies."""
from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, ForeignKey, ForeignKeyConstraint, Index, Integer, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.app.models import Base

if TYPE_CHECKING:
    from backend.app.models.agents import AgentProfile


class AgentTeam(Base):
    __tablename__ = "agent_teams"
    __table_args__ = (
        CheckConstraint("length(name) BETWEEN 1 AND 120 AND length(trim(name)) >= 1", name="ck_agent_teams_name"),
        CheckConstraint("length(description) <= 2000", name="ck_agent_teams_description"),
        CheckConstraint("typeof(revision) = 'integer' AND revision >= 1", name="ck_agent_teams_revision"),
        UniqueConstraint("id", "novel_id", name="ux_agent_teams_id_novel"),
        Index("ix_agent_teams_novel_updated", "novel_id", "updated_at"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    novel_id: Mapped[str] = mapped_column(
        Text, ForeignKey("novels.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    leader_profile_id: Mapped[str | None] = mapped_column(
        Text, ForeignKey("agent_profiles.id", ondelete="RESTRICT"), nullable=True
    )
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)

    members: Mapped[list["AgentTeamMember"]] = relationship(
        back_populates="team", cascade="all, delete-orphan", passive_deletes=True,
        order_by="AgentTeamMember.position",
    )
    leader: Mapped["AgentProfile | None"] = relationship(
        foreign_keys=[leader_profile_id],
    )


class AgentTeamMember(Base):
    __tablename__ = "agent_team_members"
    __table_args__ = (
        ForeignKeyConstraint(
            ["team_id", "novel_id"], ["agent_teams.id", "agent_teams.novel_id"],
            ondelete="CASCADE", name="fk_agent_team_members_team_novel",
        ),
        ForeignKeyConstraint(
            ["profile_id", "profile_novel_id"],
            ["agent_profiles.id", "agent_profiles.novel_id"],
            ondelete="RESTRICT", name="fk_agent_team_members_profile_novel",
        ),
        ForeignKeyConstraint(
            ["profile_id"], ["agent_profiles.id"],
            ondelete="RESTRICT", name="fk_agent_team_members_profile",
        ),
        CheckConstraint("length(responsibility) <= 1000", name="ck_agent_team_members_responsibility"),
        CheckConstraint("typeof(position) = 'integer' AND position >= 0", name="ck_agent_team_members_position"),
        CheckConstraint("profile_novel_id IS NULL OR profile_novel_id = novel_id", name="ck_agent_team_members_profile_scope"),
        CheckConstraint("json_valid(depends_on_json) AND json_type(depends_on_json) = 'array'", name="ck_agent_team_members_dependencies"),
        UniqueConstraint("team_id", "position", name="ux_agent_team_members_position"),
        Index("ix_agent_team_members_profile", "profile_id"),
    )

    team_id: Mapped[str] = mapped_column(Text, primary_key=True)
    profile_id: Mapped[str] = mapped_column(Text, primary_key=True)
    novel_id: Mapped[str] = mapped_column(Text, nullable=False)
    profile_novel_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    responsibility: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    depends_on_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]", server_default="[]")

    team: Mapped[AgentTeam] = relationship(back_populates="members")
    profile: Mapped["AgentProfile"] = relationship(foreign_keys=[profile_id])
