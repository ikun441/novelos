import asyncio
import os
import re
import uuid
from contextlib import asynccontextmanager, contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
from fastapi import FastAPI, HTTPException, Query

from backend import __version__
from backend.seed import NOTES, NOVELS
from backend.app.core.database import database_connection, upgrade_database
from backend.app.core.secrets import LocalSecretStore
from backend.app.core.unit_of_work import UnitOfWork
from backend.app.api.backups import backups_router
from backend.app.core.errors import install_error_handlers
from backend.app.core.request_limits import RequestSizeLimit
from backend.app.api.audit import audit_router
from backend.app.services.agent_runtime import execute_run
from backend.app.services.model_provider import generate_text
from backend.app.api.writing import writing_router
from backend.app.schemas.writing import SettingsPatch, RunCreate
from backend.app.api.profile import profile_router
from backend.app.services.profile import read_profile

DATABASE = Path(os.environ.get("NOVELOS_DATABASE", str(Path(__file__).parent / "data" / "novelos.sqlite3")))
WORKERS: set[asyncio.Task] = set()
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
    with database() as connection:
        legacy_key = connection.execute("SELECT value FROM settings WHERE key='api_key'").fetchone()
        if legacy_key and legacy_key[0]:
            if not SECRET_STORE.get():
                SECRET_STORE.set(legacy_key[0])
            connection.execute("DELETE FROM settings WHERE key='api_key'")
    with database() as connection:
        connection.execute("PRAGMA journal_mode = WAL")
        connection.execute("UPDATE runs SET status='interrupted', updated_at=? WHERE status IN ('running','queued')", (now(),))
        connection.execute("UPDATE tasks SET status='interrupted', error='服务重新启动，请重新创建任务。' WHERE status IN ('running','queued')")
        if not connection.execute("SELECT count(*) FROM novels").fetchone()[0]:
            for index, novel in enumerate(NOVELS):
                stamp = (datetime.now(timezone.utc) - timedelta(days=index)).isoformat()
                connection.execute("INSERT INTO novels (id,title,subtitle,description,genre,cover,target,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?)", (novel["id"], novel["title"], novel["subtitle"], novel["description"], novel["genre"], novel["cover"], novel["target"], stamp, stamp))
                for position, (title, status, content) in enumerate(novel["chapters"]):
                    connection.execute("INSERT INTO chapters (id,novel_id,title,status,content,position,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?)", (f"{novel['id']}-chapter-{position}", novel["id"], title, status, content, position, stamp, stamp))
                for name, kind, content in novel["entities"]:
                    connection.execute(
                        "INSERT INTO entities (id,novel_id,name,kind,content,created_at) VALUES (?,?,?,?,?,?)",
                        (identifier("entity"), novel["id"], name, kind, content, stamp),
                    )
            for title, content, tag, novel_id, color in NOTES:
                connection.execute("INSERT INTO notes VALUES (?,?,?,?,?,?,?)", (identifier("note"), novel_id, title, content, tag, color, now()))
            if not connection.execute("SELECT 1 FROM settings WHERE key='daily_goal'").fetchone():
                connection.execute("INSERT INTO settings VALUES ('daily_goal', '1500')")


@asynccontextmanager
async def lifespan(app):
    initialize()
    yield
    for task in WORKERS:
        task.cancel()
    if WORKERS:
        await asyncio.gather(*WORKERS, return_exceptions=True)


app = FastAPI(title="NovelOS API", version=__version__, lifespan=lifespan)
app.include_router(profile_router(lambda: database()))
app.include_router(audit_router(lambda: database()))
app.include_router(backups_router(lambda: database()))
install_error_handlers(app)
app.add_middleware(RequestSizeLimit)


def require(connection, table, item_id):
    row = connection.execute(f"SELECT * FROM {table} WHERE id=?", (item_id,)).fetchone()
    if not row:
        raise HTTPException(404, "内容不存在，或已被删除。")
    return dict(row)


def config(connection):
    values = {row["key"]: row["value"] for row in connection.execute("SELECT * FROM settings")}
    return {
        "api_key": SECRET_STORE.get(),
        "base_url": os.getenv("OPENAI_BASE_URL") or values.get("base_url", "https://openminds.one/v1"),
        "model": os.getenv("OPENAI_MODEL") or values.get("model", "gpt-6.1-sol"),
        "api_format": os.getenv("OPENAI_API_FORMAT") or values.get("api_format", "responses"),
        "streaming": values.get("streaming", "true").lower() == "true",
        "daily_goal": int(values.get("daily_goal", 1500)),
    }


