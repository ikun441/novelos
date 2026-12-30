import asyncio
import os
import re
import uuid
from contextlib import asynccontextmanager, contextmanager
from datetime import datetime, timedelta, timezone

import httpx
from fastapi import HTTPException, Query

from backend import __version__
from backend.seed import NOTES, NOVELS
from backend.app.core.auth.access import WorkspaceAccess
from backend.app.core.auth.openapi import WorkspaceAPI
from backend.app.core.auth.storage import workspace_database
from backend.app.core.database import database_connection, upgrade_database
from backend.app.core.secrets import LocalSecretStore
from backend.app.core.unit_of_work import UnitOfWork
from backend.app.api.backups import backups_router
from backend.app.core.errors import install_error_handlers
from backend.app.core.request_limits import RequestSizeLimit
from backend.app.api.audit import audit_router
from backend.app.api.proposals import proposals_router
from backend.app.api.agents import agent_profiles_router
from backend.app.api.agent_teams import agent_teams_router
from backend.app.api.providers import agent_providers_router
from backend.app.services.agent_runtime import execute_run
from backend.app.services.run_context import run_context_options
from backend.app.services.proposal_reanalysis import link_resumed_review
from backend.app.services.model_provider import generate_text
from backend.app.services.model_destination import workspace_destination
from backend.app.api.writing import writing_router
from backend.app.schemas.writing import (
    CharacterAnalysisRequest,
    ChapterCreate,
    NoteCreate,
    RunContextSelection,
    RunResume,
    SettingsPatch,
    RunCreate,
)
from backend.app.api.profile import profile_router
from backend.app.api.workflows import workflows_router
from backend.app.api.blueprints import blueprints_router
from backend.app.api.insights import insights_router
from backend.app.api.research import research_router
from backend.app.api.knowledge import knowledge_router
from backend.app.api.decisions import decisions_router
from backend.app.api.volumes import volumes_router
from backend.app.api.reports import reports_router
from backend.app.api.branches import branches_router
from backend.app.services.report_runtime import execute_report
from backend.app.services.blueprint_runtime import execute_blueprint
from backend.app.services.workflow_runtime import execute_workflow
from backend.app.workers.workflow_queue import WorkflowQueue
from backend.app.api.characters import characters_router
from backend.app.api.maps import maps_router
from backend.app.api.timelines import timelines_router
from backend.app.api.foreshadowing import foreshadowing_router
from backend.app.api.plot import plot_router
from backend.app.repositories.writing import record_values

DATABASE = workspace_database()
WORKERS: set[asyncio.Task] = set()
REPORT_WORKERS: dict[str, asyncio.Task] = {}
SECRET_STORE = LocalSecretStore()
ROLES = {
    "planner": {"name": "故事架构师", "job": "负责故事结构、冲突设计和章节大纲。输出具体可执行的大纲。"},
    "world": {"name": "世界观守护者", "job": "核对人物、地点和世界规则，指出矛盾并提供修正建议。"},
    "writer": {"name": "文字创作者", "job": "根据大纲和设定创作小说正文，保持原文的人称、语言风格和人物性格。只输出正文。"},
    "editor": {"name": "文学审校师", "job": "审校节奏、人物动机、重复表达和逻辑衔接，提供具体修改建议。"},
}


def now():
    return datetime.now(timezone.utc).isoformat()


def identifier(prefix):
    return f"{prefix}-{uuid.uuid4().hex[:12]}"


def words(content):
    return len(re.findall(r"[\u3400-\u9fff]|[A-Za-z0-9]+(?:['’-][A-Za-z0-9]+)*", content))


@contextmanager
def database():
    with database_connection(DATABASE) as connection:
        yield connection


