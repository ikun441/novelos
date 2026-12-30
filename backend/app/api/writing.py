"""Writing workspace routes backed by transactional repositories."""
from urllib.parse import quote

import httpx
from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response

from backend.app.repositories.writing import record_values
from backend.app.schemas.writing import (
    ChapterCreate,
    ChapterAssistRequest,
    ChapterOrderPatch,
    ChapterPatch,
    ChapterRestoreRequest,
    ChapterVersionMark,
    EntityCreate,
    EntityRestoreRequest,
    EntityUpdate,
    NoteCreate,
    NovelCreate,
    NovelPatch,
    WorldRuleEvidenceCreate,
)
from backend.app.services.editor_assist import ACTION_LABELS, build_assist_prompts, find_selection_offset, parse_assist_response
from backend.app.services.version_context import version_options


def writing_router(unit_of_work_factory, settings_provider=None, text_generator=None):
    router = APIRouter(tags=["Writing workspace"])

    @router.post("/api/novels", status_code=201)
    def create_novel(payload: NovelCreate):
        title = payload.title.strip()
        if not title:
            raise HTTPException(422, "请为作品起一个名字。")
        with unit_of_work_factory() as unit_of_work:
            novel = unit_of_work.novels.create(payload, title)
            return unit_of_work.novels.view(novel)

    @router.patch("/api/novels/{novel_id}")
    def update_novel(novel_id: str, payload: NovelPatch):
        with unit_of_work_factory() as unit_of_work:
            novel = unit_of_work.novels.update(
                novel_id, payload.model_dump(exclude_none=True)
            )
            return unit_of_work.novels.view(novel)

    @router.delete("/api/novels/{novel_id}", status_code=204)
    def delete_novel(novel_id: str):
        with unit_of_work_factory() as unit_of_work:
            unit_of_work.novels.delete(novel_id)

    @router.get("/api/novels/{novel_id}")
    def get_novel(novel_id: str):
        with unit_of_work_factory() as unit_of_work:
            unit_of_work.session.connection().exec_driver_sql("BEGIN")
            novel = unit_of_work.novels.get(novel_id)
            result = unit_of_work.novels.view(novel)
            result["chapter_volumes"] = unit_of_work.volumes.directory(novel_id)
            result["chapters"] = [
                record_values(chapter)
                | {"word_count": unit_of_work.novels.words(chapter.content)}
                for chapter in unit_of_work.chapters.list_for_novel(novel_id)
            ]
            result["entities"] = [
                unit_of_work.entities.view(entity)
                for entity in unit_of_work.entities.list_for_novel(novel_id)
            ]
            return result

    @router.post("/api/novels/{novel_id}/chapters", status_code=201)
    def create_chapter(novel_id: str, payload: ChapterCreate):
        with unit_of_work_factory() as unit_of_work:
            return record_values(unit_of_work.chapters.create(novel_id, payload))

    @router.put("/api/novels/{novel_id}/chapters/order")
    def reorder_chapters(novel_id: str, payload: ChapterOrderPatch):
        with unit_of_work_factory() as unit_of_work:
            return {
                "structure_revision": payload.structure_revision + 1,
                "chapters": [
                    record_values(chapter)
                    for chapter in unit_of_work.chapters.reorder(novel_id, payload)
                ],
            }

    @router.get("/api/novels/{novel_id}/search")
    def search_novel(novel_id: str, q: str = Query(min_length=1, max_length=200)):
        with unit_of_work_factory() as unit_of_work:
            return {"query": q, "results": unit_of_work.novels.search(novel_id, q)}

    @router.patch("/api/chapters/{chapter_id}")
    def save_chapter(chapter_id: str, payload: ChapterPatch):
        with unit_of_work_factory() as unit_of_work:
            return record_values(unit_of_work.chapters.update(chapter_id, payload))

    @router.get("/api/chapters/{chapter_id}/deletion-impact")
    def chapter_deletion_impact(chapter_id: str):
        with unit_of_work_factory() as unit_of_work:
            return unit_of_work.chapters.deletion_impact(chapter_id)

    @router.delete("/api/chapters/{chapter_id}", status_code=204)
    def delete_chapter(
        chapter_id: str,
        revision: int = Query(ge=1),
        structure_revision: int = Query(ge=1),
        confirmed: bool = Query(default=False),
        policy: Literal["unlink_archive"] = Query(default="unlink_archive"),
        impact_token: str = Query(min_length=64, max_length=64),
    ):
        with unit_of_work_factory() as unit_of_work:
            unit_of_work.chapters.delete(chapter_id, revision, structure_revision, confirmed, policy, impact_token)
        return Response(status_code=204)

    @router.get("/api/novels/{novel_id}/chapter-archives")
    def list_chapter_archives(novel_id: str):
        with unit_of_work_factory() as unit_of_work:
            return unit_of_work.chapters.list_archives(novel_id)

    @router.get("/api/chapter-archives/{archive_id}")
    def get_chapter_archive(archive_id: str):
        with unit_of_work_factory() as unit_of_work:
            return unit_of_work.chapters.get_archive(archive_id)

    @router.post("/api/chapter-archives/{archive_id}/restore")
    def restore_chapter_archive(
        archive_id: str,
        confirmed: bool = Query(default=False),
        structure_revision: int = Query(ge=1),
    ):
        with unit_of_work_factory() as unit_of_work:
            return unit_of_work.chapters.restore_archive(archive_id, confirmed, structure_revision)

    @router.post("/api/chapters/{chapter_id}/assist")
    async def assist_with_chapter_selection(chapter_id: str, payload: ChapterAssistRequest):
        if settings_provider is None or text_generator is None:
            raise HTTPException(503, "编辑器 AI 服务尚未配置。")
        with unit_of_work_factory() as unit_of_work:
            chapter = unit_of_work.chapters.get(chapter_id)
            if chapter.revision != payload.revision:
                raise HTTPException(409, "章节已发生变化，请刷新选区后重新生成建议。")
            novel = record_values(unit_of_work.novels.get(chapter.novel_id))
            location = find_selection_offset(chapter.content, payload.selected_text)
            if location is None:
                raise HTTPException(409, "所选文字已不在当前章节中，请重新选择后再试。")
            entities = unit_of_work.entities.list_for_novel(chapter.novel_id)
            entities_by_id = {entity.id: entity for entity in entities}
            if any(entity_id not in entities_by_id for entity_id in payload.entity_ids):
                raise HTTPException(422, "所选人物或设定不属于当前作品。")
            selected_world_rules = [
                entities_by_id[entity_id]
                for entity_id in payload.entity_ids
                if entities_by_id[entity_id].kind == "世界规则"
            ]
            if payload.action == "world" and not selected_world_rules:
                raise HTTPException(422, "世界观冲突检查至少需要选择一条世界规则。")
            references = []
            for entity_id in payload.entity_ids:
                item = unit_of_work.entities.view(entities_by_id[entity_id])
                reference = {
                    "name": item["name"], "kind": item["kind"],
                    "content": item["content"][:2500], "scope": item["scope"][:400],
                    "notes": item["notes"][:400],
                    "character_profile": item["character_profile"],
                    "world_rule": item["rule"],
                }
                if payload.action == "world" and entities_by_id[entity_id].kind == "世界规则":
                    evidence_rows = unit_of_work.rule_evidence.list_for_entity(entity_id)
                    current_evidence = [row for row in evidence_rows if not row["is_stale"]]
                    reference["current_world_rule_evidence"] = [
                        {
                            "chapter": row["chapter_title"],
                            "type": row["evidence_type"],
                            "excerpt": row["excerpt"][:800],
                            "note": row["note"][:200],
                            "rule_revision": row["rule_revision"],
                            "chapter_revision": row["chapter_revision"],
                        }
                        for row in current_evidence[:4]
                    ]
                    reference["stale_world_rule_evidence_count"] = len(evidence_rows) - len(current_evidence)
                references.append(reference)
            context_start = max(0, location - 1500)
            context_end = min(len(chapter.content), location + len(payload.selected_text) + 1500)
            excerpt = chapter.content[context_start:context_end]
            settings = settings_provider(unit_of_work.settings.values())
            title = chapter.title
        if not settings.get("api_key"):
            raise HTTPException(409, "请先在设置中配置模型服务，再使用选区 AI 辅助。")
        system_prompt, user_prompt = build_assist_prompts(
            payload.action, novel["title"], title, payload.selected_text, excerpt,
            references, payload.instruction,
        )
        try:
            async with httpx.AsyncClient(timeout=120) as client:
                generated = await text_generator(
                    client, settings, system_prompt, user_prompt, 3000,
                    images=[image.data_url for image in payload.images] or None,
                )
        except httpx.HTTPStatusError as error:
            if payload.images and error.response.status_code in (400, 415, 422):
                raise HTTPException(
                    502, "当前模型或 API 格式不支持图片输入，请确认模型支持视觉输入并检查请求格式。"
                ) from error
            raise HTTPException(502, f"模型服务返回 HTTP {error.response.status_code}，请检查模型设置。") from error
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as error:
            raise HTTPException(502, "模型未能生成建议，请检查连接后重试。") from error
        parsed = parse_assist_response(generated)
        return {
            "action": payload.action, "action_label": ACTION_LABELS[payload.action],
            "original": payload.selected_text, "analysis": parsed["analysis"],
            "suggestion": parsed["suggestion"],
            "context_sources": [item["name"] for item in references],
        }

    @router.get("/api/novels/{novel_id}/chapters/{chapter_id}/version-options")
    def chapter_version_options(novel_id: str, chapter_id: str, offset: int = Query(0, ge=0, le=100000), limit: int = Query(20, ge=1, le=50)):
        with unit_of_work_factory() as unit_of_work:
            return version_options(unit_of_work.session, novel_id, chapter_id, offset, limit)

    @router.get("/api/chapters/{chapter_id}/history")
    def chapter_history(chapter_id: str):
        with unit_of_work_factory() as unit_of_work:
            return [
                record_values(snapshot)
                for snapshot in unit_of_work.chapters.history(chapter_id)
            ]

    @router.put("/api/chapters/{chapter_id}/versions/{version_id}/mark")
    def mark_chapter_version(chapter_id: str, version_id: str, payload: ChapterVersionMark):
        with unit_of_work_factory() as unit_of_work:
            return record_values(unit_of_work.chapters.mark_version(chapter_id, version_id, payload))

    @router.post("/api/chapters/{chapter_id}/versions/{version_id}/restore")
    def restore_chapter_version(
        chapter_id: str, version_id: str, payload: ChapterRestoreRequest
    ):
        with unit_of_work_factory() as unit_of_work:
            return record_values(
                unit_of_work.chapters.restore_version(chapter_id, version_id, payload.revision)
            )

    @router.post("/api/notes", status_code=201)
    def create_note(payload: NoteCreate):
        with unit_of_work_factory() as unit_of_work:
            return record_values(unit_of_work.notes.create(payload))

    @router.delete("/api/notes/{note_id}", status_code=204)
    def delete_note(note_id: str):
        with unit_of_work_factory() as unit_of_work:
            unit_of_work.notes.delete(note_id)

    @router.put("/api/notes/{note_id}")
    def update_note(note_id: str, payload: NoteCreate):
        with unit_of_work_factory() as unit_of_work:
            return record_values(unit_of_work.notes.update(note_id, payload))

    @router.post("/api/novels/{novel_id}/entities", status_code=201)
    def create_entity(novel_id: str, payload: EntityCreate):
        with unit_of_work_factory() as unit_of_work:
            entity = unit_of_work.entities.create(novel_id, payload)
            return unit_of_work.entities.view(entity)

    @router.get("/api/entities/{entity_id}/versions")
    def entity_versions(entity_id: str):
        with unit_of_work_factory() as unit_of_work:
            return unit_of_work.entities.versions(entity_id)

    @router.post("/api/entities/{entity_id}/versions/{version_id}/restore")
    def restore_entity_version(entity_id: str, version_id: str, payload: EntityRestoreRequest):
        with unit_of_work_factory() as unit_of_work:
            entity = unit_of_work.entities.restore(entity_id, version_id, payload.revision)
            return unit_of_work.entities.view(entity)

    @router.get("/api/entities/{entity_id}/impact")
    def entity_impact(entity_id: str):
        with unit_of_work_factory() as unit_of_work:
            return unit_of_work.entities.impact(entity_id)

    @router.get("/api/entities/{entity_id}/rule-evidence")
    def list_world_rule_evidence(entity_id: str):
        with unit_of_work_factory() as unit_of_work:
            return unit_of_work.rule_evidence.list_for_entity(entity_id)

    @router.post("/api/entities/{entity_id}/rule-evidence", status_code=201)
    def create_world_rule_evidence(entity_id: str, payload: WorldRuleEvidenceCreate):
        with unit_of_work_factory() as unit_of_work:
            return unit_of_work.rule_evidence.create(entity_id, payload)

    @router.delete("/api/entities/{entity_id}/rule-evidence/{evidence_id}", status_code=204)
    def delete_world_rule_evidence(entity_id: str, evidence_id: str):
        with unit_of_work_factory() as unit_of_work:
            unit_of_work.rule_evidence.delete(entity_id, evidence_id)

    @router.delete("/api/entities/{entity_id}", status_code=204)
    def delete_entity(entity_id: str):
        with unit_of_work_factory() as unit_of_work:
            unit_of_work.entities.delete(entity_id)

    @router.put("/api/entities/{entity_id}")
    def update_entity(entity_id: str, payload: EntityUpdate):
        with unit_of_work_factory() as unit_of_work:
            entity = unit_of_work.entities.update(entity_id, payload)
            return unit_of_work.entities.view(entity)

    @router.get("/api/novels/{novel_id}/export")
    def export_novel(novel_id: str, format: Literal["markdown", "txt"] = Query(default="markdown")):
        with unit_of_work_factory() as unit_of_work:
            novel = unit_of_work.novels.get(novel_id)
            chapters = unit_of_work.chapters.list_for_novel(novel_id)
            if format == "txt":
                sections = [f"《{novel.title}》", novel.description]
                for index, chapter in enumerate(chapters, start=1):
                    sections.extend((f"【第{index}章：{chapter.title}】", chapter.content))
                content = "\n\n".join(sections)
                extension = "txt"
                media_type = "text/plain; charset=utf-8"
            else:
                content = f"# {novel.title}\n\n{novel.description}\n\n" + "\n\n---\n\n".join(
                    f"## {chapter.title}\n\n{chapter.content}" for chapter in chapters
                )
                extension = "md"
                media_type = "text/markdown; charset=utf-8"
            return Response(
                content,
                media_type=media_type,
                headers={
                    "Content-Disposition": f"attachment; filename*=UTF-8''{quote(novel.title)}.{extension}"
                },
            )

    return router