def novel_data(connection, novel):
    result = dict(novel)
    result.pop("project_type_id", None)
    result.pop("custom_fields", None)
    chapters = [dict(row) for row in connection.execute("SELECT * FROM chapters WHERE novel_id=? ORDER BY position", (result["id"],))]
    result["word_count"] = sum(words(chapter["content"]) for chapter in chapters)
    result["chapter_count"] = len(chapters)
    result["completed_chapters"] = sum(chapter["status"] == "已完成" for chapter in chapters)
    result["last_chapter_id"] = next((chapter["id"] for chapter in chapters if chapter["status"] == "写作中"), chapters[0]["id"] if chapters else None)
    return result


@app.get("/api/health")
def health():
    return {"status": "ok", "version": __version__}


@app.get("/api/bootstrap")
def bootstrap(utc_offset: int = Query(default=480, ge=-720, le=840)):
    today = (datetime.now(timezone.utc) + timedelta(minutes=utc_offset)).date()
    with database() as connection:
        novels = [novel_data(connection, row) for row in connection.execute("SELECT * FROM novels ORDER BY updated_at DESC")]
        settings = config(connection)
        history = {row["day"]: row["count"] for row in connection.execute("SELECT * FROM writing_log")}
        week = [{"day": (today - timedelta(days=6-index)).isoformat(), "count": history.get((today - timedelta(days=6-index)).isoformat(), 0)} for index in range(7)]
        streak = 0
        cursor = today if history.get(today.isoformat(), 0) else today - timedelta(days=1)
        while history.get(cursor.isoformat(), 0) > 0:
            streak += 1
            cursor -= timedelta(days=1)
        completed = connection.execute("SELECT COUNT(*) FROM chapters WHERE status='已完成' AND updated_at>=?", ((today - timedelta(days=6)).isoformat(),)).fetchone()[0]
        return {"profile": read_profile(connection), "novels": novels, "notes": [dict(row) for row in connection.execute("SELECT * FROM notes ORDER BY created_at DESC")], "runs": [run_data(connection, row) for row in connection.execute("SELECT * FROM runs ORDER BY created_at DESC LIMIT 30")], "stats": {"today": history.get(today.isoformat(), 0), "goal": settings["daily_goal"], "week": week, "streak": streak, "completed_week": completed, "total_words": sum(novel["word_count"] for novel in novels), "total_chapters": sum(novel["chapter_count"] for novel in novels)}, "settings": {"base_url": settings["base_url"], "model": settings["model"], "api_format": settings["api_format"], "streaming": settings["streaming"], "has_key": bool(settings["api_key"]), "daily_goal": settings["daily_goal"]}}