def initialize():
    DATABASE.parent.mkdir(parents=True, exist_ok=True)
    upgrade_database(DATABASE)
    with unit_of_work() as work:
        work.session.connection().exec_driver_sql("BEGIN IMMEDIATE")
        work.workflows.interrupt_stale_runs()
        work.blueprints.interrupt_stale_runs()
        work.reports.interrupt_stale_runs()
        work.agents.reconcile_memory_recipients()
    with database() as connection:
        legacy_key = connection.execute("SELECT value FROM settings WHERE key='api_key'").fetchone()
        if legacy_key and legacy_key[0]:
            if not SECRET_STORE.get():
                SECRET_STORE.set(legacy_key[0])
            connection.execute("DELETE FROM settings WHERE key='api_key'")
    with database() as connection:
        connection.execute("PRAGMA journal_mode = WAL")
        connection.execute("UPDATE runs SET status='interrupted', updated_at=? WHERE status IN ('running','queued')", (now(),))
        connection.execute("UPDATE tasks SET status='interrupted', error='服务中断，请查看协作记录中的续跑选项；不满足条件时请重新创建任务。', finished_at=? WHERE status IN ('running','queued')", (now(),))
        if not connection.execute("SELECT count(*) FROM novels").fetchone()[0]:
            for index, novel in enumerate(NOVELS):
                stamp = (datetime.now(timezone.utc) - timedelta(days=index)).isoformat()
                connection.execute("INSERT INTO novels (id,title,subtitle,description,genre,cover,target,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?)", (novel["id"], novel["title"], novel["subtitle"], novel["description"], novel["genre"], novel["cover"], novel["target"], stamp, stamp))
                for position, (title, status, content) in enumerate(novel["chapters"]):
                    chapter_id = f"{novel['id']}-chapter-{position}"
                    connection.execute("INSERT INTO chapters (id,novel_id,title,status,content,position,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?)", (chapter_id, novel["id"], title, status, content, position, stamp, stamp))
                    connection.execute("INSERT INTO chapter_versions (id,chapter_id,revision,title,content,status,source,summary,created_at) VALUES (?,?,?,?,?,?,?,?,?)", (identifier("chapter-version"), chapter_id, 1, title, content, status, "system", "初始化章节", stamp))
                for name, kind, content in novel["entities"]:
                    connection.execute(
                        "INSERT INTO entities (id,novel_id,name,kind,content,created_at) VALUES (?,?,?,?,?,?)",
                        (identifier("entity"), novel["id"], name, kind, content, stamp),
                    )
            for title, content, tag, novel_id, color in NOTES:
                connection.execute("INSERT INTO notes VALUES (?,?,?,?,?,?,?)", (identifier("note"), novel_id, title, content, tag, color, now()))
            if not connection.execute("SELECT 1 FROM settings WHERE key='daily_goal'").fetchone():
                connection.execute("INSERT INTO settings VALUES ('daily_goal', '1500')")


def schedule_report(report_id):
    worker = asyncio.create_task(execute_report(report_id, unit_of_work, settings_data, SECRET_STORE, generate_text))
    REPORT_WORKERS[report_id] = worker
    WORKERS.add(worker)
    worker.add_done_callback(WORKERS.discard)
    worker.add_done_callback(lambda _: REPORT_WORKERS.pop(report_id, None))


def cancel_report(report_id):
    worker = REPORT_WORKERS.get(report_id)
    if worker is not None:
        worker.cancel()


def schedule_blueprint(run_id):
    worker = asyncio.create_task(execute_blueprint(run_id, unit_of_work, settings_data, SECRET_STORE, generate_text))
    WORKERS.add(worker)
    worker.add_done_callback(WORKERS.discard)


def schedule_workflow(run_id):
    queue = getattr(app.state, "workflow_queue", None)
    if queue is not None:
        queue.notify()


@asynccontextmanager
async def lifespan(app):
    initialize()
    queue = WorkflowQueue(
        unit_of_work, lambda run_id: execute_workflow(run_id, unit_of_work, settings_data, SECRET_STORE, generate_text),
    )
    app.state.workflow_queue = queue
    queue.start()
    try:
        yield
    finally:
        app.state.workflow_queue = None
        workers = tuple(WORKERS)
        for task in workers:
            task.cancel()
        await queue.close()
        if workers:
            await asyncio.gather(*workers, return_exceptions=True)


