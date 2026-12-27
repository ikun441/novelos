from base64 import b64decode
from binascii import Error as Base64Error
from typing import Literal

from fastapi import APIRouter, HTTPException, Query

from backend.app.schemas.research import CitationCreate, ResearchCreate, ResearchExtract, ResearchUpdate
from backend.app.services.research_extract import MAX_FILE_BYTES, extract_research


def research_router(work_factory):
    router = APIRouter(prefix="/api/novels/{novel_id}/research", tags=["Research library"])

    @router.get("")
    def list_documents(
        novel_id: str, q: str = Query("", max_length=120), category: str = Query("", max_length=60),
        tag: str = Query("", max_length=40), status: Literal["", "external", "pending"] = "",
        limit: int = Query(30, ge=1, le=100), offset: int = Query(0, ge=0, le=2**53 - 1),
    ):
        if any("\x00" in field for field in (q, category, tag)):
            raise HTTPException(422, "搜索条件不能包含空字符。")
        with work_factory() as work:
            work.session.connection().exec_driver_sql("BEGIN")
            work.novels.get(novel_id)
            return work.research.list(novel_id, q.strip(), category.strip(), tag.strip(), status, limit, offset)

    @router.post("", status_code=201)
    def create(novel_id: str, payload: ResearchCreate):
        with work_factory() as work:
            work.novels.get(novel_id)
            return work.research.create(novel_id, payload)

    @router.post("/extract")
    def extract(novel_id: str, payload: ResearchExtract):
        with work_factory() as work:
            work.novels.get(novel_id)
        if len(payload.data_base64) > ((MAX_FILE_BYTES + 2) // 3) * 4:
            raise HTTPException(413, "研究文件不能超过 2 MiB。")
        try:
            data = b64decode(payload.data_base64, validate=True)
        except (Base64Error, ValueError):
            raise HTTPException(422, "文件传输不完整，请重新导入。") from None
        file_format, content = extract_research(payload.filename, data)
        return {"format": file_format, "content": content}

    @router.get("/targets")
    def targets(novel_id: str):
        with work_factory() as work:
            work.session.connection().exec_driver_sql("BEGIN")
            work.novels.get(novel_id)
            return {"items": work.research.targets(novel_id)}

    @router.get("/{document_id}")
    def details(novel_id: str, document_id: str):
        with work_factory() as work:
            work.session.connection().exec_driver_sql("BEGIN")
            return work.research.view(work.research.get(novel_id, document_id))

    @router.put("/{document_id}")
    def edit(novel_id: str, document_id: str, payload: ResearchUpdate):
        with work_factory() as work:
            document = work.research.get(novel_id, document_id, payload.revision)
            return work.research.edit(document, payload)

    @router.delete("/{document_id}")
    def delete(novel_id: str, document_id: str, revision: int = Query(ge=1, le=2**53 - 1)):
        with work_factory() as work:
            document = work.research.get(novel_id, document_id, revision)
            return work.research.delete(document)

    @router.post("/{document_id}/citations", status_code=201)
    def add_citation(novel_id: str, document_id: str, payload: CitationCreate):
        with work_factory() as work:
            document = work.research.get(novel_id, document_id, payload.revision)
            return work.research.cite(document, payload)

    @router.delete("/{document_id}/citations/{citation_id}")
    def remove_citation(novel_id: str, document_id: str, citation_id: str, revision: int = Query(ge=1, le=2**53 - 1)):
        with work_factory() as work:
            document = work.research.get(novel_id, document_id, revision)
            return work.research.remove_citation(document, citation_id)

    return router
