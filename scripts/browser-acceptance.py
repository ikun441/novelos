"""Run the real NovelOS stack in a disposable workspace (POSIX, offline)."""
import argparse
import json
import os
import select
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import ExitStack
from pathlib import Path
from types import FrameType
from unittest.mock import patch

import httpx
import uvicorn

ROOT = Path(__file__).resolve().parents[1]
HOST = "127.0.0.1"
MOCK_URL = "https://offline.invalid/v1"
REVIEW = "第二章已经交还铜钥匙，第三章应由守卫开门。"
ORIGINAL = "林岚用铜钥匙打开南门。"
SUGGESTED = "林岚请守卫从里面打开南门。"
BLUEPRINT = {
    "concept": ("editor", "唯一的铜钥匙无法同时打开两座城门。"),
    "world": ("world", "## 地点｜南门\n城门从内侧可以开启。\n## 地图｜城防图\n区域：南城\n地点：城门岗｜守城｜绑定地点：南门"),
    "characters": ("character", "## 守夜人\n职业：守夜人\n荣格八维：留意 Si\n大五人格：尽责性偏高，待核实"),
    "plot": ("planner", "## 主线｜送达家书\n日出前到达南门。\n## 支线｜失踪的信使\n调查旧案。\n"
             "## 支线｜提前的鼓声\n查明谁在击鼓。\n"
             "## 故事事件｜交还铜钥匙\n世界时间：三更\n顺序：1\n说明：北门交接完成。\n"
             "## 故事事件｜抵达南门\n世界时间：四更\n顺序：2\n说明：信使赶到城门外。\n"
             "## 时间线｜双门之夜\n类型：全局\n事件：交还铜钥匙、抵达南门\n"
             "## 伏笔｜钥匙缺口\n描述：钥匙缺了半齿。\n真实含义：失踪者的标记"),
    "chapters": ("planner", "## 章节｜第一章 接信\n摘要：委托。\n## 章节｜第二章 交还\n摘要：交还铜钥匙。\n"
                 "## 章节｜第三章 南门\n摘要：听见鼓声。"),
    "review": ("editor", "请复核第三章开门方式。"),
}


def copy_sources(work: Path) -> None:
    for name in ("package.json", "next.config.ts", "tsconfig.json", "next-env.d.ts",
                 "postcss.config.mjs", "backend/__init__.py", "backend/main.py",
                 "backend/seed.py", "backend/alembic.ini", "scripts/browser-acceptance.mjs"):
        (work / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / name, work / name)
    for directory, extensions in (("src", {".ts", ".tsx", ".css", ".svg"}),
                                  ("backend/app", {".py"}), ("backend/migrations", {".py"})):
        for source in (ROOT / directory).rglob("*"):
            if source.suffix in extensions and source.is_file() and not source.is_symlink():
                target = work / source.relative_to(ROOT)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, target)
    (work / "node_modules").symlink_to(ROOT / "node_modules", target_is_directory=True)


def reserve(port: int) -> socket.socket:
    try:
        return socket.create_server((HOST, port))
    except OSError as exc:
        raise SystemExit(f"Cannot own {HOST}:{port}. Refusing to contact existing services. {exc}") from exc