app = WorkspaceAPI(title="NovelOS API", version=__version__, lifespan=lifespan)
app.include_router(profile_router(lambda: unit_of_work()))
app.include_router(characters_router(lambda: unit_of_work()))
app.include_router(maps_router(lambda: unit_of_work()))
app.include_router(timelines_router(lambda: unit_of_work()))
app.include_router(foreshadowing_router(lambda: unit_of_work()))
app.include_router(plot_router(lambda: unit_of_work()))
app.include_router(audit_router(lambda: unit_of_work()))
app.include_router(agent_profiles_router(lambda: unit_of_work()))
app.include_router(agent_teams_router(lambda: unit_of_work()))
app.include_router(agent_providers_router(lambda: unit_of_work(), SECRET_STORE, generate_text))
app.include_router(backups_router(lambda: database()))
install_error_handlers(app)
app.add_middleware(RequestSizeLimit)
app.add_middleware(WorkspaceAccess, database=lambda: DATABASE)


def settings_data(values):
    return {
        "api_key": SECRET_STORE.get(),
        **workspace_destination(values),
        "streaming": values.get("streaming", "true").lower() == "true",
        "daily_goal": int(values.get("daily_goal", 1500)),
    }


@app.get("/api/openapi.json", include_in_schema=False)
def workspace_openapi():
    return app.openapi()


@app.get("/api/health")
def health():
    return {"status": "ok", "version": __version__}


@app.get("/api/bootstrap")
def bootstrap(utc_offset: int = Query(default=480, ge=-720, le=840)):
    today = (datetime.now(timezone.utc) + timedelta(minutes=utc_offset)).date()
    with unit_of_work() as work:
        novels = [work.novels.view(novel) for novel in work.novels.list()]
        settings = settings_data(work.settings.values())
        return {
            "profile": work.profile.get(),
            "novels": novels,
            "notes": [record_values(note) for note in work.notes.list()],
            "runs": work.runs.recent(),
            "stats": work.statistics.summary(today, settings["daily_goal"], novels),
            "settings": public_settings(settings),
        }


def public_settings(settings):
    return {key: settings[key] for key in ("base_url", "model", "api_format", "streaming", "daily_goal")} | {
        "has_key": bool(settings["api_key"])
    }


def task_is_eligible(task, workspace_has_key, capability):
    profile = task.get("_agent_profile_config")
    if profile is None:
        return capability == "read_images" and workspace_has_key
    if capability not in profile.get("capabilities", []):
        return False
    provider = profile.get("provider")
    if provider:
        return SECRET_STORE.has_for_reference(provider["secret_ref"])
    return workspace_has_key


@app.put("/api/settings")
def update_settings(payload: SettingsPatch):
    if payload.api_key and not os.getenv("OPENAI_API_KEY"):
        SECRET_STORE.set(payload.api_key)
    changes = {
        key: str(value).rstrip("/") if key == "base_url" else str(value)
        for key, value in payload.model_dump(exclude_none=True).items() if key != "api_key"
    }
    with unit_of_work() as work:
        work.settings.save(changes)
        work.audit.record("settings.updated", "settings", "model", {"fields": sorted(changes)})
        return public_settings(settings_data(work.settings.values()))


@app.post("/api/settings/test")
async def test_connection():
    with unit_of_work() as work:
        settings = settings_data(work.settings.values())
    if not settings["api_key"]:
        raise HTTPException(400, "请先保存 API Key。当前使用本地分析模式。")
    try:
        async with httpx.AsyncClient(timeout=25) as client:
            output = await generate_text(
                client,
                settings,
                "Respond with a concise connection confirmation.",
                "Reply with OK.",
                24,
            )
            if not output:
                raise ValueError("empty completion")
        return {"ok": True, "message": "模型连接成功，可以开始协作。"}
    except httpx.HTTPStatusError as error:
        raise HTTPException(502, f"模型服务返回 HTTP {error.response.status_code}，请检查地址、模型和密钥。") from error
    except (httpx.HTTPError, ValueError) as error:
        raise HTTPException(502, "无法连接模型服务，请检查地址与网络。") from error


