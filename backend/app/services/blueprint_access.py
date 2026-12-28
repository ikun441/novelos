import json

from fastapi import HTTPException
from pydantic import TypeAdapter, ValidationError

from backend.app.schemas.blueprints import Assignments
from backend.app.services.agent_configuration import configuration_digest
from backend.app.services.workflow_access import CONNECTION_FIELDS

_assignments = TypeAdapter(Assignments)


def stored_grants(raw):
    try:
        grants = json.loads(raw)
        if not isinstance(grants, dict):
            raise ValueError("Invalid blueprint grants")
        return grants
    except (ValueError, TypeError, RecursionError):
        raise HTTPException(409, "蓝图授权快照已损坏，请检查后新建运行。") from None


def assigned_profiles(work, novel_id, assignments):
    profiles = {}
    for profile_id in set(assignments.values()):
        profile = work.agents.get(profile_id, novel_id)
        if not profile.enabled:
            raise HTTPException(409, "蓝图使用的 Agent 已停用，请调整阶段分工。")
        profiles[profile_id] = work.agents.view(profile, include_avatar=False)
    return profiles


def resolve_profiles(work, blueprint, settings_data, secrets, *, expected=None):
    try:
        assignments = _assignments.validate_json(blueprint.profiles_json, strict=True)
    except ValidationError:
        raise HTTPException(409, "请先为蓝图的六个阶段重新分配 Agent，再确认生成。") from None
    profiles = assigned_profiles(work, blueprint.novel_id, assignments)
    connections = {}
    snapshots = {}
    defaults = None
    for profile_id, profile in profiles.items():
        provider_id = profile["provider_id"]
        snapshot = {
            "revision": profile["revision"], "provider_id": provider_id,
            "profile_configuration": configuration_digest(profile),
        }
        if provider_id:
            provider = work.providers.view(work.providers.get(provider_id))
            settings = {key: provider[key] for key in CONNECTION_FIELDS}
            settings["api_key"] = secrets.get_for_reference("agent-provider-" + provider_id)
            snapshot["provider_revision"] = provider["revision"]
            snapshot["provider_configuration"] = configuration_digest(provider)
        else:
            if defaults is None:
                defaults = settings_data(work.settings.values())
            settings = {key: defaults[key] for key in (*CONNECTION_FIELDS, "api_key")}
            snapshot["defaults"] = {key: settings[key] for key in CONNECTION_FIELDS}
        if profile["model"]:
            settings["model"] = profile["model"]
        if not settings["api_key"]:
            raise HTTPException(409, "蓝图使用的 Agent 尚未配置可用的模型密钥。")
        connections[profile_id] = settings
        snapshots[profile_id] = snapshot
    grants = {"assignments": assignments, "profiles": snapshots}
    if expected is not None and configuration_digest(grants) != configuration_digest(expected):
        raise HTTPException(409, "蓝图使用的 Agent 或模型配置已变化，请重新生成。")
    return profiles, connections, grants
