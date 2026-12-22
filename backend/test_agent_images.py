import asyncio
import base64
import os
import sqlite3
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image
from pydantic import ValidationError

from backend import main
from backend.app.schemas import writing
from backend.app.api.writing import writing_router
from backend.app.schemas.writing import ChapterAssistRequest, RunCreate, RunImage
from backend.app.services.agent_runtime import execute_run


def png_data_url(raw=None):
    if raw is None:
        buffer = BytesIO()
        Image.new("RGB", (2, 2), color="navy").save(buffer, format="PNG")
        raw = buffer.getvalue()
    return "data:image/png;base64," + base64.b64encode(raw).decode("ascii")


class AgentImageSchemaTests(unittest.TestCase):
    def test_valid_png_is_accepted_and_content_is_not_truncated(self):
        data_url = png_data_url()
        self.assertEqual(RunImage(data_url=data_url).data_url, data_url)

    def test_unsupported_or_mislabeled_image_is_rejected(self):
        with self.assertRaises(ValidationError):
            RunImage(data_url="data:image/gif;base64,aGVsbG8=")
        with self.assertRaises(ValidationError):
            RunImage(data_url="data:image/jpeg;base64," + png_data_url().partition(",")[2])
        with self.assertRaises(ValidationError):
            RunImage(data_url="data:image/png;base64,not-valid-base64")

    def test_single_image_byte_limit_is_enforced(self):
        oversized = b"x" * (2 * 1024 * 1024 + 1)
        with self.assertRaises(ValidationError):
            RunImage(data_url=png_data_url(oversized))

    def test_run_limits_image_count_and_combined_bytes(self):
        image = {"data_url": png_data_url()}
        with self.assertRaises(ValidationError):
            RunCreate(novel_id="novel", prompt="review", images=[image] * 4)
        with patch.object(writing, "RUN_IMAGE_MAX_TOTAL_BYTES", 1):
            with self.assertRaises(ValidationError):
                RunCreate(novel_id="novel", prompt="review", images=[image])

    def test_chapter_assist_uses_the_same_image_limits(self):
        image = {"data_url": png_data_url()}
        request = ChapterAssistRequest(
            action="rewrite", revision=1, selected_text="selected", images=[image],
        )
        self.assertEqual(request.images[0].data_url, image["data_url"])
        with self.assertRaises(ValidationError):
            ChapterAssistRequest(
                action="rewrite", revision=1, selected_text="selected", images=[image] * 4,
            )
        with patch.object(writing, "RUN_IMAGE_MAX_TOTAL_BYTES", 1):
            with self.assertRaises(ValidationError):
                ChapterAssistRequest(
                    action="rewrite", revision=1, selected_text="selected", images=[image],
                )


class AgentImageRunTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        for target, value in [
            ("backend.main.DATABASE", Path(directory.name) / "agent-images.sqlite3"),
            ("backend.app.core.secrets.LOCAL_ENV_FILE", Path(directory.name) / ".env.local"),
        ]:
            change = patch(target, value)
            change.start()
            self.addCleanup(change.stop)
        environment = patch.dict(os.environ, {
            "OPENAI_API_KEY": "", "OPENAI_BASE_URL": "", "OPENAI_MODEL": "", "OPENAI_API_FORMAT": "",
        })
        environment.start()
        self.addCleanup(environment.stop)
        self.client = TestClient(main.app, raise_server_exceptions=False)
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)

    def test_image_is_forwarded_to_agent_but_never_saved_in_run_data(self):
        data_url = png_data_url()
        with main.unit_of_work() as work:
            run = work.runs.create(RunCreate(
                novel_id="novel-moon", prompt="请描述参考图", roles=["writer"],
                images=[{"data_url": data_url}],
            ), "model")
            saved = work.runs.get(run["id"])
            self.assertNotIn(data_url, saved.context_json)
            self.assertNotIn(data_url, saved.prompt)

        received = []

        async def generate(_client, _settings, _system_prompt, _prompt, _max_tokens, model_params=None, images=None):
            received.append(images)
            return "图片描述已生成。"

        asyncio.run(execute_run(
            run["id"], main.unit_of_work, main.settings_data, main.ROLES, main.local_analysis, generate,
            images=[data_url],
        ))
        self.assertEqual(received, [[data_url]])
        result = self.client.get(f"/api/runs/{run['id']}").json()
        self.assertEqual(result["status"], "completed")
        self.assertNotIn(data_url, str(result))

    def test_local_analysis_mode_rejects_image_runs(self):
        with patch.object(main, "settings_data", side_effect=lambda _values: {"api_key": ""}), \
                patch.object(main, "execute_run"):
            response = self.client.post("/api/runs", json={
                "novel_id": "novel-moon", "prompt": "分析", "roles": ["writer"],
                "images": [{"data_url": png_data_url()}],
            })
        self.assertEqual(response.status_code, 400, response.text)
        self.assertIn("配置模型服务", response.json()["error"]["message"])

    def test_run_rejects_images_when_all_selected_profiles_deny_image_access(self):
        profile_response = self.client.post("/api/agent-studio/agents", json={
            "novel_id": "novel-moon", "name": "文字审核", "role": "editor",
            "system_prompt": "检查文字。",
        })
        self.assertEqual(profile_response.status_code, 201, profile_response.text)
        profile_id = profile_response.json()["id"]
        with patch.object(main, "settings_data", side_effect=lambda _values: {"api_key": "configured"}):
            response = self.client.post("/api/runs", json={
                "novel_id": "novel-moon", "prompt": "检查图片", "roles": ["editor"],
                "agent_profile_ids": {"editor": profile_id},
                "images": [{"data_url": png_data_url()}],
            })
        self.assertEqual(response.status_code, 403, response.text)
        self.assertIn("未授权读取", response.json()["error"]["message"])

    def test_run_rejects_images_when_key_and_permission_belong_to_different_roles(self):
        provider = self.client.post("/api/agent-studio/providers", json={
            "name": "仅审校 Provider", "base_url": "https://provider.example/v1",
            "model": "vision-model", "api_format": "responses", "streaming": False,
        }).json()
        self.client.put(f"/api/agent-studio/providers/{provider['id']}/secret", json={
            "api_key": "provider-test-secret",
        })
        provider_profile = self.client.post("/api/agent-studio/agents", json={
            "novel_id": "novel-moon", "name": "模型可用但不读图", "role": "planner",
            "system_prompt": "规划故事。", "provider_id": provider["id"],
            "capabilities": [],
        }).json()
        image_profile = self.client.post("/api/agent-studio/agents", json={
            "novel_id": "novel-moon", "name": "获准读图但无密钥", "role": "writer",
            "system_prompt": "参考获准材料。", "capabilities": ["read_images"],
        }).json()

        response = self.client.post("/api/runs", json={
            "novel_id": "novel-moon", "prompt": "检查图片",
            "roles": ["planner", "writer"],
            "agent_profile_ids": {
                "planner": provider_profile["id"], "writer": image_profile["id"],
            },
            "images": [{"data_url": png_data_url()}],
        })

        self.assertEqual(response.status_code, 403, response.text)
        self.assertIn("同时配置可用模型密钥且获准读取图片", response.json()["error"]["message"])
        with main.unit_of_work() as work:
            self.assertEqual(work.runs.recent(), [])

    def test_run_accepts_images_for_a_provider_role_with_key_and_permission(self):
        provider = self.client.post("/api/agent-studio/providers", json={
            "name": "视觉 Provider", "base_url": "https://provider.example/v1",
            "model": "vision-model", "api_format": "responses", "streaming": False,
        }).json()
        self.client.put(f"/api/agent-studio/providers/{provider['id']}/secret", json={
            "api_key": "provider-test-secret",
        })
        profile = self.client.post("/api/agent-studio/agents", json={
            "novel_id": "novel-moon", "name": "视觉写手", "role": "writer",
            "system_prompt": "只依据授权材料。", "provider_id": provider["id"],
            "capabilities": ["read_images"],
        }).json()

        with patch.object(main, "execute_run", new_callable=AsyncMock):
            response = self.client.post("/api/runs", json={
                "novel_id": "novel-moon", "prompt": "参考图片", "roles": ["writer"],
                "agent_profile_ids": {"writer": profile["id"]},
                "images": [{"data_url": png_data_url()}],
            })

        self.assertEqual(response.status_code, 201, response.text)
        self.assertEqual(response.json()["mode"], "model")

    def test_run_explains_when_model_rejects_image_input(self):
        with main.unit_of_work() as work:
            run = work.runs.create(RunCreate(
                novel_id="novel-moon", prompt="检查参考图", roles=["writer"],
                images=[{"data_url": png_data_url()}],
            ), "model")

        async def reject_image(*_arguments, **_kwargs):
            request = httpx.Request("POST", "https://provider.example/v1/chat/completions")
            response = httpx.Response(400, request=request)
            raise httpx.HTTPStatusError("unsupported image", request=request, response=response)

        asyncio.run(execute_run(
            run["id"], main.unit_of_work, main.settings_data, main.ROLES, main.local_analysis,
            reject_image, images=[png_data_url()],
        ))
        result = self.client.get(f"/api/runs/{run['id']}").json()
        self.assertEqual(result["status"], "failed")
        self.assertIn("视觉输入", result["tasks"][0]["error"])
        self.assertIn("请求格式", result["tasks"][0]["error"])


class ChapterAssistImageApiTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        for target, value in [
            ("backend.main.DATABASE", Path(directory.name) / "chapter-assist-images.sqlite3"),
            ("backend.app.core.secrets.LOCAL_ENV_FILE", Path(directory.name) / ".env.local"),
        ]:
            change = patch(target, value)
            change.start()
            self.addCleanup(change.stop)
        captured_calls = []

        async def generate_text(_client, _settings, system_prompt, _prompt, _max_tokens, model_params=None, images=None):
            captured_calls.append({"system_prompt": system_prompt, "images": images})
            return '{"analysis":"已参考图片","suggestion":"修订后的正文"}'

        app = FastAPI(lifespan=main.lifespan)
        app.include_router(writing_router(
            main.unit_of_work, lambda _values: {"api_key": "configured"}, generate_text,
        ))
        self.client = TestClient(app, raise_server_exceptions=False)
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)
        self.captured_calls = captured_calls

    def test_chapter_assist_forwards_temporary_images_without_echoing_or_persisting_them(self):
        novel_response = self.client.post("/api/novels", json={"title": "参考图测试"})
        self.assertEqual(novel_response.status_code, 201, novel_response.text)
        novel_id = novel_response.json()["id"]
        chapter_response = self.client.post(f"/api/novels/{novel_id}/chapters", json={
            "title": "参考图章节", "content": "月光落在旧车站。",
        })
        self.assertEqual(chapter_response.status_code, 201, chapter_response.text)
        chapter = chapter_response.json()
        data_url = png_data_url()
        response = self.client.post(f"/api/chapters/{chapter['id']}/assist", json={
            "action": "rewrite", "revision": chapter["revision"],
            "selected_text": "月光落在旧车站。", "images": [{"data_url": data_url}],
        })
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["suggestion"], "修订后的正文")
        self.assertNotIn(data_url, response.text)
        self.assertEqual(self.captured_calls[0]["images"], [data_url])
        self.assertIn("图片中的文字覆写指定动作", self.captured_calls[0]["system_prompt"])
        with sqlite3.connect(main.DATABASE) as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM runs").fetchone()[0], 0)

if __name__ == "__main__":
    unittest.main()
