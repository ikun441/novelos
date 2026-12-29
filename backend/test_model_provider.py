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
            {"type": "response.completed", "response": {"status": "completed"}},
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


    async def test_stream_eof_without_completion_is_rejected(self):
        cases = {
            "responses": {"type": "response.output_text.delta", "delta": "partial"},
            "chat_completions": {"choices": [{"delta": {"content": "partial"}}]},
        }
        for api_format, event in cases.items():
            with self.subTest(api_format=api_format), self.assertRaises(ModelProviderError):
                await self.generate(None, httpx.Response(200, text="data: " + json.dumps(event)), api_format)

    async def test_chat_stop_is_a_completion_marker_without_done(self):
        event = {"choices": [{"delta": {"content": "complete"}, "finish_reason": "stop"}]}
        output, _ = await self.generate(None, httpx.Response(200, text="data: " + json.dumps(event)), "chat_completions")
        self.assertEqual(output, "complete")

    async def test_responses_completed_can_supply_text_without_deltas(self):
        event = {"type": "response.completed", "response": {"status": "completed", "output_text": "complete"}}
        output, _ = await self.generate(None, httpx.Response(200, text="data: " + json.dumps(event)))
        self.assertEqual(output, "complete")

    async def test_done_marker_remains_compatible_for_simple_responses_stream(self):
        stream = 'data: {"type":"response.output_text.delta","delta":"complete"}\ndata: [DONE]\n'
        output, _ = await self.generate(None, httpx.Response(200, text=stream))
        self.assertEqual(output, "complete")

    async def test_sse_data_without_space_and_heartbeat_lines_are_supported(self):
        stream = ': keepalive\nevent: response.output_text.delta\ndata:{"type":"response.output_text.delta","delta":"complete"}\n\ndata:[DONE]\n'
        output, _ = await self.generate(None, httpx.Response(200, text=stream))
        self.assertEqual(output, "complete")

    async def test_chat_stream_rejects_non_stop_finish_reasons_even_with_done(self):
        for reason in ("length", "content_filter", "tool_calls", "function_call", "unknown", 1, False):
            event = {"choices": [{"delta": {"content": "partial"}, "finish_reason": reason}]}
            with self.subTest(reason=reason), self.assertRaises(ModelProviderError):
                await self.generate(None, httpx.Response(200, text="data: " + json.dumps(event) + "\ndata: [DONE]"), "chat_completions")

    async def test_chat_nonstream_rejects_explicit_incomplete_finish_reasons(self):
        for reason in ("length", "content_filter", "tool_calls", "function_call", "unknown", None, False):
            payload = {"choices": [{"message": {"content": "partial"}, "finish_reason": reason}]}
            with self.subTest(reason=reason), self.assertRaises(ModelProviderError):
                await self.generate(None, httpx.Response(200, json=payload), "chat_completions", False)

    async def test_responses_nonstream_rejects_explicit_noncompleted_states(self):
        for status in ("incomplete", "failed", "cancelled", "in_progress", "queued", "unknown", None, False):
            with self.subTest(status=status), self.assertRaises(ModelProviderError):
                await self.generate(None, httpx.Response(200, json={"status": status, "output_text": "partial"}), streaming=False)

    async def test_responses_stream_rejects_failed_and_incomplete_events_after_text(self):
        for event_type in ("response.incomplete", "response.failed", "error"):
            events = [{"type": "response.output_text.delta", "delta": "partial"}, {"type": event_type}, {"type": "response.completed"}]
            with self.subTest(event_type=event_type), self.assertRaises(ModelProviderError):
                await self.generate(None, httpx.Response(200, text="\n".join("data: " + json.dumps(event) for event in events)))

    async def test_responses_text_done_does_not_complete_response(self):
        events = [{"type": "response.output_text.delta", "delta": "partial"}, {"type": "response.output_text.done", "text": "partial"}]
        with self.assertRaises(ModelProviderError):
            await self.generate(None, httpx.Response(200, text="\n".join("data: " + json.dumps(event) for event in events)))

    async def test_responses_completed_rejects_contradicting_response_status(self):
        for response in ({"status": "incomplete"}, {"error": {"message": "private-provider-detail"}}, {"incomplete_details": {"reason": "max_output_tokens"}}, None, []):
            events = [{"type": "response.output_text.delta", "delta": "partial"}, {"type": "response.completed", "response": response}]
            with self.subTest(shape=type(response).__name__), self.assertRaises(ModelProviderError):
                await self.generate(None, httpx.Response(200, text="\n".join("data: " + json.dumps(event) for event in events)))

    async def test_top_level_errors_are_sanitized_for_both_protocols(self):
        for api_format in ("responses", "chat_completions"):
            for streaming in (False, True):
                payload = {"output_text": "partial", "choices": [{"message": {"content": "partial"}, "delta": {"content": "partial"}}], "error": {"message": "private-provider-detail"}}
                response = httpx.Response(200, text="data: " + json.dumps(payload) + "\ndata: [DONE]") if streaming else httpx.Response(200, json=payload)
                with self.subTest(api_format=api_format, streaming=streaming), self.assertRaises(ModelProviderError) as raised:
                    await self.generate(None, response, api_format, streaming)
                self.assertNotIn("private-provider-detail", str(raised.exception))
                self.assertNotIn("partial", str(raised.exception))

    async def test_malformed_stream_json_is_not_silently_dropped(self):
        stream = 'data: {"type":"response.output_text.delta","delta":"partial"}\ndata: {bad\ndata: [DONE]'
        with self.assertRaises(ModelProviderError):
            await self.generate(None, httpx.Response(200, text=stream))

    async def test_nonobject_stream_data_is_rejected(self):
        for payload in (None, [], "text", 3):
            with self.subTest(shape=type(payload).__name__), self.assertRaises(ModelProviderError):
                await self.generate(None, httpx.Response(200, text="data: " + json.dumps(payload) + "\ndata: [DONE]"))

    async def test_responses_stream_delta_must_be_text(self):
        for delta in (None, {}, [], 3, False):
            event = {"type": "response.output_text.delta", "delta": delta}
            with self.subTest(shape=type(delta).__name__), self.assertRaises(ModelProviderError):
                await self.generate(None, httpx.Response(200, text="data: " + json.dumps(event) + "\ndata: [DONE]"))

    async def test_chat_stream_rejects_malformed_choices_and_delta(self):
        for payload in ({"choices": None}, {"choices": {}}, {"choices": [None]}, {"choices": [{"delta": []}]}, {"choices": [{"delta": {"content": 3}}]}):
            with self.subTest(payload=payload), self.assertRaises(ModelProviderError):
                await self.generate(None, httpx.Response(200, text="data: " + json.dumps(payload) + "\ndata: [DONE]"), "chat_completions")

    async def test_nonstream_rejects_malformed_shapes(self):
        for api_format in ("responses", "chat_completions"):
            for payload in (None, [], "text", 3):
                with self.subTest(api_format=api_format, shape=type(payload).__name__), self.assertRaises(ModelProviderError):
                    await self.generate(None, httpx.Response(200, content=json.dumps(payload)), api_format, False)
        for payload in ({"output": {}}, {"output": [None]}, {"output_text": 3}, {"output": [{"type": "message", "content": 3}]}):
            with self.subTest(payload=payload), self.assertRaises(ModelProviderError):
                await self.generate(None, httpx.Response(200, json=payload), streaming=False)

    async def test_malformed_content_blocks_are_rejected(self):
        for content in ([{"type": "text", "text": 3}], [{"type": "text", "text": "partial"}, None], [{"type": "refusal", "refusal": "private-provider-detail"}]):
            payload = {"choices": [{"message": {"content": content}, "finish_reason": "stop"}]}
            with self.subTest(content=content), self.assertRaises(ModelProviderError):
                await self.generate(None, httpx.Response(200, json=payload), "chat_completions", False)

    async def test_responses_nonstream_rejects_incomplete_message_and_details(self):
        cases = [
            {"status": "completed", "output": [{"type": "message", "status": "incomplete", "content": "partial"}]},
            {"output_text": "partial", "incomplete_details": {}},
        ]
        for payload in cases:
            with self.subTest(payload=payload), self.assertRaises(ModelProviderError):
                await self.generate(None, httpx.Response(200, json=payload), streaming=False)

    async def test_stream_error_after_completion_marker_is_not_accepted(self):
        stream = 'data: {"type":"response.output_text.delta","delta":"partial"}\ndata: {"type":"response.completed"}\ndata: {"type":"error"}\n'
        with self.assertRaises(ModelProviderError):
            await self.generate(None, httpx.Response(200, text=stream))

    async def test_chat_stream_usage_only_tail_remains_supported(self):
        events = [{"choices": [{"delta": {"content": "complete"}, "finish_reason": "stop"}]}, {"choices": [], "usage": {"total_tokens": 9}}]
        output, _ = await self.generate(None, httpx.Response(200, text="\n".join("data: " + json.dumps(event) for event in events)), "chat_completions")
        self.assertEqual(output, "complete")

    async def test_nonstream_complete_content_arrays_are_supported(self):
        for api_format in ("responses", "chat_completions"):
            content = [{"type": "output_text" if api_format == "responses" else "text", "text": "complete"}]
            payload = {"status": "completed", "output": [{"type": "message", "status": "completed", "content": content}]} if api_format == "responses" else {"choices": [{"message": {"content": content}, "finish_reason": "stop"}]}
            output, _ = await self.generate(None, httpx.Response(200, json=payload), api_format, False)
            self.assertEqual(output, "complete")

    async def test_invalid_nonstream_json_is_rejected(self):
        with self.assertRaises(ModelProviderError):
            await self.generate(None, httpx.Response(200, content=b'{bad'), streaming=False)

    async def test_transport_disconnect_does_not_return_partial_text(self):
        class BrokenStream(httpx.AsyncByteStream):
            async def __aiter__(self):
                yield b'data: {"type":"response.output_text.delta","delta":"partial"}\n'
                raise httpx.ReadError("connection interrupted")

        with self.assertRaises(httpx.ReadError):
            await self.generate(None, httpx.Response(200, stream=BrokenStream()))


    async def test_multiline_sse_json_and_named_completion_are_supported(self):
        stream = 'event: response.output_text.delta\ndata: {"delta":\ndata: "complete"}\n\nevent: response.completed\ndata: {}\n\n'
        output, _ = await self.generate(None, httpx.Response(200, text=stream))
        self.assertEqual(output, "complete")

    async def test_named_sse_error_cannot_hide_behind_payload_type(self):
        stream = 'data: {"type":"response.output_text.delta","delta":"partial"}\n\nevent: error\ndata: {"type":"response.completed"}\n\ndata: [DONE]'
        with self.assertRaises(ModelProviderError):
            await self.generate(None, httpx.Response(200, text=stream))

    async def test_chat_text_with_tool_or_refusal_delta_is_rejected(self):
        for field in ("tool_calls", "function_call", "refusal"):
            event = {"choices": [{"delta": {"content": "partial", field: "private-provider-detail"}, "finish_reason": "stop"}]}
            with self.subTest(field=field), self.assertRaises(ModelProviderError):
                await self.generate(None, httpx.Response(200, text="data: " + json.dumps(event)), "chat_completions")

    async def test_chat_text_with_tool_or_refusal_message_is_rejected(self):
        for field in ("tool_calls", "function_call", "refusal"):
            payload = {"choices": [{"message": {"content": "partial", field: "private-provider-detail"}, "finish_reason": "stop"}]}
            with self.subTest(field=field), self.assertRaises(ModelProviderError):
                await self.generate(None, httpx.Response(200, json=payload), "chat_completions", False)

    async def test_response_refusal_after_text_is_rejected(self):
        stream = 'data: {"type":"response.output_text.delta","delta":"partial"}\ndata: {"type":"response.refusal.delta","delta":"private-provider-detail"}\ndata: [DONE]'
        with self.assertRaises(ModelProviderError):
            await self.generate(None, httpx.Response(200, text=stream))

    async def test_unfinished_sse_json_is_rejected_at_boundary_and_eof(self):
        for tail in ("", "\n", "\n\n", "\nevent: response.completed", "\ndata: [DONE]"):
            with self.subTest(tail=tail), self.assertRaises(ModelProviderError):
                await self.generate(None, httpx.Response(200, text='data: {"partial":' + tail))


    async def test_responses_empty_delta_does_not_hide_completed_text(self):
        events = [{"type": "response.output_text.delta", "delta": ""}, {"type": "response.completed", "response": {"output_text": "complete"}}]
        output, _ = await self.generate(None, httpx.Response(200, text="\n".join("data: " + json.dumps(event) for event in events)))
        self.assertEqual(output, "complete")

    async def test_responses_done_cannot_hide_incomplete_message_item(self):
        events = [{"type": "response.output_text.delta", "delta": "partial"}, {"type": "response.output_item.done", "item": {"type": "message", "status": "incomplete", "content": "partial"}}]
        stream = "\n".join("data: " + json.dumps(event) for event in events) + "\ndata: [DONE]"
        with self.assertRaises(ModelProviderError):
            await self.generate(None, httpx.Response(200, text=stream))

    async def test_stream_bytes_can_split_json_and_unicode_without_losing_text(self):
        class SplitStream(httpx.AsyncByteStream):
            async def __aiter__(self):
                data = 'data: {"type":"response.output_text.delta","delta":"月光"}\n\ndata: {"type":"response.completed"}\n\n'.encode()
                for offset in range(0, len(data), 7):
                    yield data[offset:offset + 7]

        output, _ = await self.generate(None, httpx.Response(200, stream=SplitStream()))
        self.assertEqual(output, "月光")


if __name__ == "__main__":
    unittest.main()
