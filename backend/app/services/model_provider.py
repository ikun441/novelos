"""OpenAI-compatible adapters for text and streaming generation."""
import json

import httpx


class ModelProviderError(ValueError):
    """Raised when a provider returns invalid, incomplete or unusable text."""


def _validate_completion(payload: dict) -> None:
    if payload.get("error") is not None or payload.get("incomplete_details") is not None:
        raise ModelProviderError("模型服务未能完成本次请求。")
    if "status" in payload and payload["status"] != "completed":
        raise ModelProviderError("模型服务返回了未完成的结果，请检查输出上限或服务状态。")


def _chat_choice(payload: dict) -> dict | None:
    choices = payload.get("choices", [])
    if not isinstance(choices, list) or (choices and not isinstance(choices[0], dict)):
        raise ModelProviderError("模型服务返回了无法识别的响应。")
    return choices[0] if choices else None


def _content_text(content) -> str:
    if isinstance(content, str):
        return content
    if content is None:
        return ""
    if not isinstance(content, list):
        raise ModelProviderError("模型服务返回了无法识别的文本内容。")
    fragments = []
    for item in content:
        if not isinstance(item, dict):
            raise ModelProviderError("模型服务返回了无法识别的文本内容。")
        if item.get("type") == "refusal":
            raise ModelProviderError("模型服务拒绝了本次文本生成请求。")
        if item.get("type") in ("text", "output_text"):
            if not isinstance(item.get("text"), str):
                raise ModelProviderError("模型服务返回了无法识别的文本内容。")
            fragments.append(item["text"])
    return "".join(fragments)


def _response_text(payload: dict, api_format: str) -> str:
    if not isinstance(payload, dict):
        raise ModelProviderError("模型服务返回了无法识别的响应。")
    _validate_completion(payload)
    if api_format == "responses":
        output = payload.get("output", [])
        if not isinstance(output, list):
            raise ModelProviderError("模型服务返回了无法识别的响应。")
        fragments = []
        for item in output:
            if not isinstance(item, dict):
                raise ModelProviderError("模型服务返回了无法识别的响应。")
            if item.get("type") == "message":
                _validate_completion(item)
                fragments.append(_content_text(item.get("content")))
        if "output_text" in payload:
            if not isinstance(payload["output_text"], str):
                raise ModelProviderError("模型服务返回了无法识别的文本内容。")
            return payload["output_text"]
        return "".join(fragments)

    choice = _chat_choice(payload)
    if choice is None:
        return ""
    if "finish_reason" in choice and choice["finish_reason"] != "stop":
        raise ModelProviderError("模型服务返回了未完成的文本结果，请检查输出上限或请求格式。")
    message = choice.get("message", {})
    if not isinstance(message, dict):
        raise ModelProviderError("模型服务返回了无法识别的响应。")
    if message.get("refusal") or message.get("tool_calls") or message.get("function_call"):
        raise ModelProviderError("模型服务没有完成本次文本生成。")
    return _content_text(message.get("content"))


async def _stream_events(response: httpx.Response):
    pending: list[str] = []
    event_name = ""
    async for line in response.aiter_lines():
        if not line:
            if pending:
                raise ModelProviderError("模型服务返回了无法识别的流式响应。")
            event_name = ""
            continue
        if line.startswith("event:"):
            if pending:
                raise ModelProviderError("模型服务返回了无法识别的流式响应。")
            event_name = line[6:].strip()
            continue
        if not line.startswith("data:"):
            continue
        data = line[5:].lstrip(" ")
        if not data and not pending:
            continue
        if data.strip() == "[DONE]":
            if pending:
                raise ModelProviderError("模型服务返回了无法识别的流式响应。")
            yield event_name, None
            return
        pending.append(data)
        try:
            event = json.loads("\n".join(pending))
        except json.JSONDecodeError:
            continue
        if not isinstance(event, dict):
            raise ModelProviderError("模型服务返回了无法识别的流式响应。")
        pending.clear()
        yield event_name, event
    if pending:
        raise ModelProviderError("模型服务返回了无法识别的流式响应。")


