"""Character state, knowledge, appearances, relationships, and history APIs."""
from typing import Literal

from fastapi import APIRouter, HTTPException, Query

from backend.app.repositories.characters import REFERENCE_KINDS
from backend.app.schemas.timelines import StoryEventUpdate

from backend.app.schemas.writing import (
    CharacterAppearanceCreate,
    CharacterAppearanceUpdate,
    CharacterDomainRestoreRequest,
    CharacterEventAnchor,
    CharacterKnowledgeCreate,
    CharacterKnowledgeUpdate,
    CharacterRelationshipCreate,
    CharacterRelationshipUpdate,
    CharacterStateUpdate,
    EntityCreate,
)


def characters_router(unit_of_work_factory):
    router = APIRouter(tags=["Characters"])

    @router.get("/api/characters/{character_id}/workspace")
    def character_workspace(character_id: str):
        with unit_of_work_factory() as unit_of_work:
            character = unit_of_work.characters.get_character(character_id)
            relationships = unit_of_work.characters.list_relationships(character.novel_id, character_id)
            return {
                "character": unit_of_work.entities.view(character),
                "state": unit_of_work.characters.state(character_id),
                "state_suggestions": unit_of_work.characters.state_suggestions(character_id),
                "knowledge": unit_of_work.characters.list_knowledge(character_id),
                "appearances": unit_of_work.characters.list_appearances(character_id),
                "relationships": relationships,
                "history": unit_of_work.characters.history(character_id, None),
                "reports": unit_of_work.runs.for_character(character_id),
            }

    @router.post("/api/characters/{character_id}/story-events/{event_id}/anchor")
    def link_event_setting(character_id: str, event_id: str, payload: CharacterEventAnchor):
        with unit_of_work_factory() as work:
            character = work.characters.get_character(character_id)
            event = work.timelines.get_event(event_id)
            if event.novel_id != character.novel_id:
                raise HTTPException(422, "故事事件必须属于当前作品。")
            if payload.revision != event.revision:
                raise HTTPException(409, "故事事件已更新，请刷新人物时间线。")
            refs = work.timelines.event_view(event)["references"]
            participants = {ref["target_id"] for ref in refs if ref["target_type"] == "entity"}
            if character_id not in participants:
                raise HTTPException(422, "请先将人物直接关联到该故事事件。")
            if len(refs) >= 200:
                raise HTTPException(409, "故事事件关联已达上限，请刷新后核对。")
            if payload.entity_id:
                anchor = work.entities.get(payload.entity_id)
                if anchor.novel_id != character.novel_id or anchor.kind not in REFERENCE_KINDS["recent_event_entity_id"]:
                    raise HTTPException(422, "请选择本作品的事件或剧情节点设定。")
                if anchor.id in participants:
                    raise HTTPException(409, "已有该事件设定，请刷新后核对。")
            else:
                name = payload.new_name or ""
                anchor = work.entities.create(event.novel_id, EntityCreate(kind="事件", name=name, content=name))
            references = [
                {key: row[key] for key in ("target_type", "target_id", "relation", "evidence")}
                for row in refs
            ]
            references.append({"target_type": "entity", "target_id": anchor.id, "relation": "事件设定", "evidence": ""})
            work.timelines.update_event(event_id, StoryEventUpdate.model_validate({
                "revision": payload.revision, "title": event.title, "description": event.description,
                "world_time": event.world_time, "narrative_time": event.narrative_time, "references": references,
            }))
            return work.entities.view(anchor)

    @router.get("/api/characters/{character_id}/state")
    def get_character_state(character_id: str):
        with unit_of_work_factory() as unit_of_work:
            return unit_of_work.characters.state(character_id)

    @router.put("/api/characters/{character_id}/state")
    def update_character_state(character_id: str, payload: CharacterStateUpdate):
        with unit_of_work_factory() as unit_of_work:
            return unit_of_work.characters.save_state(character_id, payload.model_dump())

    @router.post("/api/characters/{character_id}/state-suggestions/{suggestion_id}/accept")
    def accept_character_state_suggestion(character_id: str, suggestion_id: str):
        with unit_of_work_factory() as unit_of_work:
            return unit_of_work.characters.accept_state_suggestion(character_id, suggestion_id)

    @router.post("/api/characters/{character_id}/state-suggestions/{suggestion_id}/dismiss")
    def dismiss_character_state_suggestion(character_id: str, suggestion_id: str):
        with unit_of_work_factory() as unit_of_work:
            return unit_of_work.characters.dismiss_state_suggestion(character_id, suggestion_id)

    @router.get("/api/characters/{character_id}/knowledge")
    def list_character_knowledge(character_id: str):
        with unit_of_work_factory() as unit_of_work:
            return unit_of_work.characters.list_knowledge(character_id)

    @router.post("/api/characters/{character_id}/knowledge", status_code=201)
    def create_character_knowledge(character_id: str, payload: CharacterKnowledgeCreate):
        with unit_of_work_factory() as unit_of_work:
            return unit_of_work.characters.create_knowledge(character_id, payload.model_dump())

    @router.put("/api/character-knowledge/{item_id}")
    def update_character_knowledge(item_id: str, payload: CharacterKnowledgeUpdate):
        with unit_of_work_factory() as unit_of_work:
            return unit_of_work.characters.update_knowledge(item_id, payload.model_dump())

    @router.delete("/api/character-knowledge/{item_id}", status_code=204)
    def delete_character_knowledge(item_id: str, revision: int = Query(ge=1)):
        with unit_of_work_factory() as unit_of_work:
            unit_of_work.characters.delete_knowledge(item_id, revision)

    @router.get("/api/characters/{character_id}/appearances")
    def list_character_appearances(character_id: str):
        with unit_of_work_factory() as unit_of_work:
            return unit_of_work.characters.list_appearances(character_id)

    @router.post("/api/characters/{character_id}/appearances", status_code=201)
    def create_character_appearance(character_id: str, payload: CharacterAppearanceCreate):
        with unit_of_work_factory() as unit_of_work:
            return unit_of_work.characters.create_appearance(character_id, payload.model_dump())

    @router.put("/api/character-appearances/{item_id}")
    def update_character_appearance(item_id: str, payload: CharacterAppearanceUpdate):
        with unit_of_work_factory() as unit_of_work:
            return unit_of_work.characters.update_appearance(item_id, payload.model_dump())

    @router.delete("/api/character-appearances/{item_id}", status_code=204)
    def delete_character_appearance(item_id: str, revision: int = Query(ge=1)):
        with unit_of_work_factory() as unit_of_work:
            unit_of_work.characters.delete_appearance(item_id, revision)

    @router.get("/api/characters/{character_id}/history")
    def character_history(
        character_id: str,
        record_type: Literal["state", "knowledge", "appearance", "relationship"] | None = Query(default=None),
        record_id: str | None = Query(default=None),
    ):
        with unit_of_work_factory() as unit_of_work:
            return unit_of_work.characters.history(character_id, record_type, record_id)

    @router.post("/api/characters/{character_id}/history/{version_id}/restore")
    def restore_character_domain_version(character_id: str, version_id: str, payload: CharacterDomainRestoreRequest):
        with unit_of_work_factory() as unit_of_work:
            return unit_of_work.characters.restore_history(character_id, version_id, payload.revision)

    @router.get("/api/novels/{novel_id}/character-relationships")
    def list_character_relationships(novel_id: str, character_id: str | None = Query(default=None)):
        with unit_of_work_factory() as unit_of_work:
            return unit_of_work.characters.list_relationships(novel_id, character_id)

    @router.post("/api/novels/{novel_id}/character-relationships", status_code=201)
    def create_character_relationship(novel_id: str, payload: CharacterRelationshipCreate):
        with unit_of_work_factory() as unit_of_work:
            return unit_of_work.characters.create_relationship(novel_id, payload.model_dump())

    @router.put("/api/character-relationships/{relationship_id}")
    def update_character_relationship(relationship_id: str, payload: CharacterRelationshipUpdate):
        with unit_of_work_factory() as unit_of_work:
            return unit_of_work.characters.update_relationship(relationship_id, payload.model_dump())

    @router.delete("/api/character-relationships/{relationship_id}", status_code=204)
    def delete_character_relationship(relationship_id: str, revision: int = Query(ge=1)):
        with unit_of_work_factory() as unit_of_work:
            unit_of_work.characters.delete_relationship(relationship_id, revision)

    return router
