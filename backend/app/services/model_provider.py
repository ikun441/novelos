"""OpenAI-compatible adapters for text and streaming generation."""
import json

import httpx


class ModelProviderError(ValueError):
    """Raised when a provider returns no usable text output."""


def _content_text(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(
            item.get("text", "")
            for item in content
            if isinstance(item, dict) and item.get("type") in ("text", "output_text")
        )
    return ""


def _response_text(payload: dict, api_format: str) -> str:
    if api_format == "responses":
        direct_text = payload.get("output_text")
        if isinstance(direct_text, str):
            return direct_text
        return "".join(
            _content_text(item.get("content", []))
            for item in payload.get("output", [])
            if isinstance(item, dict) and item.get("type") == "message"
        )

    choices = payload.get("choices")
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        return ""
    message = choices[0].get("message", {})
    return _content_text(message.get("content")) if isinstance(message, dict) else ""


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
            provider_error = None
            async for line in response.aiter_lines():
                if not line.startswith("data: "):
                    continue
                event_data = line[6:]
                if event_data == "[DONE]":
                    break
                try:
                    event = json.loads(event_data)
                except json.JSONDecodeError:
                    continue

                event_type = event.get("type")
                if endpoint == "/responses":
                    if event_type == "response.output_text.delta":
                        fragments.append(event.get("delta", ""))
                    elif event_type in ("error", "response.failed"):
                        provider_error = True
                elif event_type == "error":
                    provider_error = True
                else:
                    choices = event.get("choices", [])
                    if choices and isinstance(choices[0], dict):
                        delta = choices[0].get("delta", {})
                        if isinstance(delta, dict):
                            fragments.append(_content_text(delta.get("content")))

            if provider_error:
                raise ModelProviderError("模型服务未能完成本次请求。")
            output = "".join(fragments)
        else:
            payload_response = await response.aread()
            try:
                output = _response_text(json.loads(payload_response), settings["api_format"])
            except (json.JSONDecodeError, TypeError, AttributeError):
                raise ModelProviderError("模型服务返回了无法识别的响应。") from None

    if not output.strip():
        raise ModelProviderError("模型服务没有返回可用的文本。")
    return output.strip()
