import json

from fastapi import HTTPException

from backend.app.services.workflow_access import CONNECTION_FIELDS


def assigned_profiles(work, novel_id, assignments):
    profiles = {}
    for profile_id in set(assignments.values()):
        profile = work.agents.get(profile_id, novel_id)
        if not profile.enabled:
            raise HTTPException(409, "蓝图使用的 Agent 已停用，请调整阶段分工。")
        profiles[profile_id] = work.agents.view(profile)
    return profiles


def resolve_profiles(work, blueprint, settings_data, secrets, *, expected=None):
    assignments = json.loads(blueprint.profiles_json)
    profiles = assigned_profiles(work, blueprint.novel_id, assignments)
    connections = {}
    snapshots = {}
    defaults = None
    for profile_id, profile in profiles.items():
        provider_id = profile["provider_id"]
        snapshot = {"revision": profile["revision"], "provider_id": provider_id}
        if provider_id:
            provider = work.providers.view(work.providers.get(provider_id))
            settings = {key: provider[key] for key in CONNECTION_FIELDS}
            settings["api_key"] = secrets.get_for_reference("agent-provider-" + provider_id)
            snapshot["provider_revision"] = provider["revision"]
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
    if expected is not None and grants != expected:
        raise HTTPException(409, "蓝图使用的 Agent 或模型配置已变化，请重新生成。")
    return profiles, connections, grants