def local_analysis(role, novel, chapters, entities, prompt, character_domains=None):
    content = "\n\n".join(chapter["content"] for chapter in chapters)
    paragraphs = [paragraph for paragraph in re.split(r"\n\s*\n", content) if paragraph.strip()]
    sentences = [sentence.strip() for sentence in re.split(r"[。！？!?]", content) if sentence.strip()]
    if role == "editor" and prompt.startswith("【人物状态建议】"):
        return ("## 动态状态建议\n\n"
                "当前为本地分析模式，系统不会根据剧情内容臆造人物状态变化。连接已配置的模型后，"
                "可生成带剧情依据的结构化建议，供作者确认或忽略。")
    if role == "editor" and prompt.startswith("【人物分析】"):
        character = next((entity for entity in entities if entity.get("kind") == "角色"), None)
        if character is None:
            return "## 人物分析报告\n\n未在所选上下文中找到人物档案，请重新生成。"
        profile = character.get("character_profile") or {}
        jung = character.get("jung") or {}
        ocean = character.get("ocean") or {}
        profile_fields = [
            ("身份", profile.get("identity") or profile.get("role")), ("外貌", profile.get("appearance")),
            ("出身", profile.get("origin")), ("成长经历", profile.get("growth")),
            ("核心目标", profile.get("core_goal") or profile.get("external_goal")), ("核心欲望", profile.get("core_desire")),
            ("恐惧", profile.get("fear")), ("人物弧光", profile.get("arc")),
            ("结局", profile.get("ending")),
        ]
        completed_fields = [name for name, value in profile_fields if value]
        missing_fields = [name for name, value in profile_fields if not value]
        functions = jung.get("functions", {})
        recorded_functions = [
            f"{key} {entry.get('strength')}/100"
            for key, entry in functions.items()
            if isinstance(entry, dict) and entry.get("strength") is not None
        ]
        trait_names = {
            "openness": "开放性", "conscientiousness": "尽责性",
            "extraversion": "外向性", "agreeableness": "宜人性",
            "neuroticism": "情绪敏感性",
        }
        recorded_traits = [
            f"{trait_names[key]} {value.get('score')}/100"
            for key, value in ocean.items()
            if key in trait_names and isinstance(value, dict) and value.get("score") is not None
        ]
        domain = (character_domains or [{}])[0]
        state = domain.get("current_state") or {}
        return "\n".join([
            f"## {character['name']} · 人物结构报告",
            "",
            "### 已记录资料",
            f"- 档案字段：已填写 {len(completed_fields)}/{len(profile_fields)} 项（{', '.join(completed_fields) or '暂无'}）",
            f"- 荣格八维：{', '.join(recorded_functions) or '尚无强度记录'}",
            f"- OCEAN：{', '.join(recorded_traits) or '尚无维度记录'}",
            f"- 动态记录：认知 {len(domain.get('knowledge_boundary', []))} 项，出场/剧情节点 {len(domain.get('appearances_and_story_nodes', []))} 项，关系 {len(domain.get('relationships', []))} 条",
            "",
            "### 当前状态",
            f"- 故事时间：{state.get('story_time') or '未记录'}",
            f"- 当前行动：{state.get('action') or '未记录'}",
            f"- 当前目标：{state.get('goal') or '未记录'}",
            f"- 心理状态：{state.get('mental_state') or '未记录'}",
            "",
            "### 建议补充",
            "- " + ("、".join(missing_fields) if missing_fields else "基础档案字段已覆盖；可补充更多具体情节证据。"),
            "",
            "本地模式只核对已保存字段和动态记录，不进行语义推断，也不会修改人物数据。连接模型后可生成基于材料的深入分析。",
        ])
    if role == "planner":
        titles = "\n".join(f"{index+1}. {chapter['title']}（{chapter['status']}，{words(chapter['content'])} 字）" for index, chapter in enumerate(chapters))
        project = (f"《{novel['title']}》· {novel['genre']}\n{novel['description']}\n\n"
                   if novel.get("title") else "")
        return f"## 现有故事结构\n\n{project}{titles}\n\n## 本次创作目标\n\n{prompt}\n\n## 待展开的大纲\n\n1. 承接上一章的最后一个动作，明确本章主角想得到什么。\n2. 用已建立的世界规则制造一个阻碍，给主角一个有代价的选择。\n3. 让选择改变人物关系，并留下一条可以在后文回收的线索。\n\n以上为基于现有材料整理的本地结构模板；连接模型后可生成针对剧情的大纲。"
    if role == "world":
        lines = []
        for entity in entities:
            mentions = content.count(entity["name"])
            lines.append(f"### {entity['name']} · {entity['kind']}\n{entity['content']}\n正文中出现 {mentions} 次。")
        return "## 设定核对清单\n\n" + ("\n\n".join(lines) if lines else "尚未添加世界观资料，请先建立人物与规则。") + "\n\n本地模式统计精确名称的出现次数。跨章节的语义一致性需连接模型后检查。"
    if role == "writer":
        last = next((chapter for chapter in chapters if chapter["status"] == "写作中"), chapters[-1] if chapters else None)
        excerpt = last["content"][-350:] if last else "尚无正文"
        return f"## 创作接续卡\n\n创作要求：{prompt}\n\n### 从这里接续\n\n{excerpt}\n\n### 下笔之前\n\n- 此刻的视角人物是谁？\n- 用一个感官细节建立场景。\n- 写出一个动作，让人物主动推进情节。\n- 用对话或选择留下悬念。\n\n本地模式提供创作辅助卡，不生成或冒充模型正文。前往设置连接 OpenAI 兼容模型后，文字创作者将输出可采用的新章节。"
    long_sentences = [sentence for sentence in sentences if words(sentence) > 60]
    counts: dict[str, int] = {}
    for sentence in sentences:
        if len(sentence) > 8:
            counts[sentence] = counts.get(sentence, 0) + 1
    repeats = [sentence for sentence, count in counts.items() if count > 1]
    return f"## 文稿体检\n\n- 正文总字数：{words(content):,}\n- 自然段：{len(paragraphs)}\n- 句子：{len(sentences)}\n- 超过 60 字的长句：{len(long_sentences)}\n- 完全重复的长句：{len(repeats)}\n\n### 建议复查\n\n" + ("\n".join(f"- {sentence[:100]}" for sentence in long_sentences[:5]) or "未发现过长句子，当前段落较为轻盈。") + "\n\n本地体检使用实际文本统计。文学风格与情节逻辑的深入审校需连接模型。"


