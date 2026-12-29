"""One-run Agent tools. The model chooses content, never the target or authority."""
import json
from dataclasses import dataclass
from types import MappingProxyType

from fastapi import HTTPException

from backend.app.models import Chapter
from backend.app.schemas.agent_tools import DeclinedReply, ProposalReply, RunToolRequest
from backend.app.schemas.proposals import ProposalCreate, ProposalEvidence
from backend.app.services.agent_capabilities import profile_capabilities
from backend.app.services.agent_configuration import configuration_digest


@dataclass(frozen=True)
class ToolPolicy:
    role: str
    required: frozenset[str]
    instructions: str


TOOLS = MappingProxyType({
    "create_proposal": ToolPolicy(
        role="writer", required=frozenset({"read_chapters", "create_proposal"}),
        instructions=(
            '\n本任务的输出仅限单个 JSON 对象，不要代码围栏。以参考材料中 tool_target 指定的章节为唯一目标。'
            '如需修改，返回 {"tool":"create_proposal","title":"标题","reason":"修改依据",'
            '"suggested_content":"修改后的完整章节正文"}，不是片段或差异。不得输出其他参数。'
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
    request: RunToolRequest
    scope: str

    def metadata(self) -> dict:
        return {"task_id": self.task_id, **self.request.model_dump()}

    def target(self) -> dict:
        return {"name": self.request.name, "chapter_id": self.request.chapter_id,
                "target_revision": self.request.target_revision}


def _scope(run: dict) -> str:
    return configuration_digest([
        run["id"], run["novel_id"], run["prompt"], run["agent_team"], run["_workspace_model_config"],
        run["_context_payload"], run["_project_memory_grants"], run["_task_memory_targets"], run["images_requested"],
        [[item["id"], item["role"], item["position"], item.get("_agent_profile_config")] for item in run["tasks"]],
    ])


def tool_receipt(context: dict, run_status: str) -> dict | None:
    grant = context.get("tool_request")
    if not isinstance(grant, dict) or grant.get("name") not in ("create_proposal",):
        return None
    receipt = {key: grant.get(key) for key in ("name", "task_id", "chapter_id", "target_revision")}
    result = context.get("tool_result")
    receipt["status"] = "requested" if run_status in ("queued", "running") else "not_executed"
    if run_status == "completed" and isinstance(result, dict):
        if result.get("status") in ("declined", "conflict", "unchanged"):
            receipt["status"] = result["status"]
        elif result.get("status") == "created" and isinstance(result.get("proposal_id"), str):
            receipt.update(status="created", proposal_id=result["proposal_id"])
    return receipt


def bind_tool(session, run: dict, request: RunToolRequest, available_provider_ids, workspace_key: bool) -> ToolPermit:
    policy = TOOLS[request.name]
    matches = [task for task in run["tasks"] if task["role"] == policy.role
               and task.get("agent_profile", {}).get("id") == request.profile_id]
    if len(matches) != 1 or run["mode"] != "model" or run["is_proposal_review"] or run.get("character_id") is not None:
        raise HTTPException(403, "只有本次模型协作中的指定 writer 任务可以提交正文提案。")
    task = matches[0]
    profile = task["_agent_profile_config"]
    provider = profile.get("provider")
    if not (provider["id"] in available_provider_ids if provider else workspace_key):
        raise HTTPException(403, "提交提案的档案需要可用的模型密钥。")
    if not policy.required.issubset(profile_capabilities(profile)):
        raise HTTPException(403, "请先授权该档案读取章节并创建待审提案。")
    if not any(source["type"] == "chapter" and source["id"] == request.chapter_id for source in run["_context_payload"]):
        raise HTTPException(403, "提案目标必须是本轮已选入参考资料的章节。")
    permit = ToolPermit(run["id"], run["novel_id"], task["id"], request, _scope(run))
    try:
        check_tool(session, run | {"_tool_request": permit.metadata()}, permit)
    except ValueError as error:
        raise HTTPException(409, "档案、团队或目标章节已变化，请刷新后重新确认提案范围。") from error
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
            or not policy.required.issubset(profile_capabilities(profile))):
        raise ValueError("工具所属档案已变化。")
    chapter = session.get(Chapter, request.chapter_id)
    if (chapter is None or chapter.novel_id != permit.novel_id or chapter.revision != request.target_revision
            or not any(source["type"] == "chapter" and source["id"] == chapter.id
                       and source["content"]["content"] == chapter.content for source in run["_context_payload"])):
        raise ValueError("提案目标已变化。")


def _unique_object(pairs: list[tuple[str, object]]) -> dict:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("工具回复包含重复字段。")
    return result


def parse_tool_reply(permit: ToolPermit, output: str) -> ProposalReply | DeclinedReply:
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
    return ProposalReply.model_validate(data)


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
        chapter = work.session.get(Chapter, request.chapter_id)
        if chapter.content == reply.suggested_content:
            result = {"status": "unchanged"}
        else:
            payload = ProposalCreate(
                task_id=permit.task_id, target_revision=request.target_revision, title=reply.title,
                reason=reply.reason, suggested_content=reply.suggested_content,
                evidence=[ProposalEvidence(source_type="chapter", source_id=chapter.id, label="目标章节"),
                          ProposalEvidence(source_type="task", source_id=permit.task_id, label="写作任务产物")],
            )
            try:
                with work.session.begin_nested():
                    proposal = work.proposals.create(run.novel_id, chapter.id, payload)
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
