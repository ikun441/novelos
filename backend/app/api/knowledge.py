from collections.abc import Callable
from contextlib import AbstractContextManager
from typing import Any

from fastapi import APIRouter, HTTPException, Query

from backend.app.schemas.knowledge import (
    SEMANTIC_LIMIT, KnowledgeCategory, KnowledgeMode, KnowledgePage, KnowledgeSource,
)
from backend.app.services.knowledge_search import search_knowledge
from backend.app.services.semantic_retrieval import HybridRetriever


def knowledge_router(work_factory: Callable[[], AbstractContextManager[Any]],
                     retriever: HybridRetriever | None = None) -> APIRouter:
    router = APIRouter(prefix="/api/novels/{novel_id}/knowledge", tags=["Knowledge search"])

    @router.get("/search", response_model=KnowledgePage,
                description=f"字面检索按全部命中分页；混合与语义检索按前 {SEMANTIC_LIMIT} 条分页。")
    def search(
        novel_id: str, q: str = Query("", max_length=120), category: KnowledgeCategory = "all",
        source: KnowledgeSource = "all", mode: KnowledgeMode = "literal", limit: int = Query(20, ge=1, le=100),
        offset: int = Query(0, ge=0, le=2**53 - 1),
    ) -> KnowledgePage:
        if "\x00" in q:
            raise HTTPException(422, "检索词不能包含空字符。")
        with work_factory() as work:
            work.session.connection().exec_driver_sql("BEGIN")
            work.novels.get(novel_id)
            return search_knowledge(work.session, novel_id, q, category=category, source=source, mode=mode,
                                    limit=limit, offset=offset, retriever=retriever)

    return router
