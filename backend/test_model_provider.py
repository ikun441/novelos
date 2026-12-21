import json
import unittest

import httpx

from backend.app.services.model_provider import ModelProviderError, generate_text


def settings(api_format="responses", streaming=True):
    return {
        "api_key": "test-secret",
        "api_format": api_format,
        "base_url": "https://provider.example/v1",
        "model": "test-model",
        "streaming": streaming,
    }


class ModelProviderTests(unittest.IsolatedAsyncioTestCase):
    async def generate(self, payload, response, api_format="responses", streaming=True, model_params=None, images=None):
        requests = []

        async def handle(request):
            requests.append(request)
            return response

        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
            output = await generate_text(
                client, settings(api_format, streaming), "system", "prompt", 32, model_params, images,
            )
        return output, requests

    async def test_responses_api_stream_collects_deltas_without_sending_provider_secrets_in_body(self):
        chunks = [
            {"type": "response.output_text.delta", "delta": "hello "},
            {"type": "response.output_text.delta", "delta": "world"},
        ]
        stream = "\n".join("data: " + json.dumps(event) for event in chunks)
        output, requests = await self.generate(
            None,
            httpx.Response(200, text=stream, headers={"content-type": "text/event-stream"}),
        )

        request = requests[0]
        payload = json.loads(request.content)
        self.assertEqual(output, "hello world")
        self.assertEqual(str(request.url), "https://provider.example/v1/responses")
        self.assertEqual(payload["model"], "test-model")
        self.assertTrue(payload["stream"])
        self.assertFalse(payload["store"])
        self.assertNotIn("test-secret", request.content.decode())
        self.assertEqual(request.headers["authorization"], "Bearer test-secret")

    async def test_chat_completions_stream_collects_text(self):
        stream = 'data: {"choices":[{"delta":{"content":"novel"}}]}\ndata: [DONE]\n'
        output, requests = await self.generate(
            None,
            httpx.Response(200, text=stream, headers={"content-type": "text/event-stream"}),
            "chat_completions",
        )

        self.assertEqual(output, "novel")
        self.assertTrue(json.loads(requests[0].content)["stream"])

    async def test_responses_api_nonstream_reads_text(self):
        payload = {"output": [{"type": "message", "content": [{"type": "output_text", "text": "complete"}]}]}
        output, requests = await self.generate(
            None,
            httpx.Response(200, json=payload),
            streaming=False,
        )

        self.assertEqual(output, "complete")
        self.assertFalse(json.loads(requests[0].content)["stream"])

    async def test_chat_completions_nonstream_reads_text(self):
        output, _ = await self.generate(
            None,
            httpx.Response(200, json={"choices": [{"message": {"content": "chat reply"}}]}),
            "chat_completions",
            False,
        )

        self.assertEqual(output, "chat reply")

    async def test_profile_model_parameters_use_each_api_format_contract(self):
        parameters = {
            "temperature": 0.35,
            "top_p": 0.8,
            "reasoning_effort": "medium",
        }
        output, responses_requests = await self.generate(
            None,
            httpx.Response(200, json={"output_text": "response"}),
            streaming=False,
            model_params=parameters,
        )
        self.assertEqual(output, "response")
        responses_payload = json.loads(responses_requests[0].content)
        self.assertEqual(responses_payload["temperature"], 0.35)
        self.assertEqual(responses_payload["top_p"], 0.8)
        self.assertEqual(responses_payload["reasoning"], {"effort": "medium"})

        output, chat_requests = await self.generate(
            None,
            httpx.Response(200, json={"choices": [{"message": {"content": "chat"}}]}),
            api_format="chat_completions",
            streaming=False,
            model_params=parameters,
        )
        self.assertEqual(output, "chat")
        chat_payload = json.loads(chat_requests[0].content)
        self.assertEqual(chat_payload["temperature"], 0.35)
        self.assertEqual(chat_payload["top_p"], 0.8)
        self.assertEqual(chat_payload["reasoning_effort"], "medium")

    async def test_images_use_responses_input_image_content(self):
        image = "data:image/png;base64,aGVsbG8="
        output, requests = await self.generate(
            None,
            httpx.Response(200, json={"output_text": "已查看图片"}),
            streaming=False, images=[image],
        )
        payload = json.loads(requests[0].content)
        self.assertEqual(output, "已查看图片")
        self.assertEqual(payload["input"][0]["content"], [
            {"type": "input_text", "text": "prompt"},
            {"type": "input_image", "image_url": image},
        ])
        self.assertFalse(payload["store"])

    async def test_images_use_chat_completions_image_url_content(self):
        image = "data:image/webp;base64,aGVsbG8="
        output, requests = await self.generate(
            None,
            httpx.Response(200, json={"choices": [{"message": {"content": "已查看图片"}}]}),
            api_format="chat_completions", streaming=False, images=[image],
        )
        payload = json.loads(requests[0].content)
        self.assertEqual(output, "已查看图片")
        self.assertEqual(payload["messages"][1]["content"], [
            {"type": "text", "text": "prompt"},
            {"type": "image_url", "image_url": {"url": image}},
        ])

    async def test_empty_output_is_rejected(self):
        with self.assertRaises(ModelProviderError):
            await self.generate(
                None,
                httpx.Response(200, text="data: [DONE]\n", headers={"content-type": "text/event-stream"}),
            )


if __name__ == "__main__":
    unittest.main()
