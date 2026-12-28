import hashlib
import json


def agent_instructions(profile):
    instructions = profile["system_prompt"]
    for field, label in (("work_goal", "工作目标"), ("behavior_constraints", "行为约束"), ("output_format", "输出格式")):
        value = profile.get(field, "")
        if value:
            instructions += f"\n\n作者配置的{label}：\n{value}"
    return instructions


def configuration_digest(value):
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(encoded.encode()).hexdigest()
