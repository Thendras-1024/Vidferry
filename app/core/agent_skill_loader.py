"""Agent skill 元数据扫描与受限按需读取。"""

from __future__ import annotations

import json as _skill_json
import re as _skill_re
from pathlib import Path as _SkillPath

from app.core.agent_skill_contract import build_skill_call as _build_skill_call_contract
from app.core.agent_skill_contract import validate_skill_call as _validate_skill_call_contract


_AGENT_SKILL_NAME_RE = _skill_re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
_AGENT_SKILL_MAX_BYTES = 128 * 1024
_AGENT_SKILL_REFERENCE_MAX_BYTES = 128 * 1024
_AGENT_SKILL_SCAN_CACHE = {"root": "", "catalog": None}


class AgentSkillError(ValueError):
    pass


def _agent_skills_root():
    return (_SkillPath(BASE_DIR) / "skills").resolve()


def _read_limited_utf8(path, max_bytes):
    try:
        size = path.stat().st_size
    except OSError as exc:
        raise AgentSkillError(f"Skill 文件不可读取: {path.name}") from exc
    if size > max_bytes:
        raise AgentSkillError(f"Skill 文件超过 {max_bytes} 字节限制: {path.name}")
    try:
        return path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as exc:
        raise AgentSkillError(f"Skill 文件必须使用 UTF-8: {path.name}") from exc


def _parse_agent_skill_document(path):
    text = _read_limited_utf8(path, _AGENT_SKILL_MAX_BYTES)
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        raise AgentSkillError(f"Skill 缺少 YAML frontmatter: {path.name}")
    try:
        end = next(index for index, line in enumerate(lines[1:], start=1) if line.strip() == "---")
    except StopIteration as exc:
        raise AgentSkillError(f"Skill frontmatter 未闭合: {path.name}") from exc
    metadata = {}
    for line in lines[1:end]:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if ":" not in line:
            raise AgentSkillError(f"Skill frontmatter 字段无效: {path.name}")
        key, value = line.split(":", 1)
        metadata[key.strip()] = value.strip().strip('"\'')
    name = metadata.get("name", "")
    description = metadata.get("description", "")
    if not _AGENT_SKILL_NAME_RE.fullmatch(name):
        raise AgentSkillError(f"Skill name 格式无效: {name or path.parent.name}")
    if not description:
        raise AgentSkillError(f"Skill description 不能为空: {name}")
    body = "\n".join(lines[end + 1:]).strip()
    return {
        "name": name,
        "description": description,
        "agentInvocable": metadata.get("agentInvocable"),
        "body": body,
        "text": text,
    }


def _parse_agent_skill_manifest(path, document):
    manifest_path = path.parent / "skill.json"
    manifest = {
        "schemaVersion": "skill-manifest-legacy",
        "name": document["name"],
        "agentInvocable": True,
        "domain": "",
        "description": document["description"],
        "useWhen": [],
        "avoidWhen": [],
        "actions": {},
    }
    if manifest_path.is_file():
        raw = _read_limited_utf8(manifest_path, _AGENT_SKILL_MAX_BYTES)
        try:
            loaded = _skill_json.loads(raw)
        except ValueError as exc:
            raise AgentSkillError(f"Skill manifest JSON 无效: {path.parent.name}") from exc
        if not isinstance(loaded, dict):
            raise AgentSkillError(f"Skill manifest 必须是对象: {path.parent.name}")
        manifest.update(loaded)
    frontmatter_invocable = document.get("agentInvocable")
    if frontmatter_invocable is not None:
        manifest["agentInvocable"] = str(frontmatter_invocable).strip().lower() not in {"false", "0", "no"}
    if manifest.get("name") != document["name"]:
        raise AgentSkillError(f"Skill manifest name 不匹配: {document['name']}")
    if manifest.get("schemaVersion") not in {"skill-manifest-v1", "skill-manifest-legacy"}:
        raise AgentSkillError(f"Skill manifest schemaVersion 不支持: {document['name']}")
    if not isinstance(manifest.get("agentInvocable"), bool):
        raise AgentSkillError(f"Skill agentInvocable 必须是布尔值: {document['name']}")
    if not isinstance(manifest.get("actions"), dict):
        raise AgentSkillError(f"Skill actions 必须是对象: {document['name']}")
    if manifest.get("agentInvocable") and manifest.get("schemaVersion") == "skill-manifest-v1" and not manifest["actions"]:
        raise AgentSkillError(f"Agent Skill actions 不能为空: {document['name']}")
    for action_name, action in manifest["actions"].items():
        if not _skill_re.fullmatch(r"^[a-z0-9][a-z0-9_-]{0,63}$", str(action_name)):
            raise AgentSkillError(f"Skill action name 格式无效: {document['name']}.{action_name}")
        if not isinstance(action, dict):
            raise AgentSkillError(f"Skill action 必须是对象: {document['name']}.{action_name}")
        if not isinstance(action.get("inputSchema", {}), dict):
            raise AgentSkillError(f"Skill action inputSchema 必须是对象: {document['name']}.{action_name}")
        if not isinstance(action.get("allowedTools", []), list):
            raise AgentSkillError(f"Skill action allowedTools 必须是数组: {document['name']}.{action_name}")
        confirmation = action.get("confirmation", "none")
        if confirmation not in {"none", "proposal", "confirm"}:
            raise AgentSkillError(f"Skill action confirmation 无效: {document['name']}.{action_name}")
    if not isinstance(manifest.get("useWhen", []), list) or not isinstance(manifest.get("avoidWhen", []), list):
        raise AgentSkillError(f"Skill useWhen / avoidWhen 必须是数组: {document['name']}")
    manifest["description"] = str(manifest.get("description") or document["description"]).strip()
    return manifest


