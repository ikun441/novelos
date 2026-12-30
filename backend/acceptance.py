import argparse
import io
import json
import os
import socket
import sys
import tempfile
import time
import unittest
from contextlib import ExitStack, contextmanager, redirect_stderr, redirect_stdout
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch
from typing import TypedDict

from backend import __version__

class CheckDefinition(TypedDict):
    title: str
    targets: tuple[str, ...]


CHECKS: dict[str, CheckDefinition] = {
    "project-roundtrip": {
        "title": "跨域作品编辑与双格式空库恢复",
        "targets": ("backend.test_project_journey.ProjectJourneyTests",),
    },
    "agent-author-review": {
        "title": "离线蓝图、授权团队、手动和工具提案、引文审批与双格式恢复",
        "targets": ("backend.test_agent_journey.AgentJourneyTests",),
    },
    "plot-line-history": {
        "title": "剧情线持久历史、并发与备份兼容",
        "targets": ("backend.test_plot_line_history.PlotLineHistoryTests",),
    },
    "session-preferences": {
        "title": "协作参考开关、冻结授权与依赖执行",
        "targets": (
            "backend.test_agent_memory_preferences.AgentMemoryPreferenceContractTests",
            "backend.test_agent_memory_preferences.AgentMemoryPreferenceApiTests",
            "backend.test_agent_memory_preferences.OtherRuntimeMemoryPreferenceTests",
            "backend.test_agent_memory_preferences.AgentMemoryPreferenceRuntimeTests",
        ),
    },
    "project-memory": {
        "title": "作品记忆隔离、授权变更和恢复",
        "targets": (
            "backend.test_agent_project_memory.ProjectMemoryMigrationTests",
            "backend.test_agent_project_memory.ProjectMemoryApiTests",
            "backend.test_agent_project_memory.ProjectMemoryRuntimeTests",
        ),
    },
    "task-memory": {
        "title": "一次性任务记忆、角色隔离与中断保护",
        "targets": (
            "backend.test_agent_task_memory.TaskMemoryContractTests",
            "backend.test_agent_task_memory.TaskMemoryTests",
        ),
    },
    "long-term-memory": {
        "title": "档案长期偏好、显式引用与变更撤销",
        "targets": (
            "backend.test_agent_long_term_memory.LongTermContractTests",
            "backend.test_agent_long_term_memory.LongTermMemoryTests",
        ),
    },
    "agent-proposal-tool": {
        "title": "写作任务逐次授权、章节引文、提案提交与作者审批",
        "targets": (
            "backend.test_agent_tools.AgentToolContractTests",
            "backend.test_agent_tools.AgentToolTests",
        ),
    },
    "agent-story-access": {
        "title": "剧情线、节点与事件的分域授权及续跑隔离",
        "targets": ("backend.test_agent_story_access.AgentStoryAccessTests",),
    },
    "account-access": {
        "title": "本机工作区认证、按书授权、会话撤销和请求限流",
        "targets": ("backend.test_authentication",),
    },
    "workflow-queue": {
        "title": "工作流排队、执行时限、重启恢复和中断保护",
        "targets": ("backend.test_workflow_queue",),
    },
    "character-workspace": {
        "title": "人物档案、关系、心理、事件关联和历史恢复",
        "targets": ("backend.test_character_workspace.CharacterWorkspaceTests",),
    },
    "agent-portability": {
        "title": "Agent、团队和工作流备份与禁用恢复",
        "targets": ("backend.test_backup_agents.AgentBackupTests",),
    },
    "legacy-integrity": {
        "title": "旧库外键、地图保护、剧情历史与升级回滚",
        "targets": ("backend.test_legacy_integrity.LegacyIntegrityTests",),
    },
    "entity-proposal-review": {
        "title": "人物简介与世界设定的提案、复核、审批与双格式恢复",
        "targets": ("backend.test_entity_proposals.ProposalMigrationTests", "backend.test_entity_proposals.EntityProposalTests"),
    },
    "agent-version-access": {
        "title": "旧稿逐版取材、跨书隔离和改版复核",
        "targets": ("backend.test_agent_version_access.AgentVersionAccessTests",),
    },
    "workflow-canon": {
        "title": "工作流正式知识检索与下游授权",
        "targets": (
            "backend.test_workflow_api.WorkflowRunTests.test_canon_only_returns_confirmed_world_excerpts_from_this_book",
            "backend.test_workflow_api.WorkflowRunTests.test_canon_requires_separate_grants_through_report_nodes",
        ),
    },
    "agent-map-access": {
        "title": "地图按对象取材、修订锁定与接收档案隔离",
        "targets": ("backend.test_agent_map_access.AgentMapAccessTests",),
    },
}

LIMITATIONS = (
    "仅覆盖所列自动化 API/SQLite 检查，不是全部后端或前端测试。",
    "模型输出由离线测试替身提供，不证明真实 Provider、模型质量或计费行为。",
    "不包含浏览器交互、视觉、性能、安装部署及所有领域的最终验收。",
    "提案检查涵盖章节、人物简介与世界设定，未覆盖全部工具、身份隔离或长期任务。",
    "所选检查通过不表示任一 Phase 或完整文档验收完成。",
)


