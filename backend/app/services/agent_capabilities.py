"""Agent capabilities for context filtering and explicitly registered tools."""

AGENT_CAPABILITY_CODES = (
    "read_project",
    "read_chapters",
    "read_versions",
    "read_knowledge",
    "read_characters",
    "read_character_psychology",
    "read_relationships",
    "read_world",
    "read_world_map",
    "read_plotlines",
    "read_story_graph",
    "read_timeline",
    "read_foreshadowing",
    "read_branches",
    "read_decisions",
    "read_research_documents",
    "read_images",
    "create_proposal",
    "create_character_proposal",
    "create_world_proposal",
)
AGENT_CAPABILITY_DEPENDENCIES = {
    "read_character_psychology": "read_characters",
    "create_proposal": "read_chapters",
    "create_character_proposal": "read_character_psychology",
    "create_world_proposal": "read_world",
}
_CAPABILITY_SET = frozenset(AGENT_CAPABILITY_CODES)
STORY_SOURCE_CAPABILITIES = {
    "plot_line": "read_plotlines", "plot_node": "read_story_graph",
    "plot_edge": "read_story_graph", "story_event": "read_timeline",
}
STORY_CONTEXT_TYPES = tuple(STORY_SOURCE_CAPABILITIES)
_CHARACTER_PRIVATE_FIELDS = (
    "content", "notes", "character_profile", "jung", "bazi", "ocean", "previous_suggestion",
)
_FORESHADOW_CHAPTER_FIELDS = (
    "setup_chapter_id", "setup_chapter", "setup_paragraph", "planned_resolution_chapter_id",
    "planned_resolution_chapter", "actual_resolution_chapter_id", "actual_resolution_chapter",
    "latest_completed_chapter_id", "latest_completed_position", "is_overdue",
)


def story_capabilities(capabilities: set[str]) -> set[str]:
    if "read_story_graph" in capabilities:
        return set(STORY_SOURCE_CAPABILITIES.values())
    return capabilities.intersection(STORY_SOURCE_CAPABILITIES.values())


def validate_capability_values(values: list[str]) -> list[str]:
    if len(values) != len(set(values)):
        raise ValueError("Agent 权限不能重复。")
    if any(value not in _CAPABILITY_SET for value in values):
        raise ValueError("Agent 权限包含尚未支持的 capability。")
    for capability, dependency in AGENT_CAPABILITY_DEPENDENCIES.items():
        if capability in values and dependency not in values:
            raise ValueError(f"{capability} 需要同时授予 {dependency}。")
    return sorted(values)


def profile_capabilities(profile: dict) -> set[str]:
    values = profile.get("capabilities", []) if isinstance(profile, dict) else []
    if not isinstance(values, list):
        return set()
    return {value for value in values if isinstance(value, str) and value in _CAPABILITY_SET}


