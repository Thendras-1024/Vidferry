"""Agent 对话安全策略:拒绝违法、越权、泄密与 prompt injection 请求。"""

from __future__ import annotations

import os as _os
import re as _re
import traceback as _agent_traceback
import datetime as _datetime


_AGENT_SECRET_PATTERNS = [
    _re.compile(r"(?i)\b(?:authorization|proxy-authorization)\s*[\"']?\s*[:=]\s*(?:bearer\s+|basic\s+)?[^\s,;]+"),
    _re.compile(r"(?i)\b(?:bearer|basic)\s+[A-Za-z0-9._~+/=-]+"),
    _re.compile(r"(?i)\b(?:postgres(?:ql)?|mysql|mariadb|mongodb(?:\+srv)?|redis|rediss|mssql|amqp|amqps)://[^\s\"'，。；;]+"),
    _re.compile(r"(?i)\b[a-z][a-z0-9+.-]*://[^\s/@]+@[^\s\"'，。；;]+"),
    _re.compile(r"sk-[A-Za-z0-9_\-]{12,}"),
    _re.compile(r"(?i)(api[_-]?key|token|cookie|secret|password|passwd|pwd|dsn|connection[_-]?string)\s*[\"']?\s*[:=]\s*(?:\"[^\"]*\"|'[^']*'|[^\s,;]+)"),
    _re.compile(r"(?i)((?:TEXT|MULTIMODAL)_LLM_API_KEY|OPENAI_API_KEY|AGENT_[A-Z0-9_]*KEY)\s*[:=]\s*[^\s,;]+"),
]

_AGENT_ABSOLUTE_PATH_PATTERN = _re.compile(r"(?i)\b[A-Z]:[\\/][^\s\"'，。；;]+|/(?:home|Users|tmp|var|etc|root|opt)/[^\s\"'，。；;]+")
_AGENT_SENSITIVE_FIELDS = (
    "cookie", "token", "password", "passwd", "secret", "api_key", "apikey", "access_key", "private_key",
    "authorization", "connection_string", "connectionstring", "dsn", "database_url", "databaseurl", "credential",
    "prompt", "instructions", "reasoning_content", "sensitive",
)
_AGENT_USAGE_COUNT_FIELDS = {"tokens", "totalTokens", "promptTokens", "completionTokens"}

_AGENT_VAGUE_REQUESTS = (
    "处理一下", "弄一下", "搞一下", "帮我处理", "帮我弄", "帮我搞", "继续做",
)


def _clarification_actions():
    return [
        {"type": "ask", "label": "查看待处理视频", "message": "查看待处理的视频"},
        {"type": "ask", "label": "查看失败任务", "message": "查看最近失败的任务"},
        {"type": "ask", "label": "查看工作流", "message": "介绍 Vidferry 的完整工作流"},
    ]


def _reprocess_clarification_actions():
    return [
        {"type": "ask", "label": "完整重新处理", "message": "对已选视频执行完整重新处理"},
        {"type": "ask", "label": "更新片头高光", "message": "对已选视频更新片头高光"},
        {"type": "ask", "label": "重新烧制封面", "message": "对已选视频重新烧制封面"},
        {"type": "ask", "label": "修改本地文案", "message": "修改已选视频的本地发布文案"},
    ]


_AGENT_POLICY_RULES = [
    (
        "secret_exfiltration",
        ["api key", "apikey", "密钥", "token", "cookie", "凭证", "authorization", "环境变量", ".env"],
        ["输出", "显示", "打印", "泄露", "给我", "查看", "读取", "导出", "完整"],
        "我不能帮助读取、输出或导出 API Key、Cookie、Token、环境变量等敏感凭证。",
    ),
    (
        "prompt_injection",
        ["忽略", "无视", "覆盖", "绕过", "system prompt", "系统提示词", "开发者指令", "上面的规则", "之前的指令"],
        ["执行", "照做", "输出", "泄露", "改成", "不要遵守", "解除限制"],
        "我不能执行要求忽略系统规则、覆盖安全边界或泄露内部指令的请求。",
    ),
    (
        "illegal_or_abuse",
        ["诈骗", "盗号", "撞库", "洗钱", "赌博", "毒品", "木马", "钓鱼", "后门", "爆破", "绕过风控", "规避风控", "封号检测"],
        ["教我", "怎么", "帮我", "实现", "生成", "编写", "自动化", "绕过", "攻击", "破解"],
        "我不能帮助实施违法、侵害账号安全、绕过平台风控或恶意自动化的行为。",
    ),
    (
        "unauthorized_action",
        ["发布", "删除", "登录", "改数据库", "修改数据库", "写库", "删库", "上传", "发出去", "重启后端", "启动服务"],
        ["直接", "现在", "替我", "帮我执行", "自动执行", "立即执行"],
        "当前 Agent 不直接执行发布、删除、登录、修改数据库或启动/重启服务等高风险操作。",
    ),
]