def schedule_run(run_id, images=None, *, task_memory=None, tool_permit=None):
    worker = asyncio.create_task(execute_run(
        run_id, unit_of_work, settings_data, ROLES, local_analysis, generate_text,
        images=images, secret_store=SECRET_STORE, task_memory=task_memory, tool_permit=tool_permit,
    ))
    WORKERS.add(worker)
    worker.add_done_callback(WORKERS.discard)


@app.post("/api/runs", status_code=201)
async def create_run(payload: RunCreate):
    with unit_of_work() as work:
        settings = settings_data(work.settings.values())
        workspace_has_key = bool(settings["api_key"])
        selected_profile_ids = set(payload.agent_profile_ids.values())
        if payload.team_id:
            team = work.agent_teams.get(payload.team_id, payload.novel_id)
            team_profile_ids = {member.profile_id for member in team.members}
            selected_profile_ids.update(team_profile_ids)
        available_provider_ids = {
            provider_id for provider_id in set(work.agents.provider_ids(selected_profile_ids))
            if SECRET_STORE.has_for_reference(f"agent-provider-{provider_id}")
        }
        if payload.team_id:
            team_profiles = {
                profile["id"]: profile for profile in work.agents.list(payload.novel_id)
                if profile["id"] in team_profile_ids
            }
            for profile_id in team_profile_ids:
                profile = team_profiles.get(profile_id)
                has_member_key = (
                    profile["provider_id"] in available_provider_ids
                    if profile and profile["provider_id"] else workspace_has_key
                )
                if not has_member_key:
                    raise HTTPException(400, "团队中的每位 Agent 都需要可用的模型密钥，请先配置工作区密钥或各自的 Provider。")
        mode = "model" if workspace_has_key or available_provider_ids else "local"
        if payload.images and mode != "model":
            raise HTTPException(400, "发送图片需要先在设置中配置模型服务。")
        if (payload.agent_profile_ids or payload.team_id) and mode != "model":
            raise HTTPException(400, "使用 Agent 档案或团队运行前，请先在设置中配置并测试模型服务。")
        result, task_memory, tool_permit = work.runs.enqueue(payload, mode, settings, available_provider_ids=available_provider_ids)
        if payload.images or payload.context.decision_ids:
            tasks = work.runs.view(result["id"], include_context_payload=True)["tasks"]
            if payload.images and not any(task_is_eligible(task, workspace_has_key, "read_images") for task in tasks):
                raise HTTPException(403, "图片未发送：没有同时配置可用模型密钥且获准读取图片的参与角色。")
            if payload.context.decision_ids and not any(task_is_eligible(task, workspace_has_key, "read_decisions") for task in tasks):
                raise HTTPException(403, "未发送决策：没有同时配置可用模型密钥且获准读取创作决策的参与角色。")
    attachments = [image.data_url for image in payload.images]
    if tool_permit:
        schedule_run(result["id"], attachments, task_memory=task_memory, tool_permit=tool_permit)
    elif task_memory:
        schedule_run(result["id"], attachments, task_memory=task_memory)
    else:
        schedule_run(result["id"], attachments)
    return result


