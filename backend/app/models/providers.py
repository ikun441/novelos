"""Named OpenAI-compatible model provider configurations."""
from sqlalchemy import CheckConstraint, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.models import Base


class AgentProvider(Base):
    __tablename__ = "agent_providers"
    __table_args__ = (
        CheckConstraint("length(name) BETWEEN 1 AND 120 AND length(trim(name)) >= 1", name="ck_agent_providers_name"),
        CheckConstraint("length(base_url) BETWEEN 1 AND 2048", name="ck_agent_providers_base_url"),
        CheckConstraint("length(model) BETWEEN 1 AND 120 AND length(trim(model)) >= 1", name="ck_agent_providers_model"),
        CheckConstraint("api_format IN ('responses', 'chat_completions')", name="ck_agent_providers_api_format"),
        CheckConstraint("streaming IN (0, 1)", name="ck_agent_providers_streaming"),
        CheckConstraint("typeof(revision) = 'integer' AND revision >= 1", name="ck_agent_providers_revision"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    base_url: Mapped[str] = mapped_column(Text, nullable=False)
    model: Mapped[str] = mapped_column(Text, nullable=False)
    api_format: Mapped[str] = mapped_column(Text, nullable=False, default="responses", server_default="responses")
    streaming: Mapped[bool] = mapped_column(nullable=False, default=True, server_default="1")
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)