def offline_model(request: httpx.Request) -> httpx.Response:
    """Only the Responses transport is simulated. The real Agent builds the prompt."""
    if (request.method != "POST" or str(request.url) != MOCK_URL + "/responses"
            or request.headers.get("authorization") != "Bearer offline-test-only"):
        raise RuntimeError("Unexpected outbound request")
    body = json.loads(request.content)
    prompt = body["input"][0]["content"]
    context = json.loads(prompt.split("参考材料：", 1)[1])
    if prompt.startswith("阶段："):
        stage = prompt.split("。", 1)[0].removeprefix("阶段：")
        role, text = BLUEPRINT[stage]
        previous = list(BLUEPRINT)[:list(BLUEPRINT).index(stage)]
        if body["model"] != "offline-" + role or context["上游草稿"] != {key: BLUEPRINT[key][1] for key in previous}:
            raise RuntimeError("Incorrect blueprint assignment or missing upstream draft")
        return response_stream(text)
    chapters = [s["content"]["content"] for s in context["selected_sources"] if s["type"] == "chapter"]
    if sorted(chapters) != sorted(["林岚将铜钥匙交还守卫。", ORIGINAL]):
        raise RuntimeError("Expected only chapters two and three")
    if body["model"] == "offline-editor" and "tool_target" not in context:
        text = REVIEW
    elif body["model"] == "offline-writer" and context.get("tool_target"):
        if [a["output"] for a in context["previous_agents"]] != [REVIEW]:
            raise RuntimeError("Missing upstream review")
        text = json.dumps({"tool": "create_proposal", "title": "修正南门开锁方式",
                           "reason": REVIEW, "suggested_content": SUGGESTED}, ensure_ascii=False)
    else:
        raise RuntimeError("Unexpected model or missing tool authorization")
    return response_stream(text)


def response_stream(text: str) -> httpx.Response:
    events = [{"type": "response.output_text.delta", "delta": text}, {"type": "response.completed"}]
    return httpx.Response(200, text="".join(f"data: {json.dumps(e)}\n\n" for e in events),
                          headers={"content-type": "text/event-stream"})


def stop_group(child: subprocess.Popen[bytes]) -> None:
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(child.pid, sig)
        except ProcessLookupError:
            break
        try:
            child.wait(timeout=6)
        except subprocess.TimeoutExpired:
            continue
        if sig == signal.SIGKILL:
            break
    child.wait(timeout=5)