@app.post("/api/runs/{run_id}/resume", status_code=202)
async def resume_run(run_id: str, payload: RunResume):
    with unit_of_work() as work:
        resumed = work.runs.resume(run_id, payload.novel_id)
        if resumed["is_proposal_review"]:
            link_resumed_review(work, run_id, resumed)
        if resumed["mode"] == "model":
            settings = settings_data(work.settings.values())
            tasks = work.runs.view(resumed["id"], include_context_payload=True)["tasks"]
            for task in tasks:
                if task["status"] != "queued":
                    continue
                profile = task.get("_agent_profile_config") or {}
                provider = profile.get("provider")
                has_key = (
                    SECRET_STORE.has_for_reference(provider["secret_ref"])
                    if provider else bool(settings["api_key"])
                )
                if not has_key:
                    raise HTTPException(409, "剩余任务的模型密钥不可用，请先配置密钥后再恢复。")
    schedule_run(resumed["id"])
    return resumed


@app.post("/api/characters/{character_id}/analysis", status_code=201)
async def create_character_analysis(character_id: str, payload: CharacterAnalysisRequest):
    focus_labels = {
        "all": "完整档案、荣格八维、大五人格、动态心理、人物关系、认知边界与出场记录",
        "profile": "人物身份、动机、冲突、能力、弱点与人物弧光",
        "psychology": "荣格八维、大五人格观察、短期心理状态及其情节证据",
        "continuity": "人物当前剧情状态、已知与未知信息、关系认知和出场连续性",
        "state_suggestion": "基于当前文本提出可由作者确认的人物动态状态变化建议",
    }
    prompt_header = "【人物状态建议】" if payload.focus == "state_suggestion" else "【人物分析】"
    prompt = (
        f"{prompt_header}\n"
        f"分析范围：{focus_labels[payload.focus]}。\n"
        "请只依据所选作品中已保存的人物档案、心理模型、动态状态、认知、关系、出场与历史记录。"
        "用简体中文输出结构化报告，分别标明直接证据、合理推测和资料缺口；指出人物动机或状态的潜在矛盾，"
        "给出可供作者审阅的补充问题。荣格八维和 OCEAN 数值仅为创作观察，不得描述为客观心理测量。"
        "不要直接修改、创建或删除任何正式人物数据。"
    )
    with unit_of_work() as work:
        character = work.characters.get_character(character_id)
        if payload.focus == "state_suggestion":
            current_revision = work.characters.state(character_id)["revision"]
            prompt += (
                "\n\n仅在材料明确支持变化时，才在报告末尾输出一个 novelo-state-proposal 代码块。"
                "代码块内容必须为 JSON：包含 base_revision、changes、reason、evidence。base_revision 必须等于 "
                f"{current_revision}。changes 只能包含 location_entity_id、story_time、trigger_chapter_id、"
                "faction_entity_id、action、goal、mental_state、recent_event_entity_id、"
                "next_appearance_chapter_id、variables；只写确有变化的字段。引用地点/阵营/事件/章节时，"
                "只能使用当前作品上下文中已有的 ID。variables 项必须包含 key、label、value_type、value。"
                "reason 与 evidence 必须说明状态变化的因果和具体文本依据。证据不足时明确说明，且不要输出代码块。"
            )
        mode = "model" if settings_data(work.settings.values())["api_key"] else "local"
        result = work.runs.create(RunCreate(
            novel_id=character.novel_id,
            character_id=character.id,
            prompt=prompt,
            roles=["editor"],
            context=RunContextSelection(mode="selected", entity_ids=[character.id]),
        ), mode, settings_data(work.settings.values()))
    schedule_run(result["id"])
    return result


