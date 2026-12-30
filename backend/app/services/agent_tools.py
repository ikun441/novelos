"""One-run Agent tools. The model chooses content, never the target or authority."""
import json
from dataclasses import dataclass
from types import MappingProxyType

from fastapi import HTTPException
from sqlalchemy import select

from backend.app.models import Chapter, Entity
from backend.app.schemas.agent_tools import DeclinedReply, EntityToolRequest, ProposalReply, ProposalToolRequest, RunToolRequest
from backend.app.schemas.proposals import ProposalCreate, ProposalEvidence
from backend.app.services.agent_capabilities import profile_capabilities
from backend.app.services.agent_configuration import configuration_digest


@dataclass(frozen=True)
class ToolPolicy:
    role: str
    required: frozenset[str]
    instructions: str


def _entity_policy(name: str, label: str, *reads: str) -> ToolPolicy:
    return ToolPolicy(
        role="world", required=frozenset((name, *reads)),
        instructions=(
            f'\n只为 tool_target.entity_id 指定的一项{label}提出修改。只返回一个 JSON 对象，不要代码围栏。'
            f'如需修改，返回 {{"tool":"{name}","title":"标题","reason":"修改依据",'
            '"suggested_content":"修改后的完整说明"}，最多 20000 字，仅替换 content。'
            '不得修改名称、类别、状态、心理档案、关系、规则字段或备注。'
            '只有 tool_target 含 quote_chapters 时，可附加 chapter_quotes 数组，最多 8 条，不重复。'
            '每条为 {"chapter_id":"获准章节的 ID","excerpt":"连续原文"}，须逐字摘自获准章节，每条 1–500 字。'
            '如无需修改或不能给出完整说明，返回 {"tool":"none","message":"原因"}。'
            '不得输出其他参数。只会创建待作者审阅的提案，不得批准或写入正式内容。此约定优先于其他输出格式。'
        ),
    )


TOOLS = MappingProxyType({
    "create_character_proposal": _entity_policy(
        "create_character_proposal", "人物简介", "read_characters", "read_character_psychology",
    ),
    "create_world_proposal": _entity_policy("create_world_proposal", "世界设定", "read_world"),
    "create_proposal": ToolPolicy(
        role="writer", required=frozenset({"read_chapters", "create_proposal"}),
        instructions=(
            '\n本任务的输出仅限单个 JSON 对象，不要代码围栏。以参考材料中 tool_target 指定的章节为唯一目标。'
            '如需修改，返回 {"tool":"create_proposal","title":"标题","reason":"修改依据",'
            '"suggested_content":"修改后的完整章节正文"}，不是片段或差异。'
            '只有 tool_target 含 quote_chapters 时，提案才可额外附加 chapter_quotes 数组，最多 8 条。'
            '每条格式为 {"chapter_id":"获准章节的 ID","excerpt":"连续原文"}，限 quote_chapters 列出的章节，'
            '须逐字摘自对应 selected_sources 的章节正文，每条 1–500 字，不重复，不可改写或引用摘要。无引用请省略。'
            '不得输出其他参数。'
            '如无必要或不能给出完整稿，返回 {"tool":"none","message":"原因"}。'
            '只会创建待作者审阅的提案，不得批准或修改正式内容。此约定优先于其他输出格式。'
        ),
    ),
})


@dataclass(frozen=True)
class ToolPermit:
    run_id: str
    novel_id: str
    task_id: str
    request: ProposalToolRequest
    scope: str

    def metadata(self) -> dict:
        return {"task_id": self.task_id, **self.request.model_dump(mode="json", exclude_defaults=True)}

    def target(self) -> dict:
        return self.request.model_dump(include={"name", "entity_id", "chapter_id", "target_revision"})

    def model_target(self) -> dict:
        target = self.target()
        if self.request.quote_chapters:
            target["quote_chapters"] = [item.model_dump() for item in self.request.quote_chapters]
        return target


def _scope(run: dict) -> str:
    return configuration_digest([
        run["id"], run["novel_id"], run["prompt"], run["agent_team"], run["_workspace_model_config"],
        run["_context_payload"], run["_project_memory_grants"], run["_task_memory_targets"], run["images_requested"],
        [[item["id"], item["role"], item["position"], item.get("_agent_profile_config")] for item in run["tasks"]],
    ])