def _guard_inet(operation):
    def guarded(connection, *args, **kwargs):
        if connection.family in (socket.AF_INET, socket.AF_INET6):
            raise RuntimeError("离线验收禁止 TCP/UDP 网络与端口操作。")
        return operation(connection, *args, **kwargs)
    return guarded


def _deny_dns(*args, **kwargs):
    raise RuntimeError("离线验收禁止 DNS 查询。")


@contextmanager
def offline_environment():
    with ExitStack() as stack:
        root = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="novelos-acceptance-")))
        settings = {key: "" for key in os.environ if key.startswith(("OPENAI_", "NOVELOS_PROVIDER_KEY_"))}
        settings.update({"NOVELOS_DATABASE": str(root / "unused.sqlite3"), "OPENAI_API_KEY": "",
                         "NOVELOS_REQUIRE_AUTH": "0", "NOVELOS_SECRET_BACKEND": "file"})
        stack.enter_context(patch.dict(os.environ, settings))
        for operation in ("connect", "connect_ex", "bind", "listen", "send", "sendall", "sendto"):
            stack.enter_context(patch.object(socket.socket, operation, _guard_inet(getattr(socket.socket, operation))))
        stack.enter_context(patch.object(socket, "getaddrinfo", _deny_dns))
        from backend import main
        from backend.app.core import secrets
        stack.enter_context(patch.object(secrets, "LOCAL_ENV_FILE", root / "unused.env"))
        stack.enter_context(patch.multiple(main.SECRET_STORE, _mode="file", _keyring=None))
        stack.enter_context(patch.multiple(main, DATABASE=root / "unused.sqlite3", WORKERS=set(), REPORT_WORKERS={}))
        yield root


def run_check(name):
    check = CHECKS[name]
    started = time.monotonic()
    expected = 0
    result = unittest.TestResult()
    try:
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            loader = unittest.TestLoader()
            suite = loader.loadTestsFromNames(check["targets"])
            expected = suite.countTestCases()
            if loader.errors:
                status = "load_error"
            else:
                suite.run(result)
                status = "passed" if (
                    expected > 0 and result.testsRun == expected and result.wasSuccessful()
                    and not result.skipped and not result.expectedFailures
                ) else "failed"
    except Exception:
        status = "error"
    return {
        "name": name, "title": check["title"], "status": status,
        "targets": list(check["targets"]), "expected_tests": expected, "tests_run": result.testsRun,
        "failures": len(result.failures), "errors": len(result.errors), "skipped": len(result.skipped),
        "expected_failures": len(result.expectedFailures), "unexpected_successes": len(result.unexpectedSuccesses),
        "duration_seconds": round(time.monotonic() - started, 3),
    }


def run_acceptance(names=None):
    selected = list(CHECKS) if names is None else list(names)
    if not selected or len(selected) != len(set(selected)) or any(name not in CHECKS for name in selected):
        raise ValueError("请选择不重复的已登记验收检查。")
    with offline_environment():
        checks = [run_check(name) for name in selected]
    return {
        "format": "novelos-offline-acceptance", "schema_version": 1,
        "application_version": __version__, "generated_at": datetime.now(timezone.utc).isoformat(),
        "model_mode": "offline_mock", "real_model_verified": False, "browser_verified": False,
        "phase_10_complete": False, "document_acceptance_complete": False,
        "all_catalog_checks_selected": set(selected) == set(CHECKS),
        "selected_checks_passed": all(check["status"] == "passed" for check in checks),
        "checks": checks, "limitations": list(LIMITATIONS),
    }


def write_report(path, content):
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as output:
            output.write(content)
    except BaseException:
        Path(path).unlink(missing_ok=True)
        raise


def main(argv=None):
    parser = argparse.ArgumentParser(description="隔离运行已登记的离线 API 验收；不等同完整 Phase 验收。")
    parser.add_argument("--check", action="append", choices=tuple(CHECKS), help="只运行指定检查，可重复指定不同检查")
    parser.add_argument("--list", action="store_true", help="列出检查，不加载应用或执行测试")
    parser.add_argument("--json-output", type=Path, help="另存脱敏报告；不覆盖已有路径，文件权限为 0600")
    options = parser.parse_args(argv)
    if options.check and len(options.check) != len(set(options.check)):
        parser.error("同一检查不能重复指定。")
    if options.list:
        for name, check in CHECKS.items():
            print(name + " · " + check["title"])
        return 0
    report = run_acceptance(options.check)
    content = json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    if options.json_output is not None:
        try:
            write_report(options.json_output, content)
        except OSError:
            print("报告未写入：请使用已存在目录中的新文件路径；不会覆盖已有文件。", file=sys.stderr)
            return 2
    print(content, end="")
    return 0 if report["selected_checks_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
