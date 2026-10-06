"""把已验证的 Skill/action 映射到现有 Agent Tool 白名单。"""

from __future__ import annotations


_AGENT_SKILL_TOOL_MAP = {
    ("project-skill-catalog", "list"): lambda params: [("list_project_skills", {})],
    ("youtube-video-search", "search"): lambda params: [("search_youtube_candidates", dict(params))],
    ("youtube-pending-downloads", "list"): lambda params: [("list_pending_download_videos", dict(params))],
    ("video-leads", "list_selected"): lambda params: [("get_selected_video_leads", dict(params))],
    ("viral-video-analysis", "start"): lambda params: [("start_viral_video_analysis", dict(params))],
    ("viral-video-board-query", "list"): lambda params: [("get_viral_analysis_board", dict(params))],
    ("viral-video-board-query", "get"): lambda params: [("get_viral_analysis_board", dict(params))],
    ("kuaishou-analytics", "metrics"): lambda params: [("get_published_video_metrics", dict(params))],
    ("kuaishou-analytics", "list_videos"): lambda params: [("list_account_video_metrics", dict(params))],
    ("kuaishou-analytics", "comments"): lambda params: [("get_published_video_comments", dict(params))],
    ("douyin-analytics", "metrics"): lambda params: [("get_douyin_video_metrics", dict(params))],
    ("douyin-analytics", "list_videos"): lambda params: [("list_douyin_video_metrics", dict(params))],
    ("local-video-status", "list_by_status"): lambda params: [("list_videos_by_status", dict(params))],
    ("local-video-status", "detail"): lambda params: [("get_video_detail", {"query": params["query"]})],
    ("local-video-status", "publish_records"): lambda params: [("get_publish_platforms", {"videoId": params["videoId"]})],
    ("local-video-status", "list_selected"): lambda params: [("get_selected_video_leads", dict(params))],
    ("material-library", "list"): lambda params: [("list_material_records", dict(params))],
    ("account-status", "get"): lambda params: [("get_account_status", {})],
    ("workflow-diagnostics", "settings"): lambda params: [("get_workflow_settings", {})],
    ("workflow-diagnostics", "failed_jobs"): lambda params: [("list_failed_jobs", dict(params))],
    ("workflow-diagnostics", "agent_overview"): lambda params: [("get_agent_run_overview", dict(params))],
    ("publish-management", "readiness_plan"): lambda params: [("generate_pending_publish_plan", dict(params))],
    ("publish-management", "list_tasks"): lambda params: [("list_publish_tasks", dict(params))],
    ("publish-management", "prepare_publish"): lambda params: [("prepare_video_action", {"action": params["action"]})],
    ("publish-management", "prepare_copywriting"): lambda params: [("prepare_copywriting_proposal", dict(params))],
    ("video-processing", "prepare"): lambda params: [("prepare_video_action", {"action": params["action"]})],
}


def _agent_skill_tool_specs(skill, action, params):
    if skill == "youtube-url-import" and action in {"inspect", "prepare_import"}:
        return [("inspect_youtube_url", {"url": url}) for url in params.get("urls") or []]
    if skill == "viral-video-board-action" and action in {
        "import", "download", "process", "import_download", "import_download_process",
    }:
        return [("execute_viral_analysis_action", {"action": action, "itemIds": params.get("itemIds") or []})]
    factory = _AGENT_SKILL_TOOL_MAP.get((skill, action))
    if not factory:
        raise ValueError(f"Skill action 尚未绑定工具: {skill}.{action}")
    return factory(params)


def _agent_skill_call_with_parsed_params(model_call, message):
    call = dict(model_call or {})
    params = dict(call.get("params") or {})
    skill = str(call.get("skill") or "")
    action = str(call.get("action") or "")
    if skill == "youtube-url-import" and action in {"inspect", "prepare_import"}:
        urls = _agent_youtube_urls(message)
        if len(urls) > _AGENT_YOUTUBE_URL_IMPORT_MAX:
            raise ValueError(f"一次最多处理 {_AGENT_YOUTUBE_URL_IMPORT_MAX} 个 YouTube 链接。")
        if urls:
            params["urls"] = urls
    if skill == "youtube-video-search" and action == "search":
        for key, value in _agent_search_filters(message).items():
            params.setdefault(key, value)
    if skill == "viral-video-analysis" and action == "start":
        limit = _agent_search_filters(message).get("limit")
        if limit is not None:
            params.setdefault("limit", limit)
    call["params"] = params
    return call


def prepare_agent_skill_call(model_call, *, message="", session_id="", page_context=None, selected_video_ids=None):
    """加载被选 Skill 并生成受 manifest 约束的 Tool 调用，不执行 Tool。"""
    validated = validate_skill_call(_agent_skill_call_with_parsed_params(model_call, message))
    envelope = build_agent_skill_call(
        validated["skill"],
        validated["action"],
        validated["params"],
        session_id=session_id,
        page_context=page_context,
        selected_video_ids=selected_video_ids,
    )
    manifest = get_agent_skill_manifest(envelope["skill"])
    action_spec = manifest["actions"][envelope["action"]]
    tool_specs = _agent_skill_tool_specs(envelope["skill"], envelope["action"], envelope["params"])
    allowed_tools = set(action_spec.get("allowedTools") or [])
    unknown = [name for name, _args in tool_specs if name not in allowed_tools]
    if unknown:
        raise PermissionError(f"Skill action 未授权工具: {unknown[0]}")
    if envelope["skill"] == "viral-video-board-action":
        video_context = (page_context or {}).get("videoContext") if isinstance(page_context, dict) else {}
        video_context = video_context if isinstance(video_context, dict) else {}
        requested_ids = set(envelope["params"].get("itemIds") or [])
        context_id = str(video_context.get("viralItemId") or "").strip()
        if video_context.get("source") != "viral-analysis" and not _viral_board_reference(message, page_context or {}):
            raise PermissionError("看板动作需要有效的看板上下文或条目 ID")
        if context_id and context_id not in requested_ids:
            raise PermissionError("Skill 参数与当前看板条目不匹配")
    return envelope, load_skill(envelope["skill"]), tool_specs
