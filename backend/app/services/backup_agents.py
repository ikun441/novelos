"""Portable, inert book agents. Only authored team and workflow structure crosses books."""
import json
import re
import sqlite3
import unicodedata
from collections import Counter
from collections.abc import Callable
from graphlib import TopologicalSorter
from typing import TYPE_CHECKING, Annotated, Literal, Self

from fastapi import HTTPException
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from backend.app.schemas.workflows import READ_CAPABILITIES, WorkflowDraft, _topological_order

if TYPE_CHECKING:
    from backend.app.services.backups import BackupPackage


AGENT_TABLES = ("agent_profiles", "agent_teams", "agent_team_members", "workflows")
AGENT_FIELDS = {"agent_profiles", "agent_placeholders", "agent_teams", "workflows"}
_REVIEW_PROMPT = "此档案来自作品包。请先核对角色、填写系统指令并检查模型与权限，再启用。"

_CONNECTION = re.compile(
    r"(?i)://|(?:https?|wss?|ftp|file|data):|//[a-z0-9\[]|www\."
    r"|(?:localhost|\d{1,3}(?:\.\d{1,3}){3}|\[[0-9a-f:]+\])(?::\d+|/|\b)"
    r"|(?<![a-z0-9-])[a-z0-9-]+\.[a-z]{2,}(?::\d+|/|\b)"
    r"|(?:api[ _-]?key|base[ _-]?url|access[ _-]?token|refresh[ _-]?token|client[ _-]?secret"
    r"|authorization|password|secret(?:[ _-]?key)?|密钥|令牌|凭证|密码|token)[\s\"']*[:=]"
    r"|(?:bearer|basic)\s+\S+|(?<![a-z0-9])(?:sk|rk|pk)[-_][a-z0-9_-]{6,}|-----BEGIN [A-Z ]*PRIVATE KEY"
    r"|eyJ[a-z0-9_-]{6,}\.[a-z0-9_-]+\.[a-z0-9_-]+|(?:gh[pousr]_|github_pat_|AIza)[a-z0-9_-]{12,}"
)


def _portable_text(value: str) -> str:
    value.encode("utf-8")
    if "\x00" in value or _CONNECTION.search(unicodedata.normalize("NFKC", value)):
        raise ValueError("non-portable agent text")
    return value


_Text = Annotated[str, AfterValidator(_portable_text)]
_Id = Annotated[_Text, Field(min_length=1, max_length=120, pattern=r"^[A-Za-z0-9_-]+$")]
_Name = Annotated[_Text, Field(min_length=1, max_length=120, pattern=r"\S")]


