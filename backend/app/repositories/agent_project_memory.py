"""Pin authorized notes by identity and revision, without copying their text into runs."""
import json

from sqlalchemy import select

from backend.app.models import AgentProfile, AgentProjectMemory
from backend.app.services.agent_capabilities import profile_capabilities
from backend.app.services.agent_configuration import configuration_digest


def _binding(memory: AgentProjectMemory) -> str:
    return configuration_digest([memory.novel_id, memory.profile_id, memory.revision, memory.content])


def freeze_project_memory(session, novel_id, snapshots, sources, mode, restricted):
    recipients = {snapshot["id"] for snapshot in snapshots if "read_project" in profile_capabilities(snapshot)}
    if (not recipients or mode != "model" or restricted
            or not any(item["type"] == "project" and item["id"] == novel_id for item in sources)):
        return {}
    memories = session.scalars(select(AgentProjectMemory).where(
        AgentProjectMemory.novel_id == novel_id, AgentProjectMemory.profile_id.in_(recipients),
        AgentProjectMemory.enabled.is_(True),
    ))
    by_profile = {memory.profile_id: memory for memory in memories}
    for snapshot in snapshots:
        if snapshot["id"] in by_profile:
            snapshot["project_memory_revision"] = by_profile[snapshot["id"]].revision
    return {profile_id: _binding(memory) for profile_id, memory in by_profile.items()}


def check_project_memory(session, run):
    grants = run.get("_project_memory_grants", {})
    profiles = [task.get("_agent_profile_config") or {} for task in run["tasks"]]
    recipients = {profile["id"] for profile in profiles if "project_memory_revision" in profile}
    if not isinstance(grants, dict) or recipients != grants.keys():
        raise ValueError("作品记忆授权快照不一致。")
    if not grants:
        return
    novel_id = run["novel_id"]
    if (run["mode"] != "model" or run["is_proposal_review"] or run.get("character_id")
            or not any(item["type"] == "project" and item["id"] == novel_id for item in run["_context_payload"])):
        raise ValueError("当前任务不能使用作品记忆。")
    rows = session.execute(select(AgentProjectMemory, AgentProfile).join(
        AgentProfile, AgentProfile.id == AgentProjectMemory.profile_id,
    ).where(
        AgentProjectMemory.novel_id == novel_id, AgentProjectMemory.profile_id.in_(recipients),
        AgentProjectMemory.enabled.is_(True), AgentProfile.enabled.is_(True),
    )).all()
    if len(rows) != len(grants):
        raise ValueError("作品记忆已停用或删除。")
    revisions = {}
    for memory, profile in rows:
        if (profile.novel_id not in (None, novel_id)
                or "read_project" not in profile_capabilities({"capabilities": json.loads(profile.capabilities_json)})
                or grants[profile.id] != _binding(memory)):
            raise ValueError("作品记忆或授权已变化。")
        revisions[profile.id] = memory.revision
    for snapshot in profiles:
        if snapshot.get("id") in recipients and (
            "read_project" not in profile_capabilities(snapshot)
            or type(snapshot.get("project_memory_revision")) is not int
            or snapshot["project_memory_revision"] != revisions[snapshot["id"]]
        ):
            raise ValueError("任务的作品记忆版本不一致。")