def tool_receipt(context: dict, run_status: str) -> dict | None:
    grant = context.get("tool_request")
    if not isinstance(grant, dict) or not isinstance(grant.get("name"), str) or grant["name"] not in TOOLS:
        return None
    field = "chapter_id" if grant["name"] == "create_proposal" else "entity_id"
    receipt = {key: grant.get(key) for key in ("name", "task_id", field, "target_revision")}
    if isinstance(grant.get("quote_chapters"), list):
        receipt["quote_chapters"] = [
            {"chapter_id": item.get("chapter_id"), "revision": item.get("revision")}
            for item in grant["quote_chapters"] if isinstance(item, dict)
        ]
    result = context.get("tool_result")
    receipt["status"] = "requested" if run_status in ("queued", "running") else "not_executed"
    if run_status == "completed" and isinstance(result, dict):
        if result.get("status") in ("declined", "conflict", "unchanged"):
            receipt["status"] = result["status"]
        elif result.get("status") == "created" and isinstance(result.get("proposal_id"), str):
            receipt.update(status="created", proposal_id=result["proposal_id"])
    return receipt


def bind_tool(session, run: dict, request: ProposalToolRequest, available_provider_ids, workspace_key: bool) -> ToolPermit:
    policy = TOOLS[request.name]
    matches = [task for task in run["tasks"] if task["role"] == policy.role
               and task.get("agent_profile", {}).get("id") == request.profile_id]
    if len(matches) != 1 or run["mode"] != "model" or run["is_proposal_review"] or run.get("character_id") is not None:
        raise HTTPException(403, "只有本次模型协作中指定的角色任务可以提交此类提案。")
    task = matches[0]
    profile = task["_agent_profile_config"]
    provider = profile.get("provider")
    if not (provider["id"] in available_provider_ids if provider else workspace_key):
        raise HTTPException(403, "提交提案的档案需要可用的模型密钥。")
    grants = profile_capabilities(profile)
    if not policy.required.issubset(grants) or (request.quote_chapters and "read_chapters" not in grants):
        raise HTTPException(403, "档案缺少目标读取、提案或章节引文权限。")
    selected = {source["id"]: source["content"] for source in run["_context_payload"] if source["type"] == "chapter"}
    if isinstance(request, EntityToolRequest):
        entry = next((item["content"] for item in run["_context_payload"]
                      if item["type"] == "entity" and item["id"] == request.entity_id), None)
        if (not entry or entry.get("status") == "已归档"
                or (entry.get("kind") == "角色") != (request.name == "create_character_proposal")):
            raise HTTPException(403, "请选择已纳入本轮参考资料且未归档的同类设定。")
    elif request.chapter_id not in selected:
        raise HTTPException(403, "提案目标必须已选入本轮参考资料。")
    if any(item.chapter_id not in selected for item in request.quote_chapters):
        raise HTTPException(403, "允许引用的章节必须已选入本轮参考资料。")
    permit = ToolPermit(run["id"], run["novel_id"], task["id"], request, _scope(run))
    try:
        check_tool(session, run | {"_tool_request": permit.metadata()}, permit)
    except ValueError as error:
        raise HTTPException(409, "档案、团队、目标或引用章节已变化，请刷新后重新确认提案范围。") from error
    return permit


def check_tool(session, run: dict, permit: ToolPermit | None) -> None:
    if permit is None and run.get("_tool_request") is None:
        return
    if (permit is None or permit.run_id != run["id"] or permit.novel_id != run["novel_id"]
            or run["mode"] != "model" or run["is_proposal_review"] or run.get("character_id") is not None
            or run["recovery_supported"] or run.get("_tool_result") is not None
            or configuration_digest(run.get("_tool_request")) != configuration_digest(permit.metadata())
            or _scope(run) != permit.scope):
        raise ValueError("本次任务缺少有效的工具授权。")
    request = permit.request
    policy = TOOLS[request.name]
    task = next((item for item in run["tasks"] if item["id"] == permit.task_id), None)
    team = run.get("agent_team")
    if (not task or task["role"] != policy.role or request.team_revision != (team["revision"] if team else None)):
        raise ValueError("工具所属任务已变化。")
    profile = task.get("_agent_profile_config") or {}
    if (profile.get("id") != request.profile_id or profile.get("revision") != request.profile_revision
            or not policy.required.issubset(profile_capabilities(profile))
            or (request.quote_chapters and "read_chapters" not in profile_capabilities(profile))):
        raise ValueError("工具所属档案已变化。")
    selected = {source["id"]: source["content"]["content"] for source in run["_context_payload"]
                if source["type"] == "chapter"}
    expected = {item.chapter_id: item.revision for item in request.quote_chapters}
    if isinstance(request, EntityToolRequest):
        entity = session.get(Entity, request.entity_id)
        source = next((item["content"] for item in run["_context_payload"]
                       if item["type"] == "entity" and item["id"] == request.entity_id), None)
        if (entity is None or entity.novel_id != permit.novel_id or entity.status == "已归档"
                or entity.revision != request.target_revision or not source
                or (entity.kind == "角色") != (request.name == "create_character_proposal")
                or any(source.get(key) != getattr(entity, key) for key in ("id", "kind", "name", "content", "status"))):
            raise ValueError("提案目标设定已变化。")
    elif expected.setdefault(request.chapter_id, request.target_revision) != request.target_revision:
        raise ValueError("提案目标与引用版本冲突。")
    if not expected:
        return
    actual = session.execute(select(Chapter.id, Chapter.revision, Chapter.content).where(
        Chapter.novel_id == permit.novel_id, Chapter.id.in_(expected.keys()),
    )).all()
    if len(actual) != len(expected) or any(
        expected[row.id] != row.revision or selected.get(row.id) != row.content for row in actual
    ):
        raise ValueError("提案目标或引用章节已变化。")


