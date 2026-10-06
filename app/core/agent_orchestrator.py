"""Agent 对话编排:ReAct 查询工具、受控提案与安全回答生成。"""


from __future__ import annotations

import json as _json
import logging as _logging
import re as _re
import secrets as _secrets
import threading as _threading
import time as _time
import datetime as _datetime
from contextlib import contextmanager as _contextmanager
from contextvars import ContextVar as _ContextVar
from typing import TypedDict

from app.core.llm_harness import call_json_contract, stream_text_completion, validate_agent_action, validate_agent_reply, validate_agent_search_translation
from app.core import llm_prompts
from app.core.errors import AgentSessionLeaseLostError


class _AgentState(TypedDict, total=False):
    session_id: str
    message: str
    context: dict
    history: list
    selected_tools: list
    tool_results: list
    observations: list
    selected_skills: list
    process_blocks: list
    decision_failed: bool
    refused: bool
    iterations: int
    safety_decision: dict
    actions: list
    copywriting_proposal: dict
    task_plan: dict
    answer: str


_AGENT_IMPORT_PROPOSAL_TTL_SECONDS = 30 * 60
_AGENT_IMPORT_PROPOSALS = {}
_AGENT_IMPORT_PROPOSALS_LOCK = _threading.Lock()
_AGENT_CANDIDATE_ANALYSIS_PROPOSALS = {}
_AGENT_CANDIDATE_ANALYSIS_PROPOSALS_LOCK = _threading.Lock()
_AGENT_APPROVAL_TTL_SECONDS = 15 * 60
_AGENT_APPROVAL_OPTIONS = (
    {"id": "approve_execute", "label": "按当前方案执行", "description": "继续生成待确认提案。"},
    {"id": "approve_step", "label": "按步骤逐项确认", "description": "后续每个写入步骤都要再次确认。"},
    {"id": "keep_planning", "label": "继续规划", "description": "保留当前计划，等待下一条规划信息。"},
    {"id": "refine_plan", "label": "反馈并修改计划", "description": "提交反馈后重新生成计划。"},
    {"id": "reject", "label": "拒绝本次任务", "description": "结束当前任务，不产生写操作。"},
)
_AGENT_EXECUTION_PROPOSALS = {}
_AGENT_EXECUTION_PROPOSALS_LOCK = _threading.Lock()
_AGENT_CHINESE_COUNTS = {"一": 1, "两": 2, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}
_AGENT_YOUTUBE_URL_IMPORT_MAX = 10
_AGENT_PUBLISH_MIN_LEAD_MINUTES = 125
_AGENT_REQUEST_USAGE = _ContextVar("agent_request_usage", default=None)
_VIDEO_LEADS_TOOL_NAMES = {"get_selected_video_leads"}
_PENDING_DOWNLOAD_TOOL_NAMES = {"list_pending_download_videos"}
_YOUTUBE_SEARCH_TOOL_NAMES = {"search_youtube_candidates"}
_VIRAL_ANALYSIS_TOOL_NAMES = {"start_viral_video_analysis", "get_viral_analysis_board", "execute_viral_analysis_action"}
_AGENT_MESSAGE_MAX_CHARS = 1000
_AGENT_EXECUTION_PROCESSING_OPTION_KEYS = (
    "processVersion", "subtitleLanguage", "subtitleMode", "burnProfile", "subtitleSize", "translatorLabel",
    "watermarkEnabled", "watermarkText", "coverSignature", "highlightIntroEnabled", "highlightCount",
    "coverIntroEnabled", "contentSafetyReviewEnabled", "commentBurnEnabled", "commentBurnCount",
    "commentTranslationMode", "subtitleMaskEnabled",
)
_AGENT_EXECUTION_BOOLEAN_OPTIONS = {
    "watermarkEnabled", "highlightIntroEnabled", "coverIntroEnabled", "contentSafetyReviewEnabled",
    "commentBurnEnabled", "subtitleMaskEnabled",
}
_AGENT_DOWNLOAD_ONLY_OPERATION = "agent_download_only"
_AGENT_DOWNLOAD_THEN_PROCESS_OPERATION = "agent_download_then_process"
_AGENT_EXECUTION_COUNT_OPTIONS = {"highlightCount", "commentBurnCount"}
_AGENT_EXECUTION_COMMENT_TRANSLATION_MODES = {"google_llm", "google"}


def _agent_llm_available():
    return bool(AGENT_LLM_API_KEY and AGENT_LLM_BASE_URL and AGENT_LLM_MODEL)


def validate_agent_chat_message(message):
    text = str(message or "").strip()
    if not text:
        raise ValueError("请输入要询问 Agent 的内容")
    if len(text) > _AGENT_MESSAGE_MAX_CHARS:
        raise ValueError(f"Agent 输入不能超过 {_AGENT_MESSAGE_MAX_CHARS} 个字符。")
    return text


def _call_agent_contract(messages, contract_id, validator, max_tokens=None, session_id="", use_text_model=False):
    renewer = globals().get("renew_agent_session_lease")
    if callable(renewer) and not renewer(session_id):
        raise AgentSessionLeaseLostError("Agent 会话租约已失效，请重试。")
    model = TEXT_LLM_MODEL if use_text_model else AGENT_LLM_MODEL
    api_key = TEXT_LLM_API_KEY if use_text_model else AGENT_LLM_API_KEY
    base_url = TEXT_LLM_BASE_URL if use_text_model else AGENT_LLM_BASE_URL
    result = call_json_contract(
        messages=messages,
        contract_id=contract_id,
        validator=validator,
        model=model,
        api_key=api_key,
        base_url=base_url,
        timeout=LLM_TIMEOUT,
        temperature=AGENT_CHAT_TEMPERATURE,
        max_tokens=int(max_tokens or AGENT_CHAT_MAX_TOKENS),
        prompt_version=llm_prompts.AGENT_PROMPT_VERSION,
        profile_channel="text" if use_text_model else "agent",
        disable_thinking=True,
    )
    collector = _AGENT_REQUEST_USAGE.get()
    if isinstance(collector, list):
        collector.append(result[1])
    return result
def _agent_display_text(value, *, trim=True):
    """将模型文本收敛为前端直接显示的自然语言，不渲染 Markdown。"""
    text = sanitize_agent_output(value)
    text = text.replace("*", "").replace("__", "").replace("`", "")
    return text.strip() if trim else text


def _agent_tool_names():
    return {item.get("name") for item in AGENT_TOOL_SPECS}


def _agent_skill_loaded(observations, name):
    return any(
        item.get("tool") == "load_skill" and (item.get("result") or {}).get("name") == name
        for item in observations or []
    )


def _json_for_prompt(value, max_chars=12000):
    text = _json.dumps(value, ensure_ascii=False, sort_keys=True, default=_agent_json_default)
    text = sanitize_agent_output(text)
    if len(text) > max_chars:
        return text[:max_chars] + "...[已截断]"
    return text