def run(options: argparse.Namespace, work: Path, stack: ExitStack) -> None:
    frontend = stack.enter_context(reserve(options.web_port))
    backend = stack.enter_context(reserve(options.api_port))
    copy_sources(work)
    node = shutil.which("node")
    if not node:
        raise SystemExit("Node.js is required")
    browser_cache = Path.home() / ("Library/Caches" if sys.platform == "darwin" else ".cache") / "ms-playwright"
    environment = {
        "HOME": str(work), "TMPDIR": str(work), "PATH": os.defpath + os.pathsep + str(Path(node).parent),
        "LANG": "en_US.UTF-8", "NEXT_TELEMETRY_DISABLED": "1", "NODE_ENV": "production",
        "NOVELOS_API_URL": f"http://{HOST}:{options.api_port}",
        "PLAYWRIGHT_BROWSERS_PATH": str(options.browsers or browser_cache),
    }
    if options.dev:
        environment["NODE_ENV"] = "development"
    else:
        build = subprocess.Popen(
            [node, "node_modules/next/dist/bin/next", "build"], cwd=work, env=environment, start_new_session=True,
        )
        try:
            if build.wait(timeout=240):
                raise RuntimeError("Isolated Next.js build failed")
        finally:
            if build.poll() is None:
                stop_group(build)
        routes = json.loads((work / ".next" / "routes-manifest.json").read_text())
        if environment["NOVELOS_API_URL"] + "/api/" not in json.dumps(routes["rewrites"]):
            raise RuntimeError("The build does not target the isolated API")
    os.environ.clear()
    os.environ.update(environment, NOVELOS_DATABASE=str(work / "acceptance.sqlite3"),
                      OPENAI_API_KEY="offline-test-only", OPENAI_BASE_URL=MOCK_URL,
                      OPENAI_MODEL="offline-only", OPENAI_API_FORMAT="responses")
    os.chdir(work)
    sys.path.insert(0, str(work))
    from backend import main
    from backend.app.core.auth.storage import Accounts

    if main.DATABASE != work / "acceptance.sqlite3" or Path(main.__file__).parent != work / "backend":
        raise RuntimeError("Refusing to run outside the disposable workspace")
    main.NOVELS, main.NOTES = [], []
    transport = httpx.MockTransport(offline_model)
    stack.enter_context(patch.object(httpx.AsyncHTTPTransport, "handle_async_request", transport.handle_async_request))
    stack.enter_context(patch.object(httpx.HTTPTransport, "handle_request", side_effect=RuntimeError("Offline only")))
    server = uvicorn.Server(uvicorn.Config(main.app, host=HOST, port=options.api_port, log_level="warning"))
    listener = stack.enter_context(backend.dup())
    thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
    thread.start()

    def shutdown() -> None:
        server.should_exit = True
        thread.join(timeout=8)
        if thread.is_alive():
            raise RuntimeError("FastAPI did not shut down cleanly")

    stack.callback(shutdown)
    deadline = time.monotonic() + 420
    while not server.started:
        if not thread.is_alive() or time.monotonic() >= deadline:
            raise RuntimeError("FastAPI startup failed")
        time.sleep(0.05)
    print(f"Isolated FastAPI {options.api_port} + Next.js {options.web_port} | OFFLINE mock provider", flush=True)
    destinations = [work / ("restored-" + kind + ".sqlite3") for kind in ("json", "zip")]
    for destination in destinations:
        with main.database() as source, main.database_connection(destination) as target:
            source.backup(target)
    control, peer = socket.socketpair()
    stack.enter_context(control)
    stack.enter_context(peer)
    child = subprocess.Popen(
        [node, "scripts/browser-acceptance.mjs", str(frontend.fileno()), str(options.web_port),
         str(options.playwright or "playwright"), str(peer.fileno())],
        env=environment, pass_fds=(frontend.fileno(), peer.fileno()), start_new_session=True,
    )
    stack.callback(stop_group, child)
    operations = [b"R", b"R", b"A", b"X"]
    while child.poll() is None:
        if not thread.is_alive() or time.monotonic() >= deadline:
            raise RuntimeError("Lost FastAPI or exceeded seven-minute timeout")
        if operations and select.select([control], [], [], 0.1)[0]:
            operation = control.recv(1)
            if operation != operations.pop(0) or main.WORKERS:
                raise RuntimeError("Invalid or premature browser control request")
            if operation == b"R":
                main.DATABASE = destinations.pop(0)
            elif operation == b"A":
                accounts = Accounts(main.DATABASE)
                accounts.initialize("离线作者", "fictional owner for desktop")
                [(novel_id, _title)] = accounts.projects()
                accounts.set_reader("离线读者", [novel_id], new_password="fictional reader for desktop")
            elif operation == b"X":
                Accounts(main.DATABASE).set_reader("离线读者", [])
            control.sendall(b"Y")
        elif not operations:
            time.sleep(0.1)
    if child.returncode:
        raise SystemExit(f"Browser acceptance failed (exit {child.returncode})")
    if destinations or operations:
        raise SystemExit("Missing import or account check")


def interrupt(signum: int, _frame: FrameType | None) -> None:
    raise SystemExit(128 + signum)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--web-port", type=int, default=13547)
    parser.add_argument("--api-port", type=int, default=18547)
    parser.add_argument("--dev", action="store_true", help="Use Next.js development mode instead of a fresh build")
    parser.add_argument("--playwright", type=Path, help="Path to an installed Playwright package")
    parser.add_argument("--browsers", type=Path, help="Path to the Playwright browser cache")
    options = parser.parse_args()
    ports = {options.web_port, options.api_port}
    if len(ports) != 2 or any(not 1024 <= port <= 65535 or port in {2527, 8787, 8768, 18787, 12527, 18841}
                              for port in ports):
        parser.error("Choose two distinct, unreserved ports between 1024 and 65535")
    for key in ("playwright", "browsers"):
        if value := getattr(options, key):
            setattr(options, key, value.resolve(strict=True))
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, interrupt)
    with tempfile.TemporaryDirectory(prefix=".browser-", dir=ROOT) as folder, ExitStack() as stack:
        try:
            run(options, Path(folder), stack)
        finally:
            os.chdir(ROOT)


if __name__ == "__main__":
    main()
