"""Agent Skill manifest 与调用 envelope 的标准库契约校验。"""

from __future__ import annotations

import uuid as _skill_uuid


def _skill_schema_type(value, expected):
    if isinstance(expected, list):
        return any(_skill_schema_type(value, item) for item in expected)
    if expected == "object":
        return isinstance(value, dict)
    if expected == "array":
        return isinstance(value, list)
    if expected == "string":
        return isinstance(value, str)
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "null":
        return value is None
    return True


def _validate_skill_schema(value, schema, path="params"):
    if not isinstance(schema, dict):
        raise ValueError(f"Skill Schema 无效: {path}")
    if "enum" in schema and value not in schema["enum"]:
        raise ValueError(f"Skill 参数不在允许值内: {path}")
    expected = schema.get("type")
    if expected and not _skill_schema_type(value, expected):
        raise ValueError(f"Skill 参数类型无效: {path}")
    if isinstance(value, dict):
        properties = schema.get("properties") or {}
        for key in schema.get("required") or []:
            if key not in value:
                raise ValueError(f"Skill 参数缺少必填字段: {path}.{key}")
        if schema.get("additionalProperties") is False:
            unknown = [key for key in value if key not in properties]
            if unknown:
                raise ValueError(f"Skill 参数包含未知字段: {path}.{unknown[0]}")
        for key, child in value.items():
            if key in properties:
                _validate_skill_schema(child, properties[key], f"{path}.{key}")
    elif isinstance(value, list):
        if schema.get("minItems") is not None and len(value) < int(schema["minItems"]):
            raise ValueError(f"Skill 参数数组过短: {path}")
        if schema.get("maxItems") is not None and len(value) > int(schema["maxItems"]):
            raise ValueError(f"Skill 参数数组过长: {path}")
        if schema.get("items"):
            for index, item in enumerate(value):
                _validate_skill_schema(item, schema["items"], f"{path}[{index}]")
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        if schema.get("minimum") is not None and value < schema["minimum"]:
            raise ValueError(f"Skill 参数小于最小值: {path}")
        if schema.get("maximum") is not None and value > schema["maximum"]:
            raise ValueError(f"Skill 参数超过最大值: {path}")


def validate_skill_call(value, manifest_loader):
    if not isinstance(value, dict):
        raise ValueError("Skill call 必须是对象")
    unknown = set(value) - {"skill", "action", "params"}
    if unknown:
        field = next(iter(unknown))
        if field in {"requestId", "userContext", "sessionId", "ownerUserId"}:
            raise ValueError(f"Skill call 不允许模型提交 {field}")
        raise ValueError(f"Skill call 包含未知字段: {field}")
    skill = str(value.get("skill") or "").strip()
    action = str(value.get("action") or "").strip()
    params = value.get("params")
    if not skill or not action or not isinstance(params, dict):
        raise ValueError("Skill call 必须包含 skill、action 和对象 params")
    manifest = manifest_loader(skill)
    if not manifest.get("agentInvocable", True):
        raise ValueError(f"Skill 不允许 Agent 调用: {skill}")
    action_spec = (manifest.get("actions") or {}).get(action)
    if not isinstance(action_spec, dict):
        raise ValueError(f"Skill action 不存在: {skill}.{action}")
    _validate_skill_schema(params, action_spec.get("inputSchema") or {"type": "object"})
    return {"skill": skill, "action": action, "params": params}


def build_skill_call(skill, action, params, *, manifest_loader, session_id="", owner_user_id=None, channel="web", page_context=None, selected_video_ids=None):
    validated = validate_skill_call({"skill": skill, "action": action, "params": params}, manifest_loader)
    return {
        "schemaVersion": "skill-call-v1",
        "requestId": _skill_uuid.uuid4().hex,
        **validated,
        "userContext": {
            "channel": str(channel or "web"),
            "sessionId": str(session_id or ""),
            "ownerUserId": owner_user_id,
            "pageContext": page_context if isinstance(page_context, dict) else {},
            "selectedVideoIds": list(selected_video_ids or []),
        },
    }