@app.put("/api/settings")
def update_settings(payload: SettingsPatch):
    with database() as connection:
        if payload.api_key and not os.getenv("OPENAI_API_KEY"):
            SECRET_STORE.set(payload.api_key)
        for key, value in payload.model_dump(exclude_none=True).items():
            if key == "api_key" and not value:
                continue
            if key == "api_key":
                continue
            stored_value = str(value).rstrip("/") if key == "base_url" else str(value)
            connection.execute("INSERT INTO settings VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, stored_value))
        settings = config(connection)
        return {"has_key": bool(settings["api_key"]), "model": settings["model"], "daily_goal": settings["daily_goal"], "base_url": settings["base_url"], "api_format": settings["api_format"], "streaming": settings["streaming"]}


@app.post("/api/settings/test")
async def test_connection():
    with database() as connection:
        settings = config(connection)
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


def run_data(connection, row):
    result = dict(row)
    result["tasks"] = [dict(task) for task in connection.execute("SELECT * FROM tasks WHERE run_id=? ORDER BY position", (result["id"],))]
    return result


def local_analysis(role, novel, chapters, entities, prompt):
    content = "\n\n".join(chapter["content"] for chapter in chapters)
    paragraphs = [paragraph for paragraph in re.split(r"\n\s*\n", content) if paragraph.strip()]
    sentences = [sentence.strip() for sentence in re.split(r"[。！？!?]", content) if sentence.strip()]
    if role == "planner":
        titles = "\n".join(f"{index+1}. {chapter['title']}（{chapter['status']}，{words(chapter['content'])} 字）" for index, chapter in enumerate(chapters))
        return f"## 现有故事结构\n\n《{novel['title']}》· {novel['genre']}\n{novel['description']}\n\n{titles}\n\n## 本次创作目标\n\n{prompt}\n\n## 待展开的大纲\n\n1. 承接上一章的最后一个动作，明确本章主角想得到什么。\n2. 用已建立的世界规则制造一个阻碍，给主角一个有代价的选择。\n3. 让选择改变人物关系，并留下一条可以在后文回收的线索。\n\n以上为基于现有材料整理的本地结构模板；连接模型后可生成针对剧情的大纲。"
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
    counts = {}
    for sentence in sentences:
        if len(sentence) > 8:
            counts[sentence] = counts.get(sentence, 0) + 1
    repeats = [sentence for sentence, count in counts.items() if count > 1]
    return f"## 文稿体检\n\n- 正文总字数：{words(content):,}\n- 自然段：{len(paragraphs)}\n- 句子：{len(sentences)}\n- 超过 60 字的长句：{len(long_sentences)}\n- 完全重复的长句：{len(repeats)}\n\n### 建议复查\n\n" + ("\n".join(f"- {sentence[:100]}" for sentence in long_sentences[:5]) or "未发现过长句子，当前段落较为轻盈。") + "\n\n本地体检使用实际文本统计。文学风格与情节逻辑的深入审校需连接模型。"


@app.post("/api/runs", status_code=201)
async def create_run(payload: RunCreate):
    run_id = identifier("run")
    roles = list(dict.fromkeys(payload.roles))
    with database() as connection:
        require(connection, "novels", payload.novel_id)
        if connection.execute("SELECT id FROM runs WHERE novel_id=? AND status IN ('running','queued')", (payload.novel_id,)).fetchone():
            raise HTTPException(409, "该作品已有协作进行中，请等待完成或取消。")
        mode = "model" if config(connection)["api_key"] else "local"
        connection.execute("INSERT INTO runs (id,novel_id,prompt,mode,status,created_at,updated_at) VALUES (?,?,?,?,?,?,?)", (run_id, payload.novel_id, payload.prompt, mode, "queued", now(), now()))
        for position, role in enumerate(roles):
            connection.execute("INSERT INTO tasks (id,run_id,role,position,status) VALUES (?,?,?,?,?)", (identifier("task"), run_id, role, position, "queued"))
        result = run_data(connection, require(connection, "runs", run_id))
    worker = asyncio.create_task(execute_run(run_id, database, require, config, ROLES, now, local_analysis, generate_text))
    WORKERS.add(worker)
    worker.add_done_callback(WORKERS.discard)
    return result


@app.get("/api/runs/{run_id}")
def get_run(run_id: str):
    with database() as connection:
        return run_data(connection, require(connection, "runs", run_id))


@app.post("/api/runs/{run_id}/cancel")
def cancel_run(run_id: str):
    with database() as connection:
        run = require(connection, "runs", run_id)
        if run["status"] in ("running", "queued"):
            connection.execute("UPDATE runs SET status='cancelled',updated_at=? WHERE id=?", (now(), run_id))
            connection.execute("UPDATE tasks SET status='cancelled',finished_at=? WHERE run_id=? AND status IN ('running','queued')", (now(), run_id))
        return run_data(connection, require(connection, "runs", run_id))


@app.post("/api/runs/{run_id}/apply", status_code=201)
def apply_run(run_id: str):
    with database() as connection:
        run = require(connection, "runs", run_id)
        if run["status"] != "completed" or run["applied"]:
            raise HTTPException(409, "任务未完成或成果已保存。")
        tasks = [dict(row) for row in connection.execute("SELECT * FROM tasks WHERE run_id=? ORDER BY position", (run_id,))]
        writer = next((task for task in tasks if task["role"] == "writer"), None)
        result = {"kind": "note"}
        if run["mode"] == "model" and writer:
            chapter_id = identifier("chapter")
            position = connection.execute("SELECT COALESCE(MAX(position),-1)+1 FROM chapters WHERE novel_id=?", (run["novel_id"],)).fetchone()[0]
            connection.execute("INSERT INTO chapters (id,novel_id,title,content,position,created_at,updated_at) VALUES (?,?,?,?,?,?,?)", (chapter_id, run["novel_id"], f"协作草稿 · {run['prompt'][:30]}", writer["output"], position, now(), now()))
            connection.execute("UPDATE novels SET updated_at=? WHERE id=?", (now(), run["novel_id"]))
            result = {"kind": "chapter", "id": chapter_id}
        else:
            note_id = identifier("note")
            content = "\n\n---\n\n".join(ROLES[task["role"]]["name"] + "\n\n" + task["output"] for task in tasks)
            connection.execute("INSERT INTO notes VALUES (?,?,?,?,?,?,?)", (note_id, run["novel_id"], "协作记录 · " + run["prompt"][:45], content, "协作", "violet", now()))
            result["id"] = note_id
        connection.execute("UPDATE runs SET applied=1 WHERE id=?", (run_id,))
        return result



def unit_of_work():
    return UnitOfWork(DATABASE, now, identifier, words)


app.include_router(writing_router(unit_of_work))