def _agent_tool_args_for_context(args, max_chars):
    args = args if isinstance(args, dict) else {}
    original = _json.dumps(args, ensure_ascii=False, sort_keys=True, default=_agent_json_default)
    max_chars = max(80, int(max_chars or 80))
    if len(original) <= max_chars:
        return args, {}

    def summarize(value, depth=0):
        if isinstance(value, str):
            return _json_for_prompt(value, 160)
        if isinstance(value, list):
            sample = value[:3] + (value[-1:] if len(value) > 3 else [])
            return {"count": len(value), "sample": [summarize(item, depth + 1) for item in sample]}
        if isinstance(value, dict):
            if depth >= 2:
                return {"keyCount": len(value)}
            return {
                str(key)[:64]: summarize(item, depth + 1)
                for key, item in list(value.items())[:8]
            }
        return value

    visible = summarize(args)
    if len(_json.dumps(visible, ensure_ascii=False, sort_keys=True, default=_agent_json_default)) > max_chars:
        visible = {"keys": [str(key)[:64] for key in list(args)[:8]], "keyCount": len(args)}
    if len(_json.dumps(visible, ensure_ascii=False, sort_keys=True, default=_agent_json_default)) > max_chars:
        visible = {"keyCount": len(args)}
    return visible, {
        "argsTruncated": True,
        "argsOriginalChars": len(original),
        "argsVisibleChars": len(_json.dumps(visible, ensure_ascii=False, sort_keys=True, default=_agent_json_default)),
    }