def _unique_object(pairs: list[tuple[str, object]]) -> dict:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("工具回复包含重复字段。")
    return result


def parse_tool_reply(permit: ToolPermit, output: str, chapters: list[dict] | None = None) -> ProposalReply | DeclinedReply:
    if len(output) > 1_300_000:
        raise ValueError("工具回复过长。")
    try:
        data = json.loads(output, object_pairs_hook=_unique_object)
    except RecursionError as error:
        raise ValueError("工具回复无效。") from error
    if isinstance(data, dict) and data.get("tool") == "none":
        return DeclinedReply.model_validate(data)
    if not isinstance(data, dict) or data.get("tool") != permit.request.name:
        raise ValueError("未授权的工具调用。")
    reply = ProposalReply.model_validate(data)
    if isinstance(permit.request, EntityToolRequest) and len(reply.suggested_content) > 20000:
        raise ValueError("设定提案超过长度限制。")
    allowed = {item.chapter_id for item in permit.request.quote_chapters}
    delivered = {item["id"]: item["content"] for item in chapters or [] if item["id"] in allowed}
    if any(quote.excerpt not in delivered.get(quote.chapter_id, "") for quote in reply.chapter_quotes):
        raise ValueError("提案引文不在本轮获准引用的原文中。")
    return reply


def _evidence(run: dict, permit: ToolPermit, reply: ProposalReply) -> list[ProposalEvidence]:
    evidence = []
    if isinstance(permit.request, RunToolRequest):
        evidence.append(ProposalEvidence(source_type="chapter", source_id=permit.request.chapter_id, label="目标章节"))
    label = "写作任务产物" if isinstance(permit.request, RunToolRequest) else "世界观任务产物"
    evidence.append(ProposalEvidence(source_type="task", source_id=permit.task_id, label=label))
    versions = {item.chapter_id: item.revision for item in permit.request.quote_chapters}
    chapters = {item["id"]: item["content"] for item in run["_context_payload"]
                if item["type"] == "chapter" and item["id"] in versions}
    for quote in reply.chapter_quotes:
        source = chapters[quote.chapter_id]
        label = f"第 {source['position'] + 1} 章 · v{versions[quote.chapter_id]} · {source['title']}"
        evidence.append(ProposalEvidence(source_type="chapter", source_id=quote.chapter_id, label=label[:160],
                                         excerpt=quote.excerpt))
    return evidence


def finish_tool(work, permit: ToolPermit, reply: ProposalReply | DeclinedReply | None) -> None:
    run = work.runs.get(permit.run_id)
    view = work.runs.view(run, include_context_payload=True)
    check_tool(work.session, view, permit)
    task = next(item for item in view["tasks"] if item["id"] == permit.task_id)
    if run.status != "completed" or task["status"] != "completed":
        return
    if not reply or task["output"] != (reply.message if isinstance(reply, DeclinedReply) else reply.suggested_content):
        raise ValueError("工具结果与已接收产物不一致。")
    request = permit.request
    result = {"status": "declined"}
    if isinstance(reply, ProposalReply):
        target = (work.session.get(Entity, request.entity_id) if isinstance(request, EntityToolRequest)
                  else work.session.get(Chapter, request.chapter_id))
        if target.content == reply.suggested_content:
            result = {"status": "unchanged"}
        else:
            payload = ProposalCreate(
                task_id=permit.task_id, target_revision=request.target_revision, title=reply.title,
                reason=reply.reason, suggested_content=reply.suggested_content,
                evidence=_evidence(view, permit, reply),
            )
            try:
                with work.session.begin_nested():
                    proposal = work.proposals.create(
                        run.novel_id, target.id, payload, entity=isinstance(request, EntityToolRequest), tool_permit=permit,
                    )
            except HTTPException as error:
                if error.status_code != 409:
                    raise
                result = {"status": "conflict"}
            else:
                result = {"status": "created", "proposal_id": proposal["id"]}
    context = json.loads(run.context_json)
    context["tool_result"] = result
    run.context_json = json.dumps(context, ensure_ascii=False, separators=(",", ":"))
    work.audit.record("agent_tool." + result["status"], "task", permit.task_id, {
        "novel_id": run.novel_id, "run_id": run.id, **permit.target(), **result,
    })