def filter_agent_context(sources: list[dict], capabilities: set[str], *, include_story: bool = True) -> list[dict]:
    filtered = []
    story = story_capabilities(capabilities) if include_story else set()
    for source in sources if isinstance(sources, list) else []:
        if not isinstance(source, dict) or not isinstance(source.get("content"), dict):
            continue
        source_type = source.get("type")
        content = source["content"]
        if source_type == "project":
            permitted = "read_project" in capabilities
            filtered_content = content
        elif source_type == "chapter":
            permitted = "read_chapters" in capabilities
            filtered_content = content
        elif source_type == "decision":
            permitted = "read_decisions" in capabilities
            filtered_content = content
        elif source_type == "research_document":
            permitted = "read_research_documents" in capabilities
            filtered_content = content
        elif source_type == "chapter_version":
            permitted = "read_versions" in capabilities
            filtered_content = {key: content[key] for key in ("title", "revision", "content") if key in content}
            source = {"type": source_type}
        elif source_type == "world_map":
            permitted = "read_world_map" in capabilities
            filtered_content = content
            source = {"type": source_type}
        elif source_type == "foreshadowing":
            permitted = "read_foreshadowing" in capabilities
            filtered_content = dict(content)
            if "read_chapters" not in capabilities:
                for field in _FORESHADOW_CHAPTER_FIELDS:
                    filtered_content.pop(field, None)
                if "chapter_evidence_authorized" in filtered_content:
                    filtered_content["chapter_evidence_authorized"] = False
            if "read_story_graph" not in capabilities:
                filtered_content.pop("plot_node_ids", None)
                filtered_content.pop("plot_line_ids", None)
        elif source_type in STORY_CONTEXT_TYPES:
            permitted = STORY_SOURCE_CAPABILITIES[source_type] in story
            filtered_content = content
        elif source_type == "entity":
            if content.get("kind") == "角色":
                permitted = "read_characters" in capabilities
                filtered_content = dict(content)
                if "read_character_psychology" not in capabilities:
                    for field in _CHARACTER_PRIVATE_FIELDS:
                        filtered_content.pop(field, None)
                if "read_relationships" not in capabilities:
                    filtered_content.pop("relationships", None)
            else:
                permitted = "read_world" in capabilities
                filtered_content = dict(content)
                if "read_relationships" not in capabilities:
                    filtered_content.pop("relationships", None)
        elif source_type == "character_domain":
            filtered_content = {}
            if "read_characters" in capabilities and "knowledge_boundary" in content:
                filtered_content["knowledge_boundary"] = content["knowledge_boundary"]
            if "read_character_psychology" in capabilities:
                for field in ("current_state", "recent_state_changes"):
                    if field in content:
                        filtered_content[field] = content[field]
            if "read_relationships" in capabilities and "relationships" in content:
                filtered_content["relationships"] = content["relationships"]
            if "read_story_graph" in capabilities and "appearances_and_story_nodes" in content:
                filtered_content["appearances_and_story_nodes"] = content["appearances_and_story_nodes"]
            permitted = bool(filtered_content)
        else:
            continue
        if permitted:
            filtered.append(source | {"content": filtered_content})
    return filtered


def capabilities_for_context(sources: list[dict]) -> set[str]:
    capabilities = set()
    for source in sources if isinstance(sources, list) else []:
        if not isinstance(source, dict) or not isinstance(source.get("content"), dict):
            continue
        source_type = source.get("type")
        content = source["content"]
        if source_type == "project":
            capabilities.add("read_project")
        elif source_type == "chapter":
            capabilities.add("read_chapters")
        elif source_type == "decision":
            capabilities.add("read_decisions")
        elif source_type == "research_document":
            capabilities.add("read_research_documents")
        elif source_type == "world_map":
            capabilities.add("read_world_map")
        elif source_type == "chapter_version":
            capabilities.add("read_versions")
        elif source_type == "foreshadowing":
            capabilities.add("read_foreshadowing")
            if any(field in content for field in _FORESHADOW_CHAPTER_FIELDS) or content.get("chapter_evidence_authorized"):
                capabilities.add("read_chapters")
            if "plot_node_ids" in content or "plot_line_ids" in content:
                capabilities.add("read_story_graph")
        elif source_type in STORY_CONTEXT_TYPES:
            capabilities.add(STORY_SOURCE_CAPABILITIES[source_type])
        elif source_type == "entity":
            if content.get("kind") == "角色":
                capabilities.add("read_characters")
                if any(field in content for field in _CHARACTER_PRIVATE_FIELDS):
                    capabilities.add("read_character_psychology")
            else:
                capabilities.add("read_world")
            if "relationships" in content:
                capabilities.add("read_relationships")
        elif source_type == "character_domain":
            if "knowledge_boundary" in content:
                capabilities.add("read_characters")
            if any(field in content for field in ("current_state", "recent_state_changes")):
                capabilities.add("read_characters")
                capabilities.add("read_character_psychology")
            if "relationships" in content:
                capabilities.add("read_relationships")
            if "appearances_and_story_nodes" in content:
                capabilities.add("read_story_graph")
    return capabilities
