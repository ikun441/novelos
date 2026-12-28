from backend.app.services.agent_capabilities import validate_capability_values


def _identifier(value):
    if not isinstance(value, str) or not value or len(value) > 120 or value.strip() != value:
        raise ValueError("团队标识无效。")
    return value


def team_dependencies(run):
    try:
        return _team_dependencies(run)
    except (KeyError, TypeError, ValueError, AttributeError) as error:
        raise ValueError("团队成员、任务或依赖快照不一致。") from error


def _team_dependencies(run):
    team = run.get("agent_team")
    tasks = run["tasks"]
    if team is None:
        if any("team_member" in (task.get("_agent_profile_config") or {}) for task in tasks):
            raise ValueError("团队运行缺少快照。")
        return {}
    if not isinstance(team, dict) or not isinstance(tasks, list) or not 1 <= len(tasks) <= 64:
        raise ValueError("团队快照无效。")
    _identifier(team["id"])
    if type(team["revision"]) is not int or team["revision"] < 1:
        raise ValueError("团队版本无效。")
    if type(team.get("team_parallel", False)) is not bool or run.get("team_parallel", False) != team.get("team_parallel", False):
        raise ValueError("团队调度模式无效。")
    members = team["members"]
    if not isinstance(members, list) or len(members) != len(tasks):
        raise ValueError("团队成员数量不符。")
    members_by_id = {_identifier(member["profile_id"]): member for member in members}
    if len(members_by_id) != len(members):
        raise ValueError("团队成员重复。")
    positions = [member["position"] for member in members]
    if any(type(position) is not int for position in positions) or sorted(positions) != list(range(len(members))):
        raise ValueError("团队成员顺序无效。")
    if team.get("leader_profile_id") is not None and team["leader_profile_id"] not in members_by_id:
        raise ValueError("团队负责人不是成员。")
    task_ids: dict[str, str] = {}
    dependencies: dict[str, list[str]] = {}
    for position, task in enumerate(tasks):
        task_id = _identifier(task["id"])
        profile = task["_agent_profile_config"]
        profile_id = _identifier(profile["id"])
        member = members_by_id[profile_id]
        if task_id in dependencies or profile_id in task_ids or type(task["position"]) is not int or task["position"] != position:
            raise ValueError("团队任务重复或顺序无效。")
        if task["role"] != profile["role"] or profile["role"] != member["role"] or profile["name"] != member["name"]:
            raise ValueError("团队任务身份不一致。")
        if type(profile["revision"]) is not int or profile["revision"] < 1:
            raise ValueError("Agent 版本无效。")
        grants = profile["capabilities"]
        if not isinstance(grants, list) or any(not isinstance(grant, str) for grant in grants):
            raise ValueError("Agent 权限快照无效。")
        validate_capability_values(grants)
        if profile["failure_policy"] not in ("stop", "continue", "retry"):
            raise ValueError("Agent 失败策略无效。")
        required_profiles = member["depends_on"]
        if not isinstance(required_profiles, list) or any(_identifier(required) not in task_ids for required in required_profiles):
            raise ValueError("团队依赖不是已排序的上游成员。")
        if len(required_profiles) != len(set(required_profiles)):
            raise ValueError("团队依赖重复。")
        required_tasks = [task_ids[required] for required in required_profiles]
        if profile["team_member"] != {
            "responsibility": member["responsibility"], "position": member["position"],
            "depends_on_profile_ids": required_profiles, "depends_on_task_ids": required_tasks,
        }:
            raise ValueError("团队职责或任务依赖不一致。")
        dependencies[task_id] = required_tasks
        task_ids[profile_id] = task_id
    return dependencies


def validate_team_recovery_state(run, dependencies):
    tasks = {task["id"]: task for task in run["tasks"]}
    for task in run["tasks"]:
        parents = [tasks[required] for required in dependencies[task["id"]]]
        if task["status"] in ("completed", "failed") and any(parent["status"] != "completed" for parent in parents):
            raise ValueError("已执行任务的依赖尚未成功。")
        if task["status"] == "skipped" and not any(parent["status"] in ("failed", "skipped") for parent in parents):
            raise ValueError("跳过任务缺少失败依赖。")