class _Record(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    id: _Id
    novel_id: _Id


class BackupAgentProfile(_Record):
    name: _Name
    role: _Text = Field(min_length=1, max_length=80, pattern=r"\S")
    description: _Text = Field(max_length=1000)
    failure_policy: Literal["stop", "continue", "retry"]


class BackupAgentPlaceholder(_Record):
    """An anonymous slot shared by references to one global Agent, never its identity."""

    id: _Id = Field(pattern=r"^unbound-[1-9][0-9]{0,5}$")


class _Member(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    profile_id: _Id
    responsibility: _Text = Field(max_length=1000)
    position: int = Field(ge=0, lt=64)
    depends_on: list[_Id] = Field(max_length=63)


class BackupAgentTeam(_Record):
    name: _Name
    description: _Text = Field(max_length=2000)
    leader_profile_id: _Id | None
    members: list[_Member] = Field(min_length=1, max_length=64)

    @model_validator(mode="after")
    def validate_team(self) -> Self:
        dependencies = {member.profile_id: member.depends_on for member in self.members}
        if len(dependencies) != len(self.members):
            raise ValueError("duplicate team member")
        if self.leader_profile_id is not None and self.leader_profile_id not in dependencies:
            raise ValueError("team leader is not a member")
        for position, member in enumerate(self.members):
            parents = set(member.depends_on)
            if member.position != position or len(parents) != len(member.depends_on) or parents - dependencies.keys():
                raise ValueError("invalid member position or dependency")
        TopologicalSorter(dependencies).prepare()
        return self


class BackupWorkflow(_Record):
    definition: WorkflowDraft

    @model_validator(mode="after")
    def validate_definition(self) -> Self:
        draft = self.definition
        _portable_text(draft.name)
        _portable_text(draft.description)
        for node in draft.nodes:
            for text in (node.id, node.title, node.prompt, node.keyword):
                _portable_text(text)
            if node.kind != "agent" and node.prompt:
                raise ValueError("unused node prompt")
            if node.kind not in READ_CAPABILITIES and node.kind != "condition" and node.keyword:
                raise ValueError("unused node keyword")
        try:
            _topological_order(draft)
        except HTTPException as error:
            raise ValueError("invalid workflow graph") from error
        return self


def validate_agents(package: "BackupPackage") -> None:
    records = [*package.agent_profiles, *package.agent_placeholders, *package.agent_teams, *package.workflows]
    if any(record.novel_id != package.novel.id for record in records):
        raise ValueError("agent record belongs to another book")
    local = {profile.id for profile in package.agent_profiles}
    slots = {slot.id for slot in package.agent_placeholders}
    used = {member.profile_id for team in package.agent_teams for member in team.members}
    used.update(node.profile_id for flow in package.workflows for node in flow.definition.nodes if node.profile_id)
    if used - local != slots:
        raise ValueError("missing agent profile or unused placeholder")


def agent_counts(package: "BackupPackage") -> dict[str, int]:
    names = Counter(unicodedata.normalize("NFKC", profile.name).strip().casefold() for profile in package.agent_profiles)
    return {
        "agent_profiles": len(package.agent_profiles),
        "agent_name_conflicts": sum(1 for count in names.values() if count > 1),
        "agent_placeholders": len(package.agent_placeholders),
        "agent_teams": len(package.agent_teams),
        "agent_team_members": sum(len(team.members) for team in package.agent_teams),
        "workflows": len(package.workflows),
        "workflow_nodes": sum(len(flow.definition.nodes) for flow in package.workflows),
    }


def read_agents(
    connection: sqlite3.Connection, novel_id: str, max_bytes: int,
    unique_object: Callable[[list[tuple[str, object]]], dict[str, object]],
) -> dict[str, list[dict]]:
    remaining = max_bytes

    def decode(raw: str) -> object:
        if not isinstance(raw, str):
            raise ValueError("invalid stored JSON")
        if len(raw.encode("utf-8")) > max_bytes:
            raise HTTPException(413, "备份超过 10 MB 限制。")
        return json.loads(raw, object_pairs_hook=unique_object)

    def record(item: _Record) -> dict:
        nonlocal remaining
        remaining -= len(item.model_dump_json().encode("utf-8"))
        if remaining < 0:
            raise HTTPException(413, "备份超过 10 MB 限制。")
        return item.model_dump()

    try:
        profiles = [record(BackupAgentProfile.model_validate(dict(row))) for row in connection.execute(
            "SELECT id,novel_id,name,role,description,failure_policy FROM agent_profiles "
            "WHERE novel_id=? ORDER BY id", (novel_id,),
        )]
        local = {item["id"] for item in profiles}
        aliases: dict[str, str] = {}

        def reference(profile_id: str) -> str:
            if profile_id in local:
                return profile_id
            if profile_id not in aliases:
                aliases[profile_id] = f"unbound-{len(aliases) + 1}"
            return aliases[profile_id]

        teams = {row["id"]: dict(row) | {"members": []} for row in connection.execute(
            "SELECT id,novel_id,name,description,leader_profile_id FROM agent_teams "
            "WHERE novel_id=? ORDER BY id", (novel_id,),
        )}
        for row in connection.execute(
            "SELECT team_id,novel_id,profile_id,profile_novel_id,position,responsibility,depends_on_json "
            "FROM agent_team_members WHERE novel_id=? OR team_id IN (SELECT id FROM agent_teams WHERE novel_id=?) "
            "ORDER BY team_id,position", (novel_id, novel_id),
        ):
            expected_scope = novel_id if row["profile_id"] in local else None
            if row["novel_id"] != novel_id or row["team_id"] not in teams or row["profile_novel_id"] != expected_scope:
                raise ValueError("inconsistent team ownership")
            teams[row["team_id"]]["members"].append({
                "profile_id": row["profile_id"], "position": row["position"],
                "responsibility": row["responsibility"], "depends_on": decode(row["depends_on_json"]),
            })
        portable_teams = []
        for raw in teams.values():
            team = BackupAgentTeam.model_validate(raw)
            if team.leader_profile_id is not None:
                team.leader_profile_id = reference(team.leader_profile_id)
            for member in team.members:
                member.profile_id = reference(member.profile_id)
                member.depends_on = [reference(parent) for parent in member.depends_on]
            portable_teams.append(record(team))
        workflows = []
        for row in connection.execute(
            "SELECT id,novel_id,definition_json FROM workflows WHERE novel_id=? ORDER BY id", (novel_id,),
        ):
            flow = BackupWorkflow.model_validate({
                "id": row["id"], "novel_id": row["novel_id"], "definition": decode(row["definition_json"]),
            })
            for node in flow.definition.nodes:
                if node.profile_id is not None:
                    node.profile_id = reference(node.profile_id)
            workflows.append(record(flow))
        if aliases:
            count = connection.execute(
                "SELECT COUNT(*) FROM agent_profiles WHERE novel_id IS NULL AND id IN (SELECT value FROM json_each(?))",
                (json.dumps(list(aliases)),),
            ).fetchone()[0]
            if count != len(aliases):
                raise ValueError("unresolved or foreign agent reference")
        return {
            "agent_profiles": profiles, "agent_teams": portable_teams, "workflows": workflows,
            "agent_placeholders": [{"id": alias, "novel_id": novel_id} for alias in aliases.values()],
        }
    except (TypeError, ValueError, RecursionError) as error:
        raise HTTPException(409, "请检查本书 Agent、团队和工作流的关联、格式及文本中的服务地址或凭据。") from error


def restore_agents(
    connection: sqlite3.Connection, package: "BackupPackage", novel_id: str, stamp: str, new_id: Callable[[str], str],
) -> None:
    profile_ids: dict[str, str] = {}

    def insert_profile(source_id: str, name: str, role: str, description: str, failure_policy: str) -> None:
        profile_ids[source_id] = new_id("agent-profile")
        connection.execute(
            "INSERT INTO agent_profiles (id,novel_id,name,role,description,failure_policy,system_prompt,"
            "enabled,session_memory_enabled,capabilities_json,provider_id,model,model_params_json,avatar_url,"
            "work_goal,behavior_constraints,output_format,revision,created_at,updated_at) "
            "VALUES (?,?,?,?,?,?,?,0,0,'[]',NULL,NULL,'{}',NULL,'','','',1,?,?)",
            (profile_ids[source_id], novel_id, name, role, description, failure_policy, _REVIEW_PROMPT, stamp, stamp),
        )

    for profile in package.agent_profiles:
        insert_profile(profile.id, profile.name, profile.role, profile.description, profile.failure_policy)
    for index, slot in enumerate(package.agent_placeholders, 1):
        insert_profile(slot.id, f"待分配 Agent {index}", "待分配", "原为全局档案，请重新分配或配置此成员。", "stop")
    for team in package.agent_teams:
        team_id = new_id("agent-team")
        leader = profile_ids[team.leader_profile_id] if team.leader_profile_id is not None else None
        connection.execute(
            "INSERT INTO agent_teams (id,novel_id,name,description,leader_profile_id,revision,created_at,updated_at) "
            "VALUES (?,?,?,?,?,1,?,?)", (team_id, novel_id, team.name, team.description, leader, stamp, stamp),
        )
        for member in team.members:
            parents = [profile_ids[parent] for parent in member.depends_on]
            connection.execute(
                "INSERT INTO agent_team_members (team_id,novel_id,profile_id,profile_novel_id,position,"
                "responsibility,depends_on_json) VALUES (?,?,?,?,?,?,?)",
                (team_id, novel_id, profile_ids[member.profile_id], novel_id, member.position,
                 member.responsibility, json.dumps(parents, separators=(",", ":"))),
            )
    for workflow in package.workflows:
        draft = workflow.definition.model_copy(deep=True)
        node_ids = {node.id: new_id("node") for node in draft.nodes}
        for node in draft.nodes:
            node.id = node_ids[node.id]
            if node.profile_id is not None:
                node.profile_id = profile_ids[node.profile_id]
        for edge in draft.edges:
            edge.source, edge.target = node_ids[edge.source], node_ids[edge.target]
        connection.execute(
            "INSERT INTO workflows (id,novel_id,definition_json,revision,created_at,updated_at) VALUES (?,?,?,1,?,?)",
            (new_id("workflow"), novel_id, draft.model_dump_json(), stamp, stamp),
        )