def _scan_agent_skills():
    root = _agent_skills_root()
    cache_key = str(root)
    if _AGENT_SKILL_SCAN_CACHE["root"] == cache_key and _AGENT_SKILL_SCAN_CACHE["catalog"] is not None:
        return _AGENT_SKILL_SCAN_CACHE["catalog"]
    if not root.is_dir():
        return {}
    catalog = {}
    for skill_file in sorted(root.glob("*/SKILL.md")):
        resolved = skill_file.resolve()
        if not resolved.is_relative_to(root):
            raise AgentSkillError("Skill 路径越过 skills 目录边界")
        item = _parse_agent_skill_document(resolved)
        item["manifest"] = _parse_agent_skill_manifest(resolved, item)
        if item["name"] in catalog:
            raise AgentSkillError(f"Skill name 重复: {item['name']}")
        catalog[item["name"]] = {**item, "dir": resolved.parent}
    _AGENT_SKILL_SCAN_CACHE.update({"root": cache_key, "catalog": catalog})
    return catalog


def list_agent_skills():
    return [
        {"name": item["name"], "description": item["manifest"].get("description") or item["description"]}
        for item in _scan_agent_skills().values()
        if item["manifest"].get("agentInvocable", True)
    ]


def list_agent_skill_catalog():
    """返回渐进式披露所需的 Skill 元数据，不加载正文。"""
    catalog = []
    for item in _scan_agent_skills().values():
        manifest = item["manifest"]
        if not manifest.get("agentInvocable", True):
            continue
        catalog.append({
            "name": item["name"],
            "domain": manifest.get("domain") or "",
            "description": manifest.get("description") or item["description"],
            "useWhen": list(manifest.get("useWhen") or []),
            "avoidWhen": list(manifest.get("avoidWhen") or []),
            "actions": {
                name: {
                    "description": str(action.get("description") or ""),
                    "readOnly": bool(action.get("readOnly", True)),
                    "confirmation": action.get("confirmation", "none"),
                }
                for name, action in (manifest.get("actions") or {}).items()
            },
        })
    return catalog


def get_agent_skill_manifest(name):
    name = str(name or "").strip()
    if not _AGENT_SKILL_NAME_RE.fullmatch(name):
        raise AgentSkillError("Skill name 格式无效")
    item = _scan_agent_skills().get(name)
    if not item:
        raise AgentSkillError(f"Skill 不存在: {name}")
    return dict(item["manifest"])


def validate_skill_call(value):
    """校验模型可提交的最小 Skill call；拒绝身份和页面上下文字段。"""
    return _validate_skill_call_contract(value, get_agent_skill_manifest)


def build_agent_skill_call(skill, action, params, *, session_id="", page_context=None, selected_video_ids=None):
    """由服务端补齐受信任调用字段，模型不能控制 userContext。"""
    return _build_skill_call_contract(
        skill,
        action,
        params,
        manifest_loader=get_agent_skill_manifest,
        session_id=session_id,
        owner_user_id=_agent_current_user_id(),
        page_context=page_context,
        selected_video_ids=selected_video_ids,
    )


def load_skill(name):
    name = str(name or "").strip()
    if not _AGENT_SKILL_NAME_RE.fullmatch(name):
        raise AgentSkillError("Skill name 格式无效")
    item = _scan_agent_skills().get(name)
    if not item:
        raise AgentSkillError(f"Skill 不存在: {name}")
    return {
        "name": name,
        "description": item["manifest"].get("description") or item["description"],
        "manifest": dict(item["manifest"]),
        "instructions": item["body"],
    }


def read_skill_reference(name, path):
    name = str(name or "").strip()
    relative = _SkillPath(str(path or ""))
    if relative.is_absolute() or len(relative.parts) != 2 or relative.parts[0] != "references":
        raise AgentSkillError("只允许读取 references/*.md")
    if relative.suffix.lower() != ".md" or any(part in {"", ".", ".."} for part in relative.parts):
        raise AgentSkillError("Skill reference 路径无效")
    item = _scan_agent_skills().get(name)
    if not item:
        raise AgentSkillError(f"Skill 不存在: {name}")
    target = (item["dir"] / relative).resolve()
    reference_root = (item["dir"] / "references").resolve()
    if not target.is_relative_to(reference_root) or not target.is_file():
        raise AgentSkillError("Skill reference 不存在或越过目录边界")
    return {"name": name, "path": relative.as_posix(), "content": _read_limited_utf8(target, _AGENT_SKILL_REFERENCE_MAX_BYTES)}
