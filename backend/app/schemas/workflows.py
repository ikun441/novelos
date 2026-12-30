import json
from graphlib import CycleError, TopologicalSorter
from typing import Annotated, Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from backend.app.models import AgentProfile, Novel
from backend.app.services.agent_capabilities import profile_capabilities


class WorkflowStart(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    revision: int = Field(ge=1)
    confirm_run: bool


class WorkflowAction(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    action: Literal["pause", "resume", "retry", "cancel", "approve", "reject"]
    node_id: str | None = Field(default=None, min_length=1, max_length=64)
    confirm_retry: bool = False

    @model_validator(mode="after")
    def check_target(self):
        if bool(self.node_id) != (self.action in ("approve", "reject")):
            raise ValueError("请仅为审批操作指定节点。")
        return self


_NodeId = Annotated[str, Field(pattern=r"^[A-Za-z][A-Za-z0-9_-]{0,63}$")]
_Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
READ_CAPABILITIES = {"search": "read_chapters", "knowledge": "read_world", "canon": "read_knowledge"}


class WorkflowNode(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)

    id: _NodeId
    kind: Literal["agent", "approval", "condition", "parallel", "merge", "search", "knowledge", "canon", "report", "end"]
    title: _Title
    x: float = Field(default=0.0, ge=0, le=8000)
    y: float = Field(default=0.0, ge=0, le=8000)
    profile_id: str | None = Field(default=None, min_length=1, max_length=120, pattern=r"\S")
    prompt: str = Field(default="", max_length=4000)
    condition: Literal["contains", "not_contains", "nonempty"] | None = None
    keyword: str = Field(default="", max_length=200)
    retries: int = Field(default=0, ge=0, le=3)
    timeout_seconds: int = Field(default=120, ge=5, le=900)

    @model_validator(mode="after")
    def validate_settings(self) -> "WorkflowNode":
        if self.kind == "agent" or self.kind in READ_CAPABILITIES:
            if self.profile_id is None:
                raise ValueError("Agent 和检索节点必须指定 Agent 档案。")
        elif self.profile_id is not None:
            raise ValueError("只有 Agent 和检索节点可以指定 Agent 档案。")
        if self.kind == "agent" and not self.prompt.strip():
            raise ValueError("Agent 节点的提示词不能为空。")
        if self.kind != "agent" and self.retries:
            raise ValueError("只有 Agent 节点可以设置重试次数。")
        if self.kind == "condition" and self.condition is None:
            raise ValueError("条件节点必须指定判断方式。")
        if self.kind in READ_CAPABILITIES or (self.kind == "condition" and self.condition != "nonempty"):
            if not self.keyword.strip():
                raise ValueError("检索和包含判断必须指定关键词。")
        return self


class WorkflowEdge(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    source: _NodeId
    target: _NodeId
    branch: Literal["always", "yes", "no"] = "always"


class WorkflowDraft(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    name: _Title
    description: str = Field(default="", max_length=1000)
    nodes: list[WorkflowNode] = Field(min_length=1, max_length=50)
    edges: list[WorkflowEdge] = Field(default_factory=list, max_length=150)


class WorkflowUpdate(WorkflowDraft):
    revision: int = Field(ge=1)


def _topological_order(draft: WorkflowDraft) -> list[str]:
    upstream: dict[str, list[str]] = {node.id: [] for node in draft.nodes}
    if len(upstream) != len(draft.nodes):
        raise HTTPException(422, "工作流节点标识不能重复。")
    if sum(node.kind == "end" for node in draft.nodes) != 1:
        raise HTTPException(422, "工作流必须有且仅有一个结束节点。")

    outgoing: dict[str, dict[str, str]] = {node_id: {} for node_id in upstream}
    for edge in draft.edges:
        if edge.source not in upstream or edge.target not in upstream:
            raise HTTPException(422, "连线两端必须是工作流中的节点。")
        if edge.source == edge.target:
            raise HTTPException(422, "节点不能连接自身。")
        if edge.target in outgoing[edge.source]:
            raise HTTPException(422, "同一对节点之间不能重复连线。")
        outgoing[edge.source][edge.target] = edge.branch
        upstream[edge.target].append(edge.source)

    for node in draft.nodes:
        targets = outgoing[node.id]
        if node.kind == "end":
            if targets:
                raise HTTPException(422, "结束节点不能有出边。")
            continue
        if not targets:
            raise HTTPException(422, f"节点 {node.id} 必须连接到后续节点。")
        if node.kind == "condition":
            if not upstream[node.id]:
                raise HTTPException(422, f"条件节点 {node.id} 必须有上游节点。")
            if len(targets) != 2 or set(targets.values()) != {"yes", "no"}:
                raise HTTPException(422, f"条件节点 {node.id} 必须有 yes、no 两条指向不同节点的出边。")
        elif any(branch != "always" for branch in targets.values()):
            raise HTTPException(422, "只有条件节点可以使用 yes、no 分支。")
        if node.kind == "parallel" and len(targets) < 2:
            raise HTTPException(422, f"并行节点 {node.id} 至少需要两条出边。")
        if node.kind == "merge" and len(upstream[node.id]) < 2:
            raise HTTPException(422, f"汇合节点 {node.id} 至少需要两条入边。")

    sorter = TopologicalSorter(upstream)
    positions = {node_id: index for index, node_id in enumerate(upstream)}
    try:
        sorter.prepare()
    except CycleError as error:
        raise HTTPException(422, "工作流不能包含循环依赖。") from error
    order = []
    while sorter.is_active():
        ready = sorted(sorter.get_ready(), key=positions.__getitem__)
        order.extend(ready)
        sorter.done(*ready)
    return order


def _capabilities(raw: str) -> set[str]:
    try:
        values = json.loads(raw)
    except (ValueError, TypeError, RecursionError):
        return set()
    return profile_capabilities({"capabilities": values})


def validate_workflow(session: Session, novel_id: str, draft: WorkflowDraft) -> list[str]:
    order = _topological_order(draft)
    if session.scalar(select(Novel.id).where(Novel.id == novel_id)) is None:
        raise HTTPException(404, "作品不存在，或已被删除。")

    profile_ids = {node.profile_id for node in draft.nodes if node.profile_id is not None}
    if not profile_ids:
        return order
    statement = select(AgentProfile.id, AgentProfile.capabilities_json).where(
        AgentProfile.id.in_(profile_ids),
        AgentProfile.enabled.is_(True),
        or_(AgentProfile.novel_id.is_(None), AgentProfile.novel_id == novel_id),
    )
    grants = {profile_id: _capabilities(raw) for profile_id, raw in session.execute(statement)}
    for node in draft.nodes:
        if node.profile_id is None:
            continue
        if node.profile_id not in grants:
            raise HTTPException(422, f"节点 {node.id} 必须使用已启用的全局或当前作品 Agent 档案。")
        required = READ_CAPABILITIES.get(node.kind)
        if required and required not in grants[node.profile_id]:
            raise HTTPException(403, f"节点 {node.id} 的 Agent 档案缺少 {required} 权限。")
    return order
