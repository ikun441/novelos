import json

from fastapi import HTTPException
from sqlalchemy import func, or_, select

from backend.app.models import Chapter, Entity, WorkflowTask
from backend.app.schemas.workflows import READ_CAPABILITIES, WorkflowDraft, WorkflowEdge, validate_workflow
from backend.app.services.agent_capabilities import profile_capabilities


class SourceConflict(HTTPException):
    def __init__(self):
        super().__init__(409, "检索来源已变化，请取消本次运行，按最新资料重新启动。")


READS = READ_CAPABILITIES
CONNECTION_FIELDS = ("base_url", "model", "api_format", "streaming")


def inputs_by_node(draft: WorkflowDraft) -> dict[str, list[WorkflowEdge]]:
    inputs: dict[str, list[WorkflowEdge]] = {node.id: [] for node in draft.nodes}
    for edge in draft.edges:
        inputs[edge.target].append(edge)
    return inputs


def authorize(work, novel_id, draft, settings_data, secrets, *, expected=None):
    order = validate_workflow(work.session, novel_id, draft)
    inputs = inputs_by_node(draft)
    nodes = {node.id: node for node in draft.nodes}
    required: dict[str, set[str]] = {}
    profiles = {}
    snapshots = {}
    for node_id in order:
        node = nodes[node_id]
        required[node_id] = set().union(*(required[edge.source] for edge in inputs[node_id]))
        if node.kind in READS:
            required[node_id].add(READS[node.kind])
        if not node.profile_id:
            continue
        if node.profile_id not in profiles:
            profile = work.agents.view(work.agents.get(node.profile_id, novel_id), include_avatar=False)
            profiles[node.profile_id] = profile
            snapshots[node.profile_id] = {
                "revision": profile["revision"], "provider_id": profile["provider_id"], "profile": profile,
            }
        if node.kind == "agent" and not required[node_id].issubset(profile_capabilities(profiles[node.profile_id])):
            raise HTTPException(403, f"节点 {node_id} 的档案未获准读取所有上游材料。")
    connections = {}
    defaults = None
    for node in draft.nodes:
        if node.kind != "agent" or node.profile_id in connections:
            continue
        profile = profiles[node.profile_id]
        provider_id = profile["provider_id"]
        if provider_id:
            provider = work.providers.view(work.providers.get(provider_id))
            settings = {key: provider[key] for key in CONNECTION_FIELDS}
            snapshots[node.profile_id]["provider_revision"] = provider["revision"]
            snapshots[node.profile_id]["provider"] = provider
            settings["api_key"] = secrets.get_for_reference("agent-provider-" + provider_id)
        else:
            if defaults is None:
                defaults = settings_data(work.settings.values())
            settings = {key: defaults[key] for key in (*CONNECTION_FIELDS, "api_key")}
            snapshots[node.profile_id]["defaults"] = {key: settings[key] for key in CONNECTION_FIELDS}
        if profile["model"]:
            settings["model"] = profile["model"]
        if not settings["api_key"]:
            raise HTTPException(409, f"节点 {node.id} 尚未配置可用的模型密钥。")
        connections[node.profile_id] = settings
    if expected is not None and _canonical(snapshots) != _canonical(expected):
        raise HTTPException(409, "Agent 或模型配置已变化，请检查并新建一次运行。")
    return order, snapshots, profiles, connections


def _canonical(value):
    return json.dumps(value, sort_keys=True, allow_nan=False)


def check_snapshot(work, run, settings_data, secrets):
    try:
        draft = WorkflowDraft.model_validate_json(run.definition_json)
        expected = json.loads(run.grants_json)
        if not isinstance(expected, dict):
            raise ValueError("Invalid workflow grants")
        _, _, profiles, connections = authorize(
            work, run.novel_id, draft, settings_data, secrets, expected=expected,
        )
        for node in draft.nodes:
            if node.kind not in READS:
                continue
            task = work.session.get(WorkflowTask, (run.id, node.id))
            if task is None:
                raise ValueError("Missing workflow task")
            if task.status == "completed":
                _, sources = retrieve(work.session, run.novel_id, node)
                if _canonical(sources) != _canonical(json.loads(task.sources_json)):
                    raise SourceConflict()
        return draft, profiles, connections
    except (ValueError, TypeError, KeyError, RecursionError) as error:
        raise HTTPException(409, "工作流快照已损坏，请检查并新建运行。") from error


def retrieve(session, novel_id, node):
    chapter = node.kind == "search"
    model = Chapter if chapter else Entity
    title = Chapter.title if chapter else Entity.name
    match = func.instr(model.content, node.keyword)
    excerpt = func.substr(model.content, func.max(1, match - 180), 600)
    query = select(model.id, title, model.revision, excerpt).where(
        model.novel_id == novel_id, or_(func.instr(title, node.keyword) > 0, match > 0),
    )
    if not chapter:
        query = query.where(Entity.kind != "角色")
    if node.kind == "canon":
        query = query.where(Entity.status == "已确认")
    query = query.order_by(Chapter.position if chapter else Entity.name, model.id).limit(8)
    rows = session.execute(query).all()
    output = "\n\n".join(
        f"【正式设定 · {name} · r{revision}】\n{content}" if node.kind == "canon" else
        f"【{name} · {record_id} · r{revision}】\n{content}"
        for record_id, name, revision, content in rows
    )
    return output, [[record_id, revision] for record_id, _, revision, _ in rows]
