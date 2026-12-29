"""Bind one-run author notes to individual tasks without persisting their text."""
import json
from dataclasses import dataclass

from fastapi import HTTPException
from sqlalchemy import select

from backend.app.models import AgentLongTermMemory, AgentProfile
from backend.app.repositories.agent_project_memory import current_recipient, current_workspace, snapshot_recipient
from backend.app.schemas.writing import RunTaskMemory
from backend.app.services.agent_capabilities import profile_capabilities
from backend.app.services.agent_configuration import configuration_digest


def long_term_digest(novel_id: str, profile_revision: int, memory: AgentLongTermMemory) -> str:
    return configuration_digest([
        "long-term", novel_id, memory.profile_id, profile_revision, memory.revision, memory.content,
    ])


@dataclass(frozen=True, repr=False)
class TaskMemoryBatch:
    run_id: str
    novel_id: str
    team_id: str | None
    entries: tuple[tuple[str, RunTaskMemory], ...]

    def for_task(self, task_id: str) -> RunTaskMemory | None:
        return next((note for target, note in self.entries if target == task_id), None)


def bind_task_memory(run, payload, available_provider_ids, workspace_key):
    if not payload.task_memories:
        return None
    tasks = {}
    for task in run["tasks"]:
        snapshot = task.get("_agent_profile_config")
        if snapshot:
            tasks[snapshot["id"] if payload.team_id else task["role"]] = task
    entries = []
    for note in payload.task_memories:
        task = tasks.get(note.profile_id if payload.team_id else note.role)
        if task is None or task["_agent_profile_config"]["id"] != note.profile_id:
            raise HTTPException(422, "任务记忆接收者不在本轮选定的角色或团队中。")
        snapshot = task["_agent_profile_config"]
        provider = snapshot.get("provider")
        has_key = provider["id"] in available_provider_ids if provider else workspace_key
        if not has_key or "read_project" not in profile_capabilities(snapshot):
            raise HTTPException(403, "发送任务记忆需要为接收档案配置可用模型密钥并授权读取作品资料。")
        entries.append((task["id"], note))
    return TaskMemoryBatch(run["id"], run["novel_id"], payload.team_id, tuple(entries))


def check_task_memory(session, run, batch: TaskMemoryBatch | None) -> int:
    if not run.get("task_memory_requested") and batch is None:
        return 0
    team = run.get("agent_team")
    if (not run.get("task_memory_requested") or not batch or not batch.entries
            or batch.run_id != run["id"] or batch.novel_id != run["novel_id"]
            or batch.team_id != (team["id"] if team else None)
            or run["mode"] != "model" or run["is_proposal_review"] or run.get("character_id")
            or run["recovery_supported"]
            or not any(item["type"] == "project" and item["id"] == batch.novel_id for item in run["_context_payload"])):
        raise ValueError("本次运行缺少有效的任务记忆授权。")
    tasks = {task["id"]: task for task in run["tasks"]}
    workspace = current_workspace(session)
    profile_ids = {note.profile_id for _, note in batch.entries}
    profiles = {profile.id: profile for profile in session.scalars(select(AgentProfile).where(
        AgentProfile.id.in_(profile_ids), AgentProfile.enabled.is_(True),
    ))}
    referenced = {note.profile_id for _, note in batch.entries if note.long_term}
    preferences = {item.profile_id: item for item in session.scalars(select(AgentLongTermMemory).where(
        AgentLongTermMemory.profile_id.in_(referenced),
    ))} if referenced else {}
    size = 0
    targets = set()
    for task_id, note in batch.entries:
        task = tasks[task_id]
        snapshot = task.get("_agent_profile_config") or {}
        if (task_id in targets or snapshot.get("id") != note.profile_id
                or snapshot.get("revision") != note.profile_revision
                or note.role != (None if team else task["role"])
                or note.team_revision != (team["revision"] if team else None)
                or "read_project" not in profile_capabilities(snapshot)):
            raise ValueError("任务记忆的接收角色已变化。")
        targets.add(task_id)
        profile = profiles.get(note.profile_id)
        if (not profile or profile.novel_id not in (None, batch.novel_id) or profile.revision != note.profile_revision
                or "read_project" not in profile_capabilities({"capabilities": json.loads(profile.capabilities_json)})):
            raise ValueError("任务记忆的接收档案已变化。")
        frozen = snapshot_recipient(batch.novel_id, snapshot, run.get("_workspace_model_config"))
        current = current_recipient(session, batch.novel_id, profile, workspace)
        if not frozen or not current or frozen["digest"] != note.recipient_digest or current != frozen:
            raise ValueError("任务记忆的模型接收端已变化。")
        size += len(note.content or "")
        if note.long_term:
            memory = preferences.get(note.profile_id)
            if (not memory or not memory.content.strip() or memory.revision != note.long_term.revision
                    or long_term_digest(batch.novel_id, profile.revision, memory) != note.long_term.digest):
                raise ValueError("长期记忆已变化或清空。")
            size += len(memory.content)
    if sorted(targets) != run["_task_memory_targets"]:
        raise ValueError("任务记忆的接收范围已变化。")
    return size
