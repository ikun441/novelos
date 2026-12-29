from collections.abc import Iterable

from fastapi import HTTPException

from backend.app.services.agent_capabilities import profile_capabilities, story_capabilities


def _access(profile: dict, required: dict[str, str]) -> set[str]:
    grants = profile_capabilities(profile)
    return (grants | story_capabilities(grants)).intersection(required)


def freeze_readers(snapshots: Iterable[dict], provider_ids: set[str] | frozenset[str], workspace_key: bool,
                   expected: dict[str, int] | None, *, flag: str, label: str, required: dict[str, str]) -> dict[str, int]:
    recipients = {}
    covered: set[str] = set()
    for profile in snapshots:
        provider = profile["provider"]
        has_model = provider["id"] in provider_ids if provider else workspace_key
        access = _access(profile, required)
        profile[flag] = has_model and bool(access)
        if profile[flag]:
            recipients[profile["id"]] = profile["revision"]
            covered.update(access)
    missing = [title for grant, title in required.items() if grant not in covered]
    if missing:
        raise HTTPException(403, f"未发送{label}：没有同时配置可用模型密钥且获准读取{'、'.join(missing)}的参与档案。")
    if expected is not None and expected != recipients:
        raise HTTPException(409, f"{label}接收档案或版本已变化，请刷新并核对接收范围。")
    return recipients


def check_readers(tasks: list[dict], recipients: dict | None, *, flag: str, required: dict[str, str]) -> None:
    if (not isinstance(recipients, dict) or not recipients
            or any(type(revision) is not int or revision < 1 for revision in recipients.values())):
        raise ValueError("接收档案修订不完整。")
    covered: set[str] = set()
    actual = {}
    for task in tasks:
        profile = task.get("_agent_profile_config")
        if profile is None:
            continue
        if profile.get(flag) is not (profile["id"] in recipients):
            raise ValueError("资料接收范围未冻结。")
        if profile[flag]:
            access = _access(profile, required)
            if not access or type(profile["revision"]) is not int:
                raise ValueError("资料接收范围已变化。")
            actual[profile["id"]] = profile["revision"]
            covered.update(access)
    if actual != recipients or set(required) != covered:
        raise ValueError("资料缺少有效的接收档案。")