def _request_payload(
    settings: dict, system_prompt: str, user_prompt: str, max_tokens: int, model_params: dict | None = None,
    images: list[str] | None = None,
) -> tuple[str, dict]:
    model_params = model_params or {}
    api_format = settings["api_format"]
    endpoint = "/responses" if api_format == "responses" else "/chat/completions"
    common = {"model": settings["model"], "stream": settings["streaming"]}
    if settings["streaming"] and api_format == "chat_completions":
        common["stream_options"] = {"include_usage": False}

    user_content: str | list[dict[str, str | dict[str, str]]] = user_prompt
    if api_format == "responses":
        if images:
            user_content = [{"type": "input_text", "text": user_prompt}]
            for image in images:
                user_content.append({"type": "input_image", "image_url": image})
        payload = {
            **common,
            "instructions": system_prompt,
            "input": [{"role": "user", "content": user_content}],
            "max_output_tokens": max_tokens,
            "store": False,
        }
        reasoning_key = "reasoning"
    else:
        if images:
            user_content = [{"type": "text", "text": user_prompt}]
            for image in images:
                user_content.append({"type": "image_url", "image_url": {"url": image}})
        payload = {
            **common,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_content},
            ],
            "max_tokens": max_tokens,
        }
        reasoning_key = "reasoning_effort"
    for key in ("temperature", "top_p"):
        if model_params.get(key) is not None:
            payload[key] = model_params[key]
    if model_params.get("reasoning_effort") is not None:
        payload[reasoning_key] = (
            {"effort": model_params["reasoning_effort"]}
            if api_format == "responses" else model_params["reasoning_effort"]
        )
    return endpoint, payload


async def generate_text(
    client: httpx.AsyncClient,
    settings: dict,
    system_prompt: str,
    user_prompt: str,
    max_tokens: int,
    model_params: dict | None = None,
    images: list[str] | None = None,
) -> str:
    endpoint, payload = _request_payload(settings, system_prompt, user_prompt, max_tokens, model_params, images)
    headers = {"Authorization": f"Bearer {settings['api_key']}"}
    base_url = settings["base_url"].rstrip("/")

    async with client.stream("POST", f"{base_url}{endpoint}", headers=headers, json=payload) as response:
        response.raise_for_status()
        if settings["streaming"]:
            fragments = []
            completed = False
            async for event_name, event in _stream_events(response):
                if event is None:
                    completed = True
                    break
                _validate_completion(event)
                event_type = event.get("type", event_name)
                if not isinstance(event_type, str):
                    raise ModelProviderError("模型服务返回了无法识别的流式响应。")
                failed_types = ("error", "response.failed", "response.incomplete")
                if event_type in failed_types or event_name in failed_types:
                    raise ModelProviderError("模型服务未能完成本次文本生成，请检查输出上限或服务状态。")
                if endpoint == "/responses":
                    if event_type == "response.output_text.delta":
                        if not isinstance(event.get("delta"), str):
                            raise ModelProviderError("模型服务返回了无法识别的文本内容。")
                        fragments.append(event["delta"])
                    elif event_type == "response.output_item.done":
                        item = event.get("item")
                        if not isinstance(item, dict):
                            raise ModelProviderError("模型服务返回了无法识别的响应。")
                        if item.get("type") == "message":
                            _validate_completion(item)
                            _content_text(item.get("content"))
                    elif event_type.startswith("response.refusal."):
                        raise ModelProviderError("模型服务拒绝了本次文本生成请求。")
                    elif event_type == "response.completed":
                        if "response" in event:
                            final_text = _response_text(event["response"], "responses")
                            if not any(fragments):
                                fragments.append(final_text)
                        completed = True
                else:
                    choice = _chat_choice(event)
                    if choice is None:
                        continue
                    reason = choice.get("finish_reason")
                    if reason is not None:
                        if reason != "stop":
                            raise ModelProviderError("模型服务返回了未完成的文本结果，请检查输出上限或请求格式。")
                        completed = True
                    delta = choice.get("delta", {})
                    if not isinstance(delta, dict):
                        raise ModelProviderError("模型服务返回了无法识别的流式响应。")
                    if delta.get("refusal") or delta.get("tool_calls") or delta.get("function_call"):
                        raise ModelProviderError("模型服务没有完成本次文本生成。")
                    fragments.append(_content_text(delta.get("content")))
            if not completed:
                raise ModelProviderError("模型响应在确认完成前中断，请重试；部分文本未作为成果保存。")
            output = "".join(fragments)
        else:
            payload_response = await response.aread()
            try:
                output = _response_text(json.loads(payload_response), settings["api_format"])
            except (json.JSONDecodeError, UnicodeDecodeError, TypeError, AttributeError):
                raise ModelProviderError("模型服务返回了无法识别的响应。") from None

    if not output.strip():
        raise ModelProviderError("模型服务没有返回可用的文本。")
    return output.strip()
