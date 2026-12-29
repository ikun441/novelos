"""Resolve non-secret model routing and the recipient shown on a memory grant."""
import os
from urllib.parse import urlsplit

from backend.app.services.agent_configuration import configuration_digest


def workspace_destination(values):
    return {
        "base_url": os.getenv("OPENAI_BASE_URL") or values.get("base_url", "https://openminds.one/v1"),
        "model": os.getenv("OPENAI_MODEL") or values.get("model", "gpt-6.1-sol"),
        "api_format": os.getenv("OPENAI_API_FORMAT") or values.get("api_format", "responses"),
    }


def memory_recipient(novel_id, profile_id, provider_id, model_override, destination):
    if not isinstance(destination, dict):
        return None
    address = destination.get("base_url")
    model = model_override or destination.get("model")
    api_format = destination.get("api_format")
    if (not isinstance(address, str) or not 1 <= len(address) <= 2048
            or not isinstance(model, str) or not model.strip() or len(model) > 120
            or api_format not in ("responses", "chat_completions")
            or any(character.isspace() or not character.isprintable() for character in address)
            or not model.isprintable() or any(character in address for character in "?#\\")):
        return None
    try:
        parsed = urlsplit(address)
        if (parsed.scheme not in ("https", "http") or not parsed.hostname or "@" in parsed.netloc
                or "%" in parsed.netloc or parsed.netloc.endswith(":") or parsed.port == 0
                or any(character in parsed.netloc for character in "<>^|")):
            return None
    except ValueError:
        return None
    return {
        "origin": f"{parsed.scheme}://{parsed.netloc}", "model": model, "api_format": api_format,
        "digest": configuration_digest([
            novel_id, profile_id, provider_id, address.rstrip("/"), model, api_format,
        ]),
    }