def _agent_tool_context_item(item, max_chars):
    """返回用于模型的工具结果视图，原始结果继续保留在运行记录中。"""
    item = item if isinstance(item, dict) else {"result": item}
    raw_args = item.get("args") if isinstance(item.get("args"), dict) else {}
    args, args_metadata = _agent_tool_args_for_context(
        raw_args, min(2000, max(80, max_chars // 4)),
    )
    visible = {
        "tool": str(item.get("tool") or ""),
        "args": args,
        **args_metadata,
    }
    if item.get("error"):
        visible["error"] = sanitize_agent_output(item.get("error"))
    else:
        visible["result"] = item.get("result")
    original = sanitize_agent_output(_json.dumps({
        "tool": str(item.get("tool") or ""), "args": raw_args,
        "error": item.get("error"), "result": item.get("result"),
    }, ensure_ascii=False, sort_keys=True, default=_agent_json_default))
    if len(original) <= max_chars and not args_metadata:
        return visible, False, len(original)
    if len(original) <= max_chars:
        visible["truncated"] = True
        visible["originalChars"] = len(original)
        visible["visibleChars"] = 0
        visible["visibleChars"] = len(_json.dumps(visible, ensure_ascii=False, sort_keys=True, default=_agent_json_default))
        return visible, True, visible["visibleChars"]
    result = visible.get("result")
    if item.get("error"):
        visible["error"] = _json_for_prompt(item.get("error"), max_chars=max(80, max_chars // 2))
    elif isinstance(result, dict):
        compact = {
            key: value for key, value in result.items()
            if key.lower() in {"id", "ids", "status", "count", "total", "page", "pages", "hasmore", "message", "error"}
        }
        if isinstance(result.get("items"), list):
            items = result["items"]
            compact["items"] = items[:2] + (items[-1:] if len(items) > 2 else [])
            compact["itemCount"] = len(items)
        visible["result"] = compact or {"summary": _json_for_prompt(result, max_chars=max(100, max_chars // 2))}
    elif isinstance(result, list):
        visible["result"] = {"items": result[:2] + (result[-1:] if len(result) > 2 else []), "itemCount": len(result)}
    else:
        visible["result"] = _json_for_prompt(result, max_chars=max(100, max_chars // 2))
    compact_text = _json_for_prompt(visible, max_chars=max_chars)
    if len(compact_text) > max_chars:
        visible = {
            "tool": str(item.get("tool") or ""),
            "args": args,
            **args_metadata,
            "error": _json_for_prompt(item.get("error"), max_chars=80) if item.get("error") else "",
            "result": {"summary": "工具结果已截断，请使用明细工具继续查询。"},
        }
    visible["truncated"] = True
    visible["originalChars"] = len(original)
    visible["visibleChars"] = 0
    compact_text = _json.dumps(visible, ensure_ascii=False, sort_keys=True, default=_agent_json_default)
    if len(compact_text) > max_chars:
        visible = {
            "tool": str(item.get("tool") or ""),
            "args": args,
            **args_metadata,
            "truncated": True,
            "originalChars": len(original),
            "visibleChars": 0,
        }
        compact_text = _json.dumps(visible, ensure_ascii=False, sort_keys=True, default=_agent_json_default)
    visible["visibleChars"] = len(compact_text)
    return visible, True, visible["visibleChars"]


def _agent_tool_context(tool_results):
    """对每条结果和当前 ReAct 轮次分别做预算，避免单工具耗尽上下文。"""
    items = []
    remaining = _CONTEXT_TOOL_TOTAL_MAX_CHARS
    truncated = False
    for item in tool_results or []:
        if remaining <= 0:
            truncated = True
            break
        visible, item_truncated, chars = _agent_tool_context_item(item, min(_CONTEXT_TOOL_RESULT_MAX_CHARS, remaining))
        if chars > remaining:
            truncated = True
            break
        items.append(visible)
        remaining -= chars
        truncated = truncated or item_truncated
    return {
        "items": items,
        "chars": _CONTEXT_TOOL_TOTAL_MAX_CHARS - max(0, remaining),
        "truncated": truncated,
        "maxChars": _CONTEXT_TOOL_TOTAL_MAX_CHARS,
    }


def _prepare_agent_session_memory(session_id, pending_message="", page_context=None):
    """加载会话摘要与最近消息的滑动窗口，用于本轮模型输入。"""
    loader = globals().get("prepare_agent_session_context")
    if not callable(loader):
        return {"summary": {}, "recentMessages": [], "messageCount": 0, "compacted": False, "available": True}
    try:
        memory = loader(session_id, pending_message=pending_message, page_context=page_context)
    except AgentSessionLeaseLostError:
        raise
    except Exception as exc:
        _logging.exception("Agent 短期记忆加载失败 : session_id = %s | error_type = unexpected", session_id)
        return {
            "summary": {},
            "recentMessages": [],
            "messageCount": 0,
            "compacted": False,
            "available": False,
            "error": sanitize_agent_output(str(exc))[:300],
        }
    agent_telemetry_event(
        "short_term_memory",
        input_data={"session_id": session_id, "pending_message": pending_message},
        output_data={"available": memory.get("available", True), "message_count": memory.get("messageCount", 0), "compacted": memory.get("compacted", False)},
    )
    return memory


@_contextmanager
def _agent_session_request_guard(session_id):
    guard = globals().get("agent_session_guard")
    if callable(guard):
        with guard(session_id):
            yield
        return
    yield


def _finalize_agent_chat_turn(session_id, answer, message_context, *, input_summary, output, started_at):
    answer = sanitize_agent_output(answer)
    message_context = sanitize_agent_data(message_context)
    input_summary = sanitize_agent_data(input_summary)
    output = sanitize_agent_data(output)
    finalizer = globals().get("finalize_agent_turn")
    if callable(finalizer):
        finalized = finalizer(
            session_id,
            answer,
            message_context,
            input_summary=input_summary,
            output=output,
            model=AGENT_LLM_MODEL,
            started_at=started_at,
        )
    else:
        save_agent_message(session_id, "assistant", answer, message_context)
        finalized = {"runId": save_agent_run(
            "chat",
            session_id=session_id,
            input_summary=input_summary,
            output=output,
            model=AGENT_LLM_MODEL,
            started_at=started_at,
        )}
    agent_telemetry_event("answer_generate", output_data={"answer": answer, "tool_count": len((message_context or {}).get("toolResults") or [])})
    agent_telemetry_event("persist_run", output_data={"run_id": finalized.get("runId") or "", "status": "success"})
    telemetry = globals().get("_agent_telemetry_current")
    if callable(telemetry) and telemetry():
        telemetry().update(output_data={
            "status": "success",
            "run_id": finalized.get("runId") or "",
            "model": AGENT_LLM_MODEL,
            "usage": (output or {}).get("usage") or {},
            "fallback": bool((output or {}).get("llmError")),
        })
    agent_telemetry_link_current(session_id=session_id, agent_run_id=finalized.get("runId") or "")
    return finalized


def _start_agent_chat_turn(session_id, message, context):
    starter = globals().get("start_agent_turn")
    if callable(starter):
        return starter(session_id, message, context)
    session_id = ensure_agent_session(session_id, context=context)
    save_agent_message(session_id, "user", message, context)
    return {"sessionId": session_id}


def _normalize_agent_tool_args(name, args):
    args = args if isinstance(args, dict) else {}
    spec = AGENT_TOOL_SPEC_MAP.get(name)
    if not spec:
        raise ValueError(f"Agent 工具不在白名单中: {name}")
    allowed = set(((spec.get("parameters") or {}).get("properties") or {}).keys())
    required = set((spec.get("parameters") or {}).get("required") or [])
    normalized = {key: value for key, value in args.items() if key in allowed}
    missing = [
        key for key in required
        if key not in normalized or normalized.get(key) is None
        or (isinstance(normalized.get(key), str) and not normalized.get(key).strip())
    ]
    if missing:
        raise ValueError(f"工具 {name} 缺少必填参数: {', '.join(missing)}")
    if "limit" in normalized:
        if name == "start_viral_video_analysis":
            normalized["limit"] = int(normalized["limit"])
        elif name not in KUAISHOU_ANALYTICS_TOOL_NAMES and name not in DOUYIN_ANALYTICS_TOOL_NAMES:
            normalized["limit"] = _agent_limit(normalized.get("limit"))
    normalized = normalize_kuaishou_agent_args(name, normalized)
    normalized = normalize_douyin_agent_args(name, normalized)
    if name == "list_videos_by_status":
        status = str(normalized.get("status") or "initial").strip()
        normalized["status"] = status if status in AGENT_VIDEO_STATUSES else "initial"
    if name in {"search_youtube_candidates", "inspect_youtube_url"}:
        key = "query" if name == "search_youtube_candidates" else "url"
        normalized[key] = str(normalized.get(key) or "").strip()
    if name == "search_youtube_candidates":
        for key in ("minViews", "maxViews", "minDurationSeconds", "maxDurationSeconds"):
            if normalized.get(key) not in (None, ""):
                normalized[key] = max(0, int(float(normalized[key])))
        normalized["publishedAfter"] = str(normalized.get("publishedAfter") or "").strip()
        normalized["publishedBefore"] = str(normalized.get("publishedBefore") or "").strip()
    if name == "start_viral_video_analysis":
        normalized["keyword"] = str(normalized.get("keyword") or "").strip()
        normalized["requestText"] = str(normalized.get("requestText") or "").strip()
        normalized["analysisMode"] = str(normalized.get("analysisMode") or "metadata_only").strip()
        normalized["language"] = str(normalized.get("language") or "").strip()
    return normalized


def _agent_youtube_urls(message):
    text = str(message or "")
    urls = []
    for match in _re.finditer(
        r"https://(?:www\.)?youtube\.com/watch\?v=[A-Za-z0-9_-]{11}|"
        r"https://youtu\.be/[A-Za-z0-9_-]{11}(?:\?[A-Za-z0-9_=&%-]*)?",
        text,
        _re.I,
    ):
        url = match.group(0).rstrip("，。,.!！?)）]}")
        if url not in urls:
            urls.append(url)
    if urls:
        return urls
    for match in _re.finditer(r"https?://[^\s<>\"']*(?:youtube\.com|youtu\.be)[^\s<>\"']*", text, _re.I):
        url = match.group(0).rstrip("，。,.!！?)）]}")
        if url not in urls:
            urls.append(url)
    return urls


def _agent_youtube_url(message):
    urls = _agent_youtube_urls(message)
    return urls[0] if urls else ""


def _agent_quantity_value(value):
    match = _re.search(r"(\d+(?:\.\d+)?|[一二两三四五六七八九十])\s*(万|w)?", str(value or ""), _re.I)
    if not match:
        return None
    raw_number = match.group(1)
    number = float(raw_number) if raw_number[0].isdigit() else float(_AGENT_CHINESE_COUNTS.get(raw_number, 0))
    return int(number * 10000) if match.group(2) else int(number)


def _agent_search_filters(text):
    source = str(text or "")
    filters = {}
    periods = ((r"近(?:一|1)周", 7), (r"近(?:一个|1个|一)月", 30), (r"近(?:两|2个?)个月", 60), (r"近(?:三|3)个月", 90))
    for pattern, days in periods:
        if _re.search(pattern, source):
            filters["publishedAfter"] = (_datetime.datetime.now(_datetime.timezone(_datetime.timedelta(hours=8))).date() - _datetime.timedelta(days=days)).isoformat()
            break
    dynamic_after = parse_viral_relative_time(source)
    if dynamic_after:
        filters["publishedAfter"] = dynamic_after
    dynamic_days = _re.search(r"(?:近|过去)\s*(\d+)\s*天", source)
    if dynamic_days:
        filters["publishedAfter"] = (_datetime.datetime.now(_datetime.timezone(_datetime.timedelta(hours=8))).date() - _datetime.timedelta(days=int(dynamic_days.group(1)))).isoformat()
    after_date = _re.search(r"(20\d{2}-\d{2}-\d{2})\s*(?:之后|以后|起|以来)", source)
    before_date = _re.search(r"(20\d{2}-\d{2}-\d{2})\s*(?:之前|以前|截止|截至)", source)
    if after_date:
        filters["publishedAfter"] = after_date.group(1)
    if before_date:
        filters["publishedBefore"] = before_date.group(1)
    views = _re.search(
        r"(?:(?:播放量|观看量|views?)\s*(?:大于|超过|高于|不少于|至少|>=|>)\s*(?P<prefix>(?:[\d.]+|[一二两三四五六七八九十])\s*(?:万|w)?)|(?:大于|超过|高于|不少于|至少|>=|>)\s*(?P<suffix>(?:[\d.]+|[一二两三四五六七八九十])\s*(?:万|w)?)\s*(?:播放量|观看量|views?))",
        source,
        _re.I,
    )
    if views:
        filters["minViews"] = _agent_quantity_value(views.group("prefix") or views.group("suffix"))
    duration = _re.search(r"(?:时长)?\s*(?:不超过|小于|少于|最多|以内|<=|<)\s*(\d+(?:\.\d+)?)\s*(?:分钟|分|min(?:ute)?s?)", source, _re.I)
    if duration:
        filters["maxDurationSeconds"] = int(float(duration.group(1)) * 60)
    min_duration = _re.search(r"(?:时长)?\s*(?:不少于|至少|不短于|大于|超过|>=|>)\s*(\d+(?:\.\d+)?)\s*(?:分钟|分|min(?:ute)?s?)", source, _re.I)
    if min_duration:
        filters["minDurationSeconds"] = int(float(min_duration.group(1)) * 60)
    return {key: value for key, value in filters.items() if value is not None}


def _agent_has_pending_download_request(message):
    text = str(message or "").lower()
    if _re.search(r"(?:不是|不要|不用|无需|别)\s*(?:查|看|列|查询|查看)?\s*(?:本地)?(?:待下载|未下载|下载队列|下载清单)", text):
        return False
    return bool(_re.search(
        r"待下载|带下载|未下载|尚未下载|还没下载|还没有下载|没有下载|没下载|未成功下载|下载队列|下载清单|下载列表|需要下载|可以下载|下载视频(?:有哪|有哪些|有什么)|(?:有哪|有哪些|有什么)下载视频",
        text,
    ))


def _agent_has_local_video_status_request(message):
    text = str(message or "").lower()
    return _agent_has_pending_download_request(text) or any(word in text for word in (
        "待处理", "初始", "还没处理",
        "已下载", "下载了",
        "已处理", "处理后", "未发布",
        "已发布", "发布了",
    ))


def _agent_has_selected_video_lead_request(message):
    text = str(message or "").lower()
    if _re.search(r"(?:不是|不要|不用|无需|别)\s*(?:查|看|查询|查看)?\s*(?:已选|选中|勾选|当前选择)", text):
        return False
    has_selection = any(word in text for word in ("已选", "选中", "勾选", "当前选择", "这些视频", "这几个视频"))
    has_question = any(word in text for word in ("哪些", "信息", "详情", "状态", "进度", "情况", "素材", "文案", "发布", "视频"))
    return has_selection and has_question


def _agent_has_affirmative_term(text, term):
    """只把未被紧邻否定词修饰的动作词视为执行意图。"""
    for match in _re.finditer(_re.escape(term), str(text or ""), _re.I):
        prefix = str(text or "")[max(0, match.start() - 8):match.start()]
        if not _re.search(r"(?:不(?:要|用|需|必|执行|进行)?|别|禁止|拒绝)\s*(?:执行|进行)?\s*$", prefix):
            return True
    return False


def _viral_action_intent(message):
    text = str(message or "").lower()
    if not any(word in text for word in ("看板", "勾选", "选中", "这些视频", "这几个视频", "no.", "第", "评分最高", "建议保留", "标题包含")):
        return ""
    if _re.search(r"只读|只(?:查看|查询|展示)|仅(?:查看|查询|展示)|不要执行任何动作", text):
        return ""
    if any(_agent_has_affirmative_term(text, word) for word in ("发布", "删除")):
        return "blocked"
    wants_import = _agent_has_affirmative_term(text, "导入") or _agent_has_affirmative_term(text, "加入素材")
    wants_download = _agent_has_affirmative_term(text, "下载")
    concrete_text = _re.sub(r"(?:继续|后续|下一步)\s*处理", "", text)
    wants_process = any(_agent_has_affirmative_term(concrete_text, word) for word in ("处理", "转写", "字幕", "剪辑"))
    if wants_import and wants_download and wants_process:
        return "import_download_process"
    if wants_import and wants_download:
        return "import_download"
    if wants_download and wants_process:
        return "process"
    if wants_download:
        return "download"
    if wants_process:
        return "process"
    if wants_import:
        return "import"
    return ""


def _viral_analysis_request(message):
    text = str(message or "").lower()
    if _re.search(r"(?:不是|不要|不用|无需|别)\s*(?:要|想|需要)?\s*(?:做|进行|创建)?\s*(?:爆款|热门)(?:视频)?(?:分析)?", text):
        return False
    return any(word in text for word in ("爆款", "热门视频", "爆款视频", "视频分析", "推荐视频")) and bool(_re.search(r"找|搜|查|分析|推荐", text))


def _viral_board_reference(message, context=None):
    text = str(message or "")
    video_context = context.get("videoContext") if isinstance(context, dict) and isinstance(context.get("videoContext"), dict) else {}
    return bool(
        video_context.get("source") == "viral-analysis"
        or _re.search(r"viral_(?:batch|item)_[a-f0-9]+", text, _re.I)
        or "analysis_item_id" in text.lower()
    )


def _viral_analysis_keyword(message):
    text = str(message or "").strip()
    text = _re.sub(r"(?:请|帮我|帮忙|给我|麻烦)?\s*(?:找|搜索|搜寻|查询|查找|寻找|推荐|分析)\s*", "", text, count=1)
    text = _re.sub(r"(?:爆款|热门)(?:视频)?", "", text)
    text = _re.sub(r"近\s*(?:两|2个?|一|1个?)\s*个月|(?:近|过去)\s*\d+\s*天|(?:不超过|少于|以内)\s*\d+\s*(?:分钟|分|小时|秒)", "", text)
    text = _re.sub(r"(?:前|取|要|分析)\s*\d+\s*(?:条|个|部|条视频)?", "", text)
    return text.strip(" ，,。！？") or ""


def _agent_search_request(message):
    text = str(message or "").strip()
    if _agent_youtube_url(text):
        return None
    if _agent_has_pending_download_request(text):
        return None
    if _agent_has_local_video_status_request(text):
        return None
    lowered = text.lower()
    if _re.search(r"(?:先|只是|只想)?\s*(?:聊聊|讨论)(?:一下)?(?:方案|思路)?|(?:了解|介绍)[^，,。！？]{0,12}(?:功能|能力)", lowered):
        return None
    if any(word in lowered for word in ("工作流设置", "处理设置", "字幕设置", "素材库")):
        return None
    if "账号" in lowered and any(word in lowered for word in ("状态", "情况", "信息", "查询", "查看")):
        return None
    if _agent_has_selected_video_lead_request(text):
        return None
    has_explicit_search = bool(_re.search(r"(?:找|搜索|搜寻|查询|查找|寻找|推荐|search|find)\s*", text, _re.I))
    has_implicit_video_search = bool(
        _re.search(r"(?:视频|影片|vlogs?|video(?:s)?)", text, _re.I)
        and _re.search(r"(?:导入|加入|存入|下载|处理|转写|字幕|剪辑|download|process)", text, _re.I)
    )
    if not has_explicit_search and not has_implicit_video_search:
        return None
    limit_match = _re.search(r"\b([1-9]|1[0-9]|20)\s*(?:个|条|部|项|videos?|results?)\b", text, _re.I)
    chinese_count_match = _re.search(r"([一两二三四五六七八九十])\s*(?:个|条|部|项)", text)
    if not limit_match:
        limit_match = _re.search(r"\b([1-9]|1[0-9]|20)\b(?=.*\b(?:videos?|results?)\b)", text, _re.I)
    limit = int(limit_match.group(1)) if limit_match else _AGENT_CHINESE_COUNTS.get(chinese_count_match.group(1), 5) if chinese_count_match else 5
    if has_explicit_search:
        query = _re.sub(r"(?:请|帮我|帮忙|给我|麻烦)?\s*(?:找|搜索|搜寻|查询|查找|寻找|推荐|search|find)\s*(?:一下|一些|几个|[一两二三四五六七八九十]\s*(?:个|条|部|项)|\d+\s*(?:个|条|部|项|videos?|results?))?", "", text, flags=_re.I)
    else:
        query = _re.sub(r"^(?:请|帮我|帮忙|给我|麻烦)?\s*(?:这(?:一)?条|一(?:条|个|部)|[1一]\s*(?:条|个|部))\s*", "", text, flags=_re.I)
    query = _re.sub(r"^\d+\s+", "", query)
    filters = _agent_search_filters(query)
    query = _re.sub(r"近(?:一|1)周|近(?:一个|1个|一)月|近(?:两|2个?)个月|近(?:三|3)个月|(?:近|过去)\s*\d+\s*(?:天|个月)", "", query)
    query = _re.sub(r"20\d{2}-\d{2}-\d{2}\s*(?:之后|以后|起|以来|之前|以前|截止|截至)", "", query)
    query = _re.sub(
        r"(?:(?:播放量|观看量|views?)\s*(?:大于|超过|高于|不少于|至少|>=|>)\s*(?:[\d.]+|[一二两三四五六七八九十])\s*(?:万|w)?|(?:大于|超过|高于|不少于|至少|>=|>)\s*(?:[\d.]+|[一二两三四五六七八九十])\s*(?:万|w)?\s*(?:播放量|观看量|views?))",
        "",
        query,
        flags=_re.I,
    )
    query = _re.sub(r"(?:时长)?\s*(?:不超过|小于|少于|最多|以内|<=|<)\s*\d+(?:\.\d+)?\s*(?:分钟|分|min(?:ute)?s?)", "", query, flags=_re.I)
    query = _re.sub(r"(?:时长)?\s*(?:不少于|至少|不短于|大于|超过|>=|>)\s*\d+(?:\.\d+)?\s*(?:分钟|分|min(?:ute)?s?)", "", query, flags=_re.I)
    query = _re.sub(
        r"(?:(?:今天|明天|后天)\s*)?(?:(?:凌晨|早上|上午|中午|下午|晚上)\s*)?(?:\d{1,2}|[一二两三四五六七八九十]+)\s*(?:点|时)(?:\s*(?:\d{1,2}分?|半))?\s*(?:发布|分发)",
        "",
        query,
        flags=_re.I,
    )
    query = _re.sub(r"[,，、]\s*(?:发布|分布)(?:的)?$", "", query)
    query = _re.sub(r"(?:相关)?(?:的)?(?:(?:YouTube)?(?:视频|影片|vlogs?|video|videos)\s*)*(?:并|然后|并且)?\s*(?:帮我|替我)?\s*(?:(?:导入|加入|存入|放入)(?:线索列表|线索库|列表)?(?:中|里)?|下载|处理|转写|剪辑|发布|分发)(?:到[^，,。！？!]*?)?[。！？!?,，]*$", "", query, flags=_re.I).strip(" ：:，,。.!！？")
    if has_implicit_video_search:
        query = _re.sub(r"(?:的|关于)$", "", query).strip()
    return {"query": query, "limit": limit, **filters} if query else {"query": "", "limit": limit, **filters}


def _agent_chinese_hour(value):
    value = str(value or "").strip()
    if value.isdigit():
        return int(value)
    numbers = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}
    if value == "十":
        return 10
    if len(value) == 2 and value[0] == "十" and value[1] in numbers:
        return 10 + numbers[value[1]]
    if len(value) == 2 and value[1] == "十" and value[0] in numbers:
        return numbers[value[0]] * 10
    if len(value) == 3 and value[1] == "十" and value[0] in numbers and value[2] in numbers:
        return numbers[value[0]] * 10 + numbers[value[2]]
    return numbers.get(value)


def _agent_requested_schedule(message):
    match = _re.search(
        r"(?P<day>今天|明天|后天)?\s*(?P<period>凌晨|早上|上午|中午|下午|晚上)?\s*(?P<hour>\d{1,2}|[一二两三四五六七八九十]+)\s*(?:点|时)(?:\s*(?P<minute>\d{1,2})分?)?(?P<half>半)?\s*(?:发布|分发)",
        str(message or ""),
        _re.I,
    )
    if not match:
        return ""
    hour = _agent_chinese_hour(match.group("hour"))
    minute = 30 if match.group("half") else int(match.group("minute") or 0)
    period = match.group("period") or ""
    if hour is None or hour > 23 or minute > 59:
        return ""
    if period in {"下午", "晚上"} and hour < 12:
        hour += 12
    elif period == "中午" and hour < 11:
        hour += 12
    now = _datetime.datetime.now()
    day_offset = {"今天": 0, "明天": 1, "后天": 2}.get(match.group("day"), 0)
    scheduled = (now + _datetime.timedelta(days=day_offset)).replace(hour=hour, minute=minute, second=0, microsecond=0)
    if not match.group("day") and scheduled <= now:
        scheduled += _datetime.timedelta(days=1)
    return scheduled.strftime("%Y-%m-%d %H:%M:%S")


def _agent_parse_scheduled_at(value):
    value = str(value or "").strip()
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            return _datetime.datetime.strptime(value, fmt)
        except ValueError:
            continue
    return None


def _agent_minimum_scheduled_at(now=None):
    now = now or _datetime.datetime.now()
    return (now + _datetime.timedelta(minutes=_AGENT_PUBLISH_MIN_LEAD_MINUTES)).replace(second=0, microsecond=0)


def _agent_schedule_with_minimum_lead(value):
    scheduled = _agent_parse_scheduled_at(value)
    if not scheduled:
        return ""
    return max(scheduled, _agent_minimum_scheduled_at()).strftime("%Y-%m-%d %H:%M:%S")


def _agent_valid_scheduled_at(value, *, required=False):
    value = str(value or "").strip()
    if not value and not required:
        return ""
    if not value:
        raise ValueError("请选择定时发布时间")
    scheduled = _agent_parse_scheduled_at(value)
    if not scheduled:
        raise ValueError("定时发布时间格式不正确")
    if scheduled < _agent_minimum_scheduled_at():
        raise ValueError("定时发布时间至少需要晚于当前时间 2 小时，请选择更晚的时间")
    return scheduled.strftime("%Y-%m-%d %H:%M:%S")


AGENT_INTENT_VERSION = "agent-intent-v1"
AGENT_CLARIFICATION_VERSION = "agent-clarification-v1"


def _agent_skill_catalog_request(message):
    text = str(message or "").strip().lower()
    if not text:
        return False
    if _re.search(r"(?:不是|不要|不用|无需|别)\s*(?:问|看|列|查询|查看|展示)?\s*(?:项目)?(?:有哪些|有什么|可用)?\s*(?:技能|skill)", text, _re.I):
        return False
    return bool(
        _re.search(r"(有哪些技能|有什么技能|技能清单|技能列表|项目支持什么技能|项目提供哪些技能|可用技能|可用\s*skill|支持哪些 skill|有哪些 skill|what skills|available skills|skill list|list skills|show skills)", text, _re.I)
    )


def _agent_intent_route(message, page_context=None):
    """根据对象优先级生成安全路由；返回 None 表示交给旧 ReAct 路径。"""
    text = str(message or "").strip()
    lowered = text.lower()
    context = page_context if isinstance(page_context, dict) else {}
    youtube_urls = _agent_youtube_urls(text)
    if youtube_urls:
        limited_urls = youtube_urls[:_AGENT_YOUTUBE_URL_IMPORT_MAX]
        too_many_urls = len(youtube_urls) > _AGENT_YOUTUBE_URL_IMPORT_MAX
        params = {"urls": limited_urls}
        group_intent, group_value = _agent_group_intent(text, context)
        if group_intent == "id" and group_value not in (None, ""):
            params["groupId"] = int(group_value)
        elif group_intent == "name" and group_value:
            params["groupName"] = str(group_value)
        skill_call = {
            "skill": "youtube-url-import",
            "action": "prepare_import",
            "params": params,
        }
        tools = [] if too_many_urls else [("inspect_youtube_url", {"url": url}) for url in limited_urls]
        return {
            "version": AGENT_INTENT_VERSION,
            "intent": "discover_videos",
            "specialist": "discovery",
            "specialistLabel": "采集发现",
            "targetObjects": [{"type": "youtube_url", "id": url} for url in limited_urls],
            "constraints": {
                "maxUrls": _AGENT_YOUTUBE_URL_IMPORT_MAX,
                "providedUrlCount": len(youtube_urls),
            },
            "missingFields": ["urls_within_limit"] if too_many_urls else [],
            "executionPlan": [{"skill": skill_call["skill"], "action": skill_call["action"]}],
            "riskLevel": "low",
            "nextState": "needs_clarification" if too_many_urls else "answer",
            "clarification": (
                f"一次最多导入 {_AGENT_YOUTUBE_URL_IMPORT_MAX} 个 YouTube URL，"
                f"当前提供了 {len(youtube_urls)} 个。请删减后重新发送。"
                if too_many_urls else ""
            ),
            "skillCall": skill_call,
            "tools": tools,
        }
    viral_action = _viral_action_intent(f"看板 {text}") if _viral_board_reference(text, context) else ""
    if _viral_board_reference(text, context):
        video_context = context.get("videoContext") if isinstance(context.get("videoContext"), dict) else {}
        item_ids = []
        if video_context.get("source") == "viral-analysis" and video_context.get("viralItemId"):
            item_ids.append(str(video_context["viralItemId"]))
        item_ids.extend(_re.findall(r"viral_item_[a-f0-9]+", text, _re.I))
        item_ids = list(dict.fromkeys(item_ids))
        if viral_action and viral_action != "blocked":
            missing = [] if item_ids else ["itemIds"]
            return {
                "version": AGENT_INTENT_VERSION,
                "intent": "process_media",
                "specialist": "media_processing",
                "specialistLabel": "处理制作",
                "targetObjects": [{"type": "viral_item", "id": item_id} for item_id in item_ids],
                "constraints": {},
                "missingFields": missing,
                "executionPlan": [{"skill": "viral-video-board-action", "action": viral_action}],
                "riskLevel": "medium",
                "nextState": "needs_clarification" if missing else "proposal_ready",
                "skillCall": {
                    "skill": "viral-video-board-action",
                    "action": viral_action,
                    "params": {"itemIds": item_ids},
                },
                "tools": [],
            }
        return {
            "version": AGENT_INTENT_VERSION,
            "intent": "diagnose_run",
            "specialist": "asset_runtime_diagnostics",
            "specialistLabel": "素材与运行诊断",
            "targetObjects": [{"type": "viral_item", "id": item_id} for item_id in item_ids],
            "constraints": {},
            "missingFields": [],
            "executionPlan": [{"skill": "viral-video-board-query", "action": "get" if item_ids else "list"}],
            "riskLevel": "low",
            "nextState": "answer",
            "skillCall": {
                "skill": "viral-video-board-query",
                "action": "get" if item_ids else "list",
                "params": {},
            },
            "tools": [("get_viral_analysis_board", {})],
        }
    if _viral_analysis_request(text):
        keyword = _viral_analysis_keyword(text)
        params = {
            "keyword": keyword,
            "requestText": text,
            "analysisMode": "deep" if _re.search(r"深度|ASR|音频", text, _re.I) else "metadata_only",
        }
        return {
            "version": AGENT_INTENT_VERSION,
            "intent": "discover_videos",
            "specialist": "discovery",
            "specialistLabel": "采集发现",
            "targetObjects": [],
            "constraints": {},
            "missingFields": [] if keyword else ["keyword"],
            "executionPlan": [{"skill": "viral-video-analysis", "action": "start"}],
            "riskLevel": "medium",
            "nextState": "proposal_ready" if keyword else "needs_clarification",
            "skillCall": {"skill": "viral-video-analysis", "action": "start", "params": params},
            "tools": [],
        }
    kuaishou_args = _agent_kuaishou_metrics_context(context)
    if kuaishou_args:
        return {
            "version": AGENT_INTENT_VERSION,
            "intent": "diagnose_run",
            "specialist": "asset_runtime_diagnostics",
            "specialistLabel": "素材与运行诊断",
            "targetObjects": [{"type": "publish_record", "id": str(kuaishou_args["publishRecordId"])}],
            "constraints": {},
            "missingFields": [],
            "executionPlan": [{"skill": "kuaishou-analytics", "action": "metrics"}],
            "riskLevel": "low",
            "nextState": "answer",
            "skillCall": {"skill": "kuaishou-analytics", "action": "metrics", "params": kuaishou_args},
            "tools": [("get_published_video_metrics", kuaishou_args)],
        }
    local_tools = []
    local_skill_call = None
    if _agent_skill_catalog_request(text):
        local_tools = [
            ("load_skill", {"name": "project-skill-catalog"}),
            ("list_project_skills", {}),
        ]
        local_skill_call = {"skill": "project-skill-catalog", "action": "list", "params": {}}
    elif any(word in lowered for word in ("工作流设置", "处理设置", "字幕设置")):
        local_tools = [("get_workflow_settings", {})]
    elif "账号" in lowered and any(word in lowered for word in ("状态", "情况", "信息", "查询", "查看")):
        local_tools = [("get_account_status", {})]
    elif _agent_has_pending_download_request(text):
        local_tools = [
            ("load_skill", {"name": "youtube-pending-downloads"}),
            ("list_pending_download_videos", {}),
        ]
        local_skill_call = {"skill": "youtube-pending-downloads", "action": "list", "params": {}}
    elif _agent_has_selected_video_lead_request(text):
        local_tools = [("load_skill", {"name": "video-leads"}), ("get_selected_video_leads", {})]
        local_skill_call = {"skill": "video-leads", "action": "list_selected", "params": {}}
    elif "素材库" in lowered or ("素材" in lowered and any(word in lowered for word in ("查询", "查看", "哪些", "状态"))):
        local_tools = [("list_material_records", {})]
    elif _agent_has_local_video_status_request(text):
        if any(word in lowered for word in ("失败", "异常", "报错")):
            local_tools = [("list_failed_jobs", {})]
        elif "已发布" in lowered or "发布了" in lowered:
            local_tools = [("list_videos_by_status", {"status": "published"}), ("list_publish_tasks", {})]
        elif "未发布" in lowered or "已处理" in lowered or "处理后" in lowered:
            local_tools = [("list_videos_by_status", {"status": "processed"})]
        elif "已下载" in lowered or "下载了" in lowered:
            local_tools = [("list_videos_by_status", {"status": "downloaded"})]
        else:
            local_tools = [("list_videos_by_status", {"status": "downloaded"})]
    if local_tools:
        route = {
            "version": AGENT_INTENT_VERSION,
            "intent": "diagnose_run",
            "specialist": "asset_runtime_diagnostics",
            "specialistLabel": "素材与运行诊断",
            "targetObjects": [],
            "constraints": {},
            "missingFields": [],
            "executionPlan": [{"tool": name} for name, _args in local_tools],
            "riskLevel": "low",
            "nextState": "answer",
            "tools": local_tools,
        }
        if local_skill_call:
            route["skillCall"] = local_skill_call
        return route
    if _agent_search_request(text):
        search_request = _agent_search_request(text) or {}
        tools = [
            ("load_skill", {"name": "youtube-video-search"}),
            ("search_youtube_candidates", search_request),
        ] if search_request.get("query") else []
        if not tools:
            return {
                "version": AGENT_INTENT_VERSION,
                "intent": "discover_videos",
                "specialist": "discovery",
                "specialistLabel": "采集发现",
                "targetObjects": [], "constraints": {}, "missingFields": ["query"],
                "executionPlan": [], "riskLevel": "low", "nextState": "needs_clarification", "tools": [],
            }
        return {
            "version": AGENT_INTENT_VERSION,
            "intent": "discover_videos",
            "specialist": "discovery",
            "specialistLabel": "采集发现",
            "targetObjects": [],
            "constraints": {key: value for key, value in search_request.items() if key != "query"},
            "missingFields": [],
            "executionPlan": [{"tool": name} for name, _args in tools],
            "riskLevel": "low",
            "nextState": "answer",
            "skillCall": {
                "skill": "youtube-video-search",
                "action": "search",
                "params": search_request,
            },
            "tools": tools,
        }
    has_video = bool(context.get("videoSelection") or (context.get("videoContext") or {}).get("videoId"))
    if any(word in lowered for word in ("下载", "处理", "转写", "字幕", "剪辑", "发布", "分发")):
        intent = "publish_content" if any(word in lowered for word in ("发布", "分发")) else "process_media"
        missing = [] if has_video else ["targetObjects"]
        if intent == "publish_content" and "平台" not in lowered:
            missing.append("platform")
        return {
            "version": AGENT_INTENT_VERSION,
            "intent": intent,
            "specialist": "content_publishing" if intent == "publish_content" else "media_processing",
            "specialistLabel": "内容发布" if intent == "publish_content" else "处理制作",
            "targetObjects": [{"type": "video", "id": str((context.get("videoContext") or {}).get("videoId") or "")}]
            if (context.get("videoContext") or {}).get("videoId") else [],
            "constraints": {},
            "missingFields": missing,
            "executionPlan": [],
            "riskLevel": "high" if intent == "publish_content" else "medium",
            "nextState": "needs_clarification" if missing else "proposal_ready",
            "tools": [],
        }
    return None


def build_agent_clarification(field, question, options, *, current=1, total=None, can_skip=True, expires_at=None):
    """创建单题澄清协议；选项由后端传入并限制为 2 至 4 项。"""
    valid_options = [item for item in (options or []) if isinstance(item, dict)][:4]
    if len(valid_options) < 2:
        raise ValueError("澄清选项必须为 2 至 4 个")
    recommended = [item for item in valid_options if item.get("recommended")]
    if len(recommended) > 1:
        raise ValueError("澄清只能有一个推荐项")
    now = _time.time()
    return {
        "version": AGENT_CLARIFICATION_VERSION,
        "clarificationId": _secrets.token_urlsafe(12),
        "questionId": _secrets.token_urlsafe(12),
        "field": str(field or ""),
        "question": str(question or ""),
        "options": valid_options,
        "current": max(1, int(current or 1)),
        "total": max(1, int(total or current or 1)),
        "canSkip": bool(can_skip),
        "expiresAt": expires_at or _datetime.datetime.fromtimestamp(now + _AGENT_APPROVAL_TTL_SECONDS, _datetime.timezone.utc).isoformat().replace("+00:00", "Z"),
    }


def _agent_requested_import_action(message):
    text = str(message or "").lower()
    has_publish = any(word in text for word in ("发布", "分发", "publish"))
    has_process = any(word in text for word in ("处理", "转写", "字幕", "剪辑", "process"))
    if has_publish:
        return "workflow_publish_scheduled" if _agent_requested_schedule(message) else "workflow_publish"
    if has_process:
        return "workflow_process"
    return "download" if "下载" in text or _re.search(r"\bdownload\b", text, _re.I) else ""


def _select_agent_tools(message):
    intent = _agent_intent_route(message) if (AGENT_INTENT_ORCHESTRATION_ENABLED or _agent_skill_catalog_request(message)) else None
    if intent is not None and intent.get("tools") is not None:
        selected = list(intent.get("tools") or [])[:AGENT_MAX_TOOL_CALLS]
        agent_telemetry_event(
            "agent_intent_routed",
            input_data={"message": message},
            output_data={
                "version": intent.get("version"),
                "intent": intent.get("intent"),
                "specialist": intent.get("specialist"),
                "risk_level": intent.get("riskLevel"),
                "tool_count": len(selected),
            },
        )
        return selected
    text = str(message or "").lower()
    tools = []
    youtube_url = _agent_youtube_url(message)
    if _agent_has_pending_download_request(message):
        tools.extend([
            ("load_skill", {"name": "youtube-pending-downloads"}),
            ("list_pending_download_videos", {}),
        ])
    elif youtube_url:
        tools.append(("inspect_youtube_url", {"url": youtube_url}))
    else:
        search_request = _agent_search_request(message)
        if search_request and search_request.get("query"):
            tools.extend([
                ("load_skill", {"name": "youtube-video-search"}),
                ("search_youtube_candidates", search_request),
            ])
    if any(word in text for word in ["工作流设置", "处理设置", "字幕设置"]):
        tools.append(("get_workflow_settings", {}))
    if any(word in text for word in ["素材库", "素材"]):
        tools.append(("list_material_records", {}))
    if any(word in text for word in ["待处理", "初始", "还没处理"]):
        tools.append(("list_videos_by_status", {"status": "downloaded"}))
    if "已下载" in text or "下载了" in text:
        tools.append(("list_videos_by_status", {"status": "downloaded"}))
    if any(word in text for word in ["已处理", "处理后", "未发布"]):
        tools.append(("list_videos_by_status", {"status": "processed"}))
    if "已发布" in text or "发布了" in text:
        tools.extend([("list_videos_by_status", {"status": "published"}), ("list_publish_tasks", {})])
    if any(word in text for word in ["发布计划", "待发布计划", "待确认动作", "发布建议"]):
        tools.append(("generate_pending_publish_plan", {}))
    if "失败" in text or "异常" in text or "报错" in text:
        tools.append(("list_failed_jobs", {}))
    if "账号" in text:
        tools.append(("get_account_status", {}))
    if "agent" in text and any(word in text for word in ["运行", "诊断", "耗时", "工具", "失败", "效果", "质量", "评估", "监控", "trace"]):
        tools.append(("get_agent_run_overview", {}))
    if "平台" in text or "哪" in text and "发" in text:
        tools.append(("get_video_detail", {"query": message}))
    if any(word in text for word in ["文案", "怎么改", "拦截", "质检"]):
        tools.append(("get_video_detail", {"query": message}))
    deduped = []
    seen = set()
    for name, args in tools:
        key = (name, _json.dumps(args, ensure_ascii=False, sort_keys=True))
        if key in seen:
            continue
        seen.add(key)
        deduped.append((name, args))
    selected = deduped[:AGENT_MAX_TOOL_CALLS]
    agent_telemetry_event(
        "tool_select",
        input_data={"message": message},
        output_data={"tools": [name for name, _args in selected], "count": len(selected)},
    )
    return selected


def _run_agent_tool_raw(name, args, session_id=""):
    args = _normalize_agent_tool_args(name, args)
    if name == "load_skill":
        return load_skill(args.get("name") or "")
    if name == "list_project_skills":
        return list_project_skills()
    if name == "read_skill_reference":
        return read_skill_reference(args.get("name") or "", args.get("path") or "")
    if name == "prepare_video_action":
        return prepare_video_action(args.get("action") or "", session_id=session_id)
    if name == "prepare_copywriting_proposal":
        return create_agent_copywriting_proposal(session_id, args.get("request") or "", {})
    if name == "get_workflow_settings":
        return get_workflow_settings(_agent_current_user_id())
    if name == "list_material_records":
        return agent_list_material_records(args.get("keyword") or "", args.get("limit"))
    if name == "list_videos_by_status":
        return list_videos_by_status(args.get("status"), args.get("limit"))
    if name == "list_pending_download_videos":
        return list_pending_download_videos(args.get("limit"))
    if name == "get_video_detail":
        return get_video_detail(args.get("query") or "")
    if name == "get_selected_video_leads":
        return get_selected_video_leads(args.get("limit"))
    if name == "start_viral_video_analysis":
        return create_viral_agent_search(
            args.get("keyword") or "",
            text=args.get("requestText") or "",
            limit=args.get("limit"),
            language=args.get("language") or "",
            analysis_mode=args.get("analysisMode") or "metadata_only",
        )
    if name == "get_viral_analysis_board":
        return {"batches": list_viral_batches(status=args.get("status") or "")}
    if name == "execute_viral_analysis_action":
        return execute_viral_action(args.get("action"), args.get("itemIds") or [])
    if name == "get_publish_platforms":
        return get_publish_platforms(args.get("videoId") or "")
    if name == "list_publish_tasks":
        return agent_list_publish_tasks(args.get("limit"))
    if name == "generate_pending_publish_plan":
        return generate_pending_publish_plan(args.get("limit"))
    if name == "list_failed_jobs":
        return list_failed_jobs(args.get("limit"))
    if name == "get_account_status":
        return get_account_status()
    if name == "get_agent_run_overview":
        return get_agent_observability(args.get("limit"))
    handled, result = run_kuaishou_agent_tool(name, args)
    if handled:
        return result
    handled, result = run_douyin_agent_tool(name, args)
    if handled:
        return result
    if name == "search_youtube_candidates":
        original_query = args.get("query") or ""
        search_query = _agent_english_search_query(original_query, session_id=session_id)
        result = search_youtube_candidates(
            search_query, args.get("limit"), args.get("publishedAfter"), args.get("minViews"),
            args.get("maxViews"), args.get("minDurationSeconds"), args.get("maxDurationSeconds"),
            args.get("publishedBefore"),
        )
        result["query"] = original_query
        result["searchQuery"] = search_query
        return result
    if name == "inspect_youtube_url":
        return inspect_youtube_url(args.get("url"))
    raise ValueError(f"Agent 工具不在白名单中: {name}")


def _run_agent_tool(name, args, session_id=""):
    started_at = _time.time()
    is_viral_tool = name in _VIRAL_ANALYSIS_TOOL_NAMES
    if is_viral_tool:
        backend_logger.info(
            "viral agent tool started : session_id = %s | tool = %s | status = running",
            session_id or "-", name,
        )
    try:
        result = _run_agent_tool_raw(name, args, session_id=session_id)
    except Exception as exc:
        if is_viral_tool:
            backend_logger.exception(
                "viral agent tool failed : session_id = %s | tool = %s | status = failed | duration_ms = %s | error_type = %s",
                session_id or "-", name, round((_time.time() - started_at) * 1000), type(exc).__name__,
            )
        agent_telemetry_event(
            f"tool.{name}",
            input_data={"tool": name, "args": args},
            output_data={"status": "failed", "error_type": type(exc).__name__},
            as_type="tool",
        )
        raise
    if is_viral_tool:
        backend_logger.info(
            "viral agent tool completed : session_id = %s | tool = %s | status = success | duration_ms = %s",
            session_id or "-", name, round((_time.time() - started_at) * 1000),
        )
    agent_telemetry_event(
        f"tool.{name}",
        input_data={"tool": name, "args": args},
        output_data={"status": "success", "result": result},
        metadata={"duration_ms": round((_time.time() - started_at) * 1000, 2)},
        as_type="tool",
    )
    return result
