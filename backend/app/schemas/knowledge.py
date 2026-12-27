from typing import Literal

from pydantic import BaseModel, Field, FiniteFloat

from backend.app.services.semantic_retrieval import Category


KnowledgeCategory = Literal["all", Category]
KnowledgeMode = Literal["literal", "hybrid", "semantic"]
KnowledgeType = Literal["entity", "research", "decision", "chapter", "plot_node", "plot_line"]
KnowledgeSource = Literal["all", KnowledgeType]
EXCERPT_LENGTH = 180
SEMANTIC_LIMIT = 100


class KnowledgeItem(BaseModel):
    id: str
    type: KnowledgeType
    title: str
    category: Category
    status: str
    excerpt: str = Field(max_length=EXCERPT_LENGTH)
    revision: int = Field(ge=1, le=2**53 - 1)
    score: FiniteFloat | None


class KnowledgePage(BaseModel):
    novel_id: str
    query: str
    mode: KnowledgeMode
    semantic_available: bool
    engine: str
    total: int = Field(ge=0)
    items: list[KnowledgeItem]
