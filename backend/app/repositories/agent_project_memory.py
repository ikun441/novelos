"""Pin authorized notes by identity and revision, without copying their text into runs."""
import json

from fastapi import HTTPException
from sqlalchemy import select

from backend.app.models import AgentProfile, AgentProjectMemory, AgentProvider, Setting
from backend.app.services.agent_capabilities import profile_capabilities
from backend.app.services.agent_configuration import configuration_digest
from backend.app.services.model_destination import memory_recipient, workspace_destination


def current_workspace(session):
    return workspace_destination(dict(session.execute(select(Setting.key, Setting.value).where(
        Setting.key.in_(("base_url", "model", "api_format")),
    )).all()))


def current_recipient(session, novel_id, profile, workspace=None):
    if profile.provider_id is None:
        destination = workspace or current_workspace(session)
    else:
        provider = session.get(AgentProvider, profile.provider_id)
        if provider is None:
            return None
        destination = {"base_url": provider.base_url, "model": provider.model, "api_format": provider.api_format}
    return memory_recipient(novel_id, profile.id, profile.provider_id, profile.model, destination)


def snapshot_recipient(novel_id, snapshot, workspace):
    provider = snapshot.get("provider")
    if provider is not None and not isinstance(provider, dict):
        return None
    return memory_recipient(
        novel_id, snapshot["id"], provider["id"] if provider is not None else None,
        snapshot.get("model"), provider if provider is not None else workspace,
    )


def consent_matches(memory, recipient):
    return bool(memory and memory.enabled and recipient and recipient["digest"] == memory.recipient_digest)


def reconcile_recipients(session, audit, stamp, *criteria):
    rows = session.execute(select(AgentProjectMemory, AgentProfile).join(
        AgentProfile, AgentProfile.id == AgentProjectMemory.profile_id,
    ).where(AgentProjectMemory.enabled.is_(True), *criteria)).all()
    if not rows:
        return
    workspace = current_workspace(session)
    for memory, profile in rows:
        if (profile.enabled and "read_project" in json.loads(profile.capabilities_json)
                and consent_matches(memory, current_recipient(session, memory.novel_id, profile, workspace))):
            continue
        memory.enabled = False
        memory.recipient_digest = None
        memory.revision += 1
        memory.updated_at = stamp
        audit.record("agent_project_memory.revoked", "agent_project_memory", memory.novel_id, {
            "novel_id": memory.novel_id, "profile_id": profile.id, "revision": memory.revision,
        })


def _binding(memory: AgentProjectMemory) -> str:
    return configuration_digest([
        memory.novel_id, memory.profile_id, memory.revision, memory.content, memory.recipient_digest,
    ])


def freeze_project_memory(session, novel_id, snapshots, sources, mode, restricted, workspace):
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
            if not consent_matches(by_profile[snapshot["id"]], snapshot_recipient(novel_id, snapshot, workspace)):
                raise HTTPException(409, "作品记忆的模型接收端已变化，请在团队工作室重新确认或关闭发送。")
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
    workspace = current_workspace(session)
    by_profile = {}
    for memory, profile in rows:
        if (profile.novel_id not in (None, novel_id)
                or "read_project" not in profile_capabilities({"capabilities": json.loads(profile.capabilities_json)})
                or not consent_matches(memory, current_recipient(session, novel_id, profile, workspace))
                or grants[profile.id] != _binding(memory)):
            raise ValueError("作品记忆或授权已变化。")
        by_profile[profile.id] = memory
    for snapshot in profiles:
        if snapshot.get("id") in recipients and (
            "read_project" not in profile_capabilities(snapshot)
            or type(snapshot.get("project_memory_revision")) is not int
            or snapshot["project_memory_revision"] != by_profile[snapshot["id"]].revision
            or not consent_matches(by_profile[snapshot["id"]], snapshot_recipient(
                novel_id, snapshot, run.get("_workspace_model_config"),
            ))
        ):
            raise ValueError("任务的作品记忆版本不一致。")
