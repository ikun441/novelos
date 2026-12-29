MAX_SESSION_OUTPUTS = 8
MAX_SESSION_OUTPUT_CHARACTERS = 16000
MAX_SINGLE_SESSION_OUTPUT_CHARACTERS = 4000


def bounded_session_outputs(outputs, *, enabled=True):
    if type(enabled) is not bool:
        raise ValueError("协作会话参考开关无效。")
    if not isinstance(outputs, list) or any(
        not isinstance(item, dict) or not isinstance(item.get("agent"), str)
        or not isinstance(item.get("output"), str)
        for item in outputs
    ):
        raise ValueError("协作上游产物格式无效。")
    if not enabled:
        return [], {"included_count": 0, "omitted_count": 0, "truncated_count": 0, "output_characters": 0, "disabled": True}
    selected = outputs[-MAX_SESSION_OUTPUTS:]
    allowance = min(MAX_SINGLE_SESSION_OUTPUT_CHARACTERS, MAX_SESSION_OUTPUT_CHARACTERS // max(1, len(selected)))
    included = []
    truncated = 0
    for item in selected:
        bounded = {"agent": item["agent"], "output": item["output"][:allowance]}
        if len(item["output"]) > allowance:
            bounded["truncated"] = True
            truncated += 1
        included.append(bounded)
    return included, {
        "included_count": len(included),
        "omitted_count": len(outputs) - len(included),
        "truncated_count": truncated,
        "output_characters": sum(len(item["output"]) for item in included),
    }