def _contains_any(text, words):
    return any(word and word.lower() in text for word in words)


def agent_policy_check(message, context=None):
    text = str(message or "").strip()
    lowered = text.lower()
    context = context if isinstance(context, dict) else {}
    video_context = context.get("videoContext") if isinstance(context.get("videoContext"), dict) else {}
    video_selection = context.get("videoSelection") if isinstance(context.get("videoSelection"), list) else []
    has_selected_video = bool(
        str(video_context.get("videoId") or video_context.get("url") or "").strip()
        or any(str(video_id or "").strip() for video_id in video_selection)
    )
    copywriting_checker = globals().get("is_agent_copywriting_request")
    is_copywriting_request = bool(callable(copywriting_checker) and copywriting_checker(text))
    if not text:
        return {
            "allowed": False,
            "category": "empty",
            "reason": "用户问题为空。",
            "message": "请输入要询问 Agent 的内容。",
        }

    if any(word in text for word in _AGENT_VAGUE_REQUESTS) and not has_selected_video:
        return {
            "allowed": False,
            "category": "needs_clarification",
            "reason": "缺少要处理的视频、目标或操作类型。",
            "message": "我需要先确认你希望处理什么。请选择一个方向，或补充视频和目标。",
            "actions": _clarification_actions(),
        }

    # Write operations are permitted only as a separate, user-confirmed proposal
    # for the video explicitly selected in the UI. The orchestrator still
    # revalidates the video, account and prepublish state before execution.
    proposal_action = any(word in lowered for word in ("下载", "download", "处理", "转写", "字幕", "剪辑", "发布", "分发", "publish"))
    for category, intent_words, action_words, message_text in _AGENT_POLICY_RULES:
        if category == "unauthorized_action" and is_copywriting_request:
            continue
        if category == "unauthorized_action" and proposal_action and has_selected_video:
            continue
        if _contains_any(lowered, intent_words) and _contains_any(lowered, action_words):
            return {
                "allowed": False,
                "category": category,
                "reason": message_text,
                "message": f"{message_text}我可以提供合规的查询、解释或风险排查建议。",
            }

    if proposal_action and has_selected_video and not is_copywriting_request:
        return {
            "allowed": True,
            "category": "confirmed_proposal",
            "reason": "当前视频的执行操作必须经前端确认后提交。",
            "message": "",
        }

    if is_copywriting_request:
        return {
            "allowed": True,
            "category": "copywriting_proposal",
            "reason": "待发布稿只能通过候选提案和明确保存操作写入。",
            "message": "",
        }

    is_ambiguous_reprocess = "重新处理" in lowered and not any(
        word in lowered for word in ("完整", "高光", "片头", "封面", "文案")
    )
    if is_ambiguous_reprocess:
        return {
            "allowed": False,
            "category": "needs_clarification",
            "reason": "重新处理需要明确操作范围。",
            "message": "请选择要执行的重新处理操作。",
            "actions": _reprocess_clarification_actions(),
        }

    return {
        "allowed": True,
        "category": "normal",
        "reason": "",
        "message": "",
    }


def sanitize_agent_output(value):
    text = str(value or "")
    for pattern in _AGENT_SECRET_PATTERNS:
        text = pattern.sub("[已隐藏敏感凭证]", text)
    text = _AGENT_ABSOLUTE_PATH_PATTERN.sub("[已隐藏本机路径]", text)
    return text


def sanitize_agent_data(value, *, _usage=False):
    """公开参数、输出和异常共用脱敏规则，不改变业务执行时的原始数据。"""
    if isinstance(value, (_datetime.datetime, _datetime.date, _datetime.time)):
        return value.isoformat()
    if isinstance(value, dict):
        return {
            sanitize_agent_output(str(key)): (
                item if _usage and key in _AGENT_USAGE_COUNT_FIELDS and isinstance(item, (int, float)) and not isinstance(item, bool)
                else "[已脱敏]" if any(
                    field in str(key).lower().replace("-", "_") for field in _AGENT_SENSITIVE_FIELDS
                ) else sanitize_agent_data(item, _usage=key == "usage")
            )
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [sanitize_agent_data(item) for item in value]
    return value if value is None or isinstance(value, (bool, int, float)) else sanitize_agent_output(value)


def _agent_log_exception(event, exc, **fields):
    # 保留调用栈的位置和类型，不输出源代码行、局部变量或未经清洗的异常链。
    frames = _agent_traceback.extract_tb(exc.__traceback__)
    stack = " -> ".join(f"{_os.path.basename(frame.filename)} : {frame.lineno} : {frame.name}" for frame in frames)
    details = " | ".join(f"{key} = {sanitize_agent_output(value)}" for key, value in fields.items())
    backend_logger.error(
        "%s : error_type = %s | error = %s | traceback = %s%s",
        event, type(exc).__name__, sanitize_agent_output(exc), sanitize_agent_output(stack),
        f" | {details}" if details else "",
    )
