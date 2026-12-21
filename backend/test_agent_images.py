import asyncio
import base64
import os
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from PIL import Image
from pydantic import ValidationError

from backend import main
from backend.app.schemas import writing
from backend.app.schemas.writing import RunCreate, RunImage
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


if __name__ == "__main__":
    unittest.main()