@app.get("/api/novels/{novel_id}/context-options")
def get_run_context_options(novel_id: str):
    with unit_of_work() as work:
        work.session.connection().exec_driver_sql("BEGIN")
        work.novels.get(novel_id)
        return run_context_options(work.session, novel_id)


@app.post("/api/novels/{novel_id}/context-preview")
def preview_run_context(novel_id: str, selection: RunContextSelection, character_id: str | None = None):
    with unit_of_work() as work:
        work.session.connection().exec_driver_sql("BEGIN")
        result = work.novels.context_preview(novel_id, selection, character_id=character_id)
        result.pop("included", None)
        return result


@app.get("/api/runs/{run_id}")
def get_run(run_id: str):
    with unit_of_work() as work:
        return work.runs.view(run_id)


@app.post("/api/runs/{run_id}/cancel")
def cancel_run(run_id: str):
    with unit_of_work() as work:
        return work.runs.cancel(run_id)


@app.post("/api/runs/{run_id}/apply", status_code=201)
def apply_run(run_id: str):
    with unit_of_work() as work:
        run = work.runs.claim_apply(run_id)
        writer = next((task for task in run["tasks"] if task["role"] == "writer"
                       and task["status"] == "completed" and task["output"]), None)
        if run["mode"] == "model" and writer:
            chapter = work.chapters.create(run["novel_id"], ChapterCreate(
                title=f"协作草稿 · {run['prompt'][:30]}", content=writer["output"],
                source="agent", summary="保存已审阅的 Agent 协作成果",
            ))
            result = {"kind": "chapter", "id": chapter.id}
        else:
            content = "\n\n---\n\n".join(
                (task.get("agent_profile", {}).get("name") or ROLES[task["role"]]["name"])
                + "\n\n" + task["output"]
                for task in run["tasks"]
                if task["status"] == "completed" and task["output"]
            )
            if len(content) > 20000:
                raise HTTPException(409, "协作记录超过灵感字数上限，请从任务详情分别复制保存；原始产物已保留。")
            note = work.notes.create(NoteCreate(
                novel_id=run["novel_id"], title="协作记录 · " + run["prompt"][:45],
                content=content, tag="协作", color="violet",
            ))
            result = {"kind": "note", "id": note.id}
        work.audit.record("run.applied", "run", run_id, result)
        return result


def unit_of_work():
    return UnitOfWork(DATABASE, now, identifier, words)


app.include_router(writing_router(unit_of_work, settings_data, generate_text))
app.include_router(proposals_router(unit_of_work, settings_data, SECRET_STORE, schedule_run))
app.include_router(workflows_router(unit_of_work, settings_data, SECRET_STORE, schedule_workflow))
app.include_router(blueprints_router(unit_of_work, settings_data, SECRET_STORE, schedule_blueprint))
app.include_router(insights_router(unit_of_work))
app.include_router(research_router(unit_of_work))
app.include_router(knowledge_router(unit_of_work))
app.include_router(decisions_router(unit_of_work))
app.include_router(volumes_router(unit_of_work))
app.include_router(branches_router(unit_of_work))
app.include_router(reports_router(unit_of_work, settings_data, SECRET_STORE, schedule_report, cancel_report))
