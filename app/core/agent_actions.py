"""Agent 导入、处理与发布提案动作。"""


def _agent_compact_candidate(item):
    item = item if isinstance(item, dict) else {}
    try:
        duration_seconds = float(item.get("durationSeconds") or 0)
    except (TypeError, ValueError):
        duration_seconds = 0
    title = str(item.get("title") or "")
    translated_title = str(item.get("translatedTitle") or item.get("chineseTitle") or "").strip()
    return {
        "id": str(item.get("id") or ""),
        "title": title,
        "originalTitle": title,
        "translatedTitle": translated_title,
        "titleTranslationStatus": str(item.get("titleTranslationStatus") or ("native" if translated_title == title and title else "pending")),
        "channel": str(item.get("channel") or ""),
        "duration": str(item.get("duration") or ""),
        "publishedAt": str(item.get("publishedAt") or ""),
        "url": str(item.get("url") or ""),
        "thumbnail": str(item.get("thumbnail") or ""),
        "subscribers": str(item.get("subscribers") or ""),
        "durationSeconds": duration_seconds,
        "viewCount": int(item.get("viewCount") or 0),
        "groupId": item.get("groupId"),
        "groupName": str(item.get("groupName") or ""),
    }


def _agent_resolve_import_group(name, groups=None):
    value = str(name or "").strip().casefold()
    if not value:
        return None, ""
    groups = list(groups if groups is not None else _agent_youtube_groups())
    exact = [item for item in groups if str(item.get("name") or "").strip().casefold() == value]
    matches = exact or [item for item in groups if str(item.get("name") or "").strip().casefold().startswith(value)]
    if len(matches) != 1:
        return None, ""
    item = matches[0]
    return int(item.get("id") or 0), str(item.get("name") or "")


def _agent_translate_import_title(title):
    title = str(title or "").strip()
    if not title:
        return "", "empty"
    if _re.search(r"[\u4e00-\u9fff]", title):
        return title, "native"
    translator = globals().get("_translate_source_titles")
    if not callable(translator):
        return "", "unavailable"
    try:
        translated = translator([title])
        item = translated[0] if translated else {}
        return str(item.get("translatedTitle") or "").strip(), str(item.get("status") or "failed")
    except Exception as exc:
        _logging.warning("Agent candidate title translation failed : error_type = %s", type(exc).__name__)
        return "", "failed"


def _agent_translate_import_titles(candidates):
    pending = [item for item in candidates or [] if not str(item.get("translatedTitle") or "").strip()]
    if not pending:
        return candidates
    translator = globals().get("_translate_source_titles")
    if not callable(translator):
        return candidates
    translated = translator([item.get("title") or "" for item in pending])
    for candidate, result in zip(pending, translated):
        candidate["translatedTitle"] = str(result.get("translatedTitle") or "").strip()
        candidate["titleTranslationStatus"] = str(result.get("status") or "failed")
    return candidates


def _agent_group_intent(message, page_context=None):
    text = str(message or "").strip()
    lowered = text.lower()
    context_group_id = (page_context or {}).get("groupId")
    if not any(word in lowered for word in ("分组", "归类", "分类", "group")):
        return ("id", context_group_id) if context_group_id not in (None, "") else ("default", "")
    match = _re.search(
        r"(?:导入|放入|放进|加入|加到|添加到|存入|归类|分类)\s*(?:到|至)?\s*([^，,。；;!?！\n]+?)\s*(?:的\s*)?(?:视频)?分组",
        text,
        _re.I,
    )
    if match:
        name = str(match.group(1) or "").strip()
    else:
        match = _re.search(
            r"(?:分组|group)\s*(?:为|是|到|：|:)??\s*([^，,。；;!?！\n]+)",
            text,
            _re.I,
        )
        name = str(match.group(1) or "").strip() if match else ""
    name = _re.sub(r"(?:视频)?分组(?:中|里)?$", "", name).strip(" ：:，,。.!！？\"'“”‘’")
    if name and name.lower() not in {"中", "里", "其他", "other"}:
        return "name", name
    return "ambiguous", ""


def _agent_group_creation_intent(message):
    text = str(message or "").strip()
    match = _re.search(
        r"(?:创建|新建|建立|新增|添加)\s*(?:一个|一個)?\s*(?:新的?)?\s*(?:视频)?分组\s*(?:(?:叫做?|名为|名称为)\s*)?[：:]?\s*[\"'“”‘’]?([^，,。；;!?！\n\"'“”‘’]+)[\"'“”‘’]?",
        text,
        _re.I,
    )
    if not match:
        return ""
    return str(match.group(1) or "").strip()


def _agent_similar_group(name, groups):
    value = str(name or "").strip().casefold()
    if len(value) < 2:
        return None
    for item in groups:
        candidate = str(item.get("name") or "").strip()
        lowered = candidate.casefold()
        if value in lowered or lowered in value:
            return item
        common = {char for char in value if char.strip()} & {char for char in lowered if char.strip()}
        if len(common) >= 2:
            return item
    return None


def _agent_youtube_groups():
    payload = list_youtube_video_groups(_agent_current_user_id())
    return list((payload or {}).get("items") or [])


def _agent_group_approval_options(groups):
    options = [
        {
            "id": f"group:{item.get('id')}",
            "value": int(item.get("id") or 0),
            "label": item.get("name") or "未命名分组",
            "description": f"导入到 {item.get('name') or '该分组'}。",
        }
        for item in groups
        if item.get("id")
    ]
    options.append({
        "id": "other",
        "label": "Other（其他）",
        "description": "输入已有分组名称进行匹配，不会自动创建分组。",
        "requiresInput": True,
    })
    return options


def _agent_public_approval_request(request):
    return {
        key: value
        for key, value in (request or {}).items()
        if key not in {"sessionId", "originalMessage", "resolvedValue"}
    }


def _agent_create_group_approval(session_id, message, groups, reason=""):
    request_id = _secrets.token_urlsafe(24)
    request = {
        "requestId": request_id,
        "sessionId": session_id,
        "type": "youtube_import_group",
        "question": "请选择 YouTube 视频导入的目标分组",
        "plan": "读取 YouTube URL 元数据后，将视频线索导入你选择的已有分组。确认前不会写入线索列表。",
        "options": _agent_group_approval_options(groups),
        "status": "pending",
        "reason": reason or "用户未明确指定已有分组。",
        "originalMessage": str(message or ""),
        "createdAt": _time.time(),
        "expiresAt": _time.time() + _AGENT_APPROVAL_TTL_SECONDS,
    }
    updater = globals().get("update_agent_session_context")
    if callable(updater):
        updater(session_id, {"pendingApproval": request})
    backend_logger.info(
        "Agent approval requested : request_id = %s | type = youtube_import_group | option_count = %s",
        request_id,
        len(request["options"]),
    )
    return _agent_public_approval_request(request)


def _agent_create_combined_import_approval(session_id, message, tool_results, group_name, group_id=None, reuse=False):
    items = []
    for entry in tool_results or []:
        result = entry.get("result") or {}
        item = result.get("item") if entry.get("tool") == "inspect_youtube_url" else None
        if item:
            items.append(_agent_compact_candidate(item))
    if not items:
        return None
    request_id = _secrets.token_urlsafe(24)
    action = f"复用已有分组“{group_name}”" if reuse else f"创建新分组“{group_name}”"
    video_details = "\n".join(
        f"- {item.get('title') or 'YouTube 视频'}\n  {item.get('url') or '-'}"
        for item in items
    )
    request = {
        "requestId": request_id,
        "sessionId": session_id,
        "type": "youtube_import_combined",
        "question": "请确认分组与 YouTube 线索导入",
        "plan": f"确认后将{action}，并把以下 YouTube 视频线索导入该分组：\n{video_details}\n只导入线索，不会下载、处理或发布。",
        "options": [
            {"id": "approve_execute", "label": "确认并导入", "description": "执行分组创建或复用，并写入 YouTube 线索。"},
            {"id": "reject", "label": "取消", "description": "不创建分组，也不导入线索。"},
        ],
        "status": "pending",
        "reason": "请核对视频和目标分组后确认。",
        "originalMessage": str(message or ""),
        "groupName": group_name,
        "groupId": group_id,
        "reuseGroup": bool(reuse),
        "items": items,
        "createdAt": _time.time(),
        "expiresAt": _time.time() + _AGENT_APPROVAL_TTL_SECONDS,
    }
    updater = globals().get("update_agent_session_context")
    if callable(updater):
        updater(session_id, {"pendingApproval": request})
    backend_logger.info(
        "Agent approval requested : request_id = %s | type = youtube_import_combined | item_count = %s",
        request_id,
        len(items),
    )
    return _agent_public_approval_request(request)


def _agent_create_group_clarification(session_id, message, requested_name, match):
    request_id = _secrets.token_urlsafe(24)
    matched_name = str(match.get("name") or "")
    request = {
        "requestId": request_id,
        "sessionId": session_id,
        "type": "youtube_group_clarification",
        "question": f"你提到的“{requested_name}”是否指已有的“{matched_name}”分组？",
        "plan": "确认后我会把 YouTube URL 导入该已有分组；如果不是，请输入要创建的新分组名称。",
        "options": [
            {"id": "use_similar", "value": int(match.get("id") or 0), "label": f"是，使用“{matched_name}”", "description": "复用已有分组，不创建重复分组。"},
            {"id": "create_other", "label": "不是，创建其他分组", "description": "输入新的分组名称。", "requiresInput": True},
        ],
        "status": "pending",
        "reason": "检测到名称相近的已有分组。",
        "originalMessage": str(message or ""),
        "requestedGroupName": requested_name,
        "createdAt": _time.time(),
        "expiresAt": _time.time() + _AGENT_APPROVAL_TTL_SECONDS,
    }
    updater = globals().get("update_agent_session_context")
    if callable(updater):
        updater(session_id, {"pendingApproval": request})
    backend_logger.info(
        "Agent approval requested : request_id = %s | type = youtube_group_clarification | group_name = %s",
        request_id,
        requested_name,
    )
    return _agent_public_approval_request(request)


def _agent_combined_import_result(request):
    owner_id = _agent_current_user_id()
    group_id = request.get("groupId")
    group_name = str(request.get("groupName") or "").strip()
    if group_id in (None, ""):
        existing = next((item for item in _agent_youtube_groups() if str(item.get("name") or "").casefold() == group_name.casefold()), None)
        if existing:
            group_id, group_name = int(existing.get("id") or 0), str(existing.get("name") or group_name)
        else:
            try:
                created = create_youtube_video_group(group_name, owner_id)
                group_id, group_name = int(created["id"]), str(created.get("name") or group_name)
            except ValueError as exc:
                if "已存在" not in str(exc):
                    raise
                existing = next((item for item in _agent_youtube_groups() if str(item.get("name") or "").casefold() == group_name.casefold()), None)
                if not existing:
                    raise
                group_id, group_name = int(existing.get("id") or 0), str(existing.get("name") or group_name)
    created = []
    duplicate = []
    failed = []
    for item in request.get("items") or []:
        try:
            saved = save_one_youtube_video(item, "Agent URL 导入", owner_id, group_id=group_id)
            if saved.get("decision") == "blacklisted":
                failed.append({
                    "id": item.get("id") or "",
                    "message": f"原作者 {item.get('channel') or '未知作者'} 在你的黑名单中，视频未导入。",
                })
                continue
            (created if saved.get("decision") == "created" else duplicate).append(saved.get("item") or item)
        except Exception as exc:
            _logging.exception("Agent 合并导入失败 : video_id = %s | error_type = unexpected", item.get("id") or "-")
            failed.append({"id": item.get("id") or "", "message": sanitize_agent_output(str(exc))[:200]})
    return {
        "groupId": group_id,
        "groupName": group_name,
        "createdCount": len(created),
        "duplicateCount": len(duplicate),
        "failedCount": len(failed),
        "message": f"已将 {len(created)} 个 YouTube 线索导入分组“{group_name}”，重复 {len(duplicate)} 个。",
        "failed": failed,
    }


def _agent_create_task_approval(session_id, message):
    request_id = _secrets.token_urlsafe(24)
    now = _time.time()
    request = {
        "requestId": request_id,
        "sessionId": session_id,
        "type": "task_meaning",
        "question": "请确认 Agent 对这项任务的理解和下一步",
        "plan": f"任务内容：{str(message or '').strip()}\n\n确认前不会执行写入、下载、处理或发布操作。",
        "options": list(_AGENT_APPROVAL_OPTIONS),
        "status": "pending",
        "reason": "该请求包含明确的计划或审批意图。",
        "originalMessage": str(message or ""),
        "createdAt": now,
        "expiresAt": now + _AGENT_APPROVAL_TTL_SECONDS,
    }
    updater = globals().get("update_agent_session_context")
    if callable(updater):
        updater(session_id, {"pendingApproval": request})
    backend_logger.info(
        "Agent approval requested : request_id = %s | type = task_meaning | option_count = %s",
        request_id,
        len(request["options"]),
    )
    return _agent_public_approval_request(request)


def _agent_prepare_import_group(session_id, message, page_context):
    session = get_agent_session(session_id) if session_id and callable(globals().get("get_agent_session")) else None
    saved_context = (session or {}).get("context") if isinstance(session, dict) else {}
    saved_request = saved_context.get("pendingApproval") if isinstance(saved_context, dict) else None
    if (
        isinstance(saved_request, dict)
        and saved_request.get("type") == "youtube_import_group"
        and saved_request.get("status") == "resolved"
        and (saved_request.get("originalMessage") == str(message or "")
             or page_context.get('checkpointApprovalRequestId') == saved_request.get('requestId'))
    ):
        resolved_id = saved_request.get("resolvedValue")
        resolved_name = next(
            (str(item.get("name") or "") for item in _agent_youtube_groups() if int(item.get("id") or 0) == int(resolved_id or 0)),
            "",
        )
        page_context["youtubeImportGroupId"] = resolved_id
        page_context["youtubeImportGroupName"] = resolved_name
        return None, resolved_id, resolved_name
    if (
        isinstance(saved_request, dict)
        and saved_request.get("type") == "youtube_group_clarification"
        and saved_request.get("status") == "resolved"
        and (saved_request.get("originalMessage") == str(message or "")
             or page_context.get('checkpointApprovalRequestId') == saved_request.get('requestId'))
    ):
        resolved_id = saved_request.get("resolvedValue")
        if saved_request.get("choice") == "use_similar" and resolved_id not in (None, ""):
            resolved_name = next(
                (str(item.get("name") or "") for item in _agent_youtube_groups() if int(item.get("id") or 0) == int(resolved_id)),
                "",
            )
            page_context["youtubeImportGroupId"] = resolved_id
            page_context["youtubeImportGroupName"] = resolved_name
            page_context["youtubeImportCombined"] = True
            return None, resolved_id, resolved_name
        if saved_request.get("reuseExisting") and resolved_id not in (None, ""):
            resolved_name = next(
                (str(item.get("name") or "") for item in _agent_youtube_groups() if int(item.get("id") or 0) == int(resolved_id)),
                "",
            )
            page_context["youtubeImportGroupId"] = resolved_id
            page_context["youtubeImportGroupName"] = resolved_name
            page_context["youtubeImportCombined"] = True
            return None, resolved_id, resolved_name
        requested_name = str(saved_request.get("inputValue") or "").strip()
        if requested_name:
            page_context["youtubeImportGroupCreateName"] = requested_name
            page_context["youtubeImportCombined"] = True
            return None, None, requested_name
    intent, value = _agent_group_intent(message, page_context)
    groups = _agent_youtube_groups() if intent in {"name", "ambiguous", "id"} else []
    if intent == "default":
        return None, None, ""
    if intent == "id":
        try:
            group_id = int(value)
        except (TypeError, ValueError):
            return _agent_create_group_approval(session_id, message, groups, "分组标识无效。"), None, ""
        match = next((item for item in groups if int(item.get("id") or 0) == group_id), None)
        if not match:
            return _agent_create_group_approval(session_id, message, groups, "指定分组不存在。"), None, ""
        return None, group_id, match.get("name") or ""
    if intent == "ambiguous":
        return _agent_create_group_approval(session_id, message, groups), None, ""
    creation_name = _agent_group_creation_intent(message)
    if creation_name:
        exact_id, exact_name = _agent_resolve_import_group(creation_name, groups)
        if exact_id:
            page_context["youtubeImportGroupId"] = exact_id
            page_context["youtubeImportGroupName"] = exact_name
            page_context["youtubeImportGroupReuse"] = True
            page_context["youtubeImportCombined"] = True
            return None, exact_id, exact_name
        similar = _agent_similar_group(creation_name, groups)
        if similar:
            return _agent_create_group_clarification(session_id, message, creation_name, similar), None, ""
        page_context["youtubeImportGroupCreateName"] = creation_name
        return None, None, creation_name
    group_id, group_name = _agent_resolve_import_group(value, groups)
    if not group_id:
        similar = _agent_similar_group(value, groups)
        if similar:
            return _agent_create_group_clarification(session_id, message, value, similar), None, ""
        return _agent_create_group_approval(session_id, message, groups, "未找到唯一已有分组。"), None, ""
    return None, group_id, group_name


def _agent_import_approval(session_id, message, page_context, tool_results):
    has_candidates = any(
        item.get("tool") in {"inspect_youtube_url", "search_youtube_candidates"}
        and bool((item.get("result") or {}).get("item") or (item.get("result") or {}).get("items"))
        for item in tool_results or []
    )
    if not has_candidates:
        return None
    session = get_agent_session(session_id) if session_id and callable(globals().get("get_agent_session")) else None
    saved_context = (session or {}).get("context") if isinstance(session, dict) else {}
    saved_request = saved_context.get("pendingApproval") if isinstance(saved_context, dict) else None
    if isinstance(saved_request, dict) and saved_request.get("status") == "pending" and saved_request.get("type") in {"youtube_import_combined", "youtube_group_clarification"}:
        return _agent_public_approval_request(saved_request)
    if isinstance(saved_request, dict) and saved_request.get("type") == "youtube_import_combined" and saved_request.get("status") == "resolved":
        if saved_request.get("choice") != "approve_execute":
            updater = globals().get("update_agent_session_context")
            if callable(updater):
                updater(session_id, {"pendingApproval": {**saved_request, "status": "cancelled"}})
            page_context["youtubeImportCombinedCompleted"] = True
            page_context["youtubeImportCombinedResult"] = {"message": "已取消分组创建和 YouTube 线索导入。"}
            return None
        result = _agent_combined_import_result(saved_request)
        updater = globals().get("update_agent_session_context")
        if callable(updater):
            updater(session_id, {"pendingApproval": {**saved_request, "status": "completed", "result": result}})
        page_context["youtubeImportCombinedResult"] = result
        page_context["youtubeImportGroupId"] = result.get("groupId")
        page_context["youtubeImportGroupName"] = result.get("groupName") or ""
        page_context["youtubeImportCombinedCompleted"] = True
        return None
    if isinstance(saved_request, dict) and saved_request.get("type") == "youtube_import_combined" and saved_request.get("status") == "completed":
        result = saved_request.get("result") or {}
        page_context["youtubeImportCombinedResult"] = result
        page_context["youtubeImportGroupId"] = result.get("groupId")
        page_context["youtubeImportGroupName"] = result.get("groupName") or ""
        page_context["youtubeImportCombinedCompleted"] = True
        return None
    if isinstance(saved_request, dict) and saved_request.get("type") == "task_meaning":
        if saved_request.get("status") == "pending":
            return _agent_public_approval_request(saved_request)
        if saved_request.get("status") == "resolved":
            return None
    approval, group_id, group_name = _agent_prepare_import_group(session_id, message, page_context)
    if approval:
        return approval
    if group_id not in (None, ""):
        page_context["youtubeImportGroupId"] = group_id
        page_context["youtubeImportGroupName"] = group_name
    create_name = str(page_context.get("youtubeImportGroupCreateName") or "").strip()
    if create_name or page_context.get("youtubeImportCombined"):
        return _agent_create_combined_import_approval(
            session_id,
            message,
            tool_results,
            create_name or group_name,
            group_id=group_id,
            reuse=bool(group_id and not create_name),
        )
    lowered = str(message or "").lower()
    if any(word in lowered for word in ("计划模式", "审批对话框", "确认方案", "exitplanmode")):
        return _agent_create_task_approval(session_id, message)
    return None


def _agent_resolve_approval_request(request_id, session_id, choice, input_value=""):
    with _agent_session_request_guard(session_id):
        session = get_agent_session(session_id) if callable(globals().get("get_agent_session")) else None
        context = (session or {}).get("context") if isinstance(session, dict) else {}
        request = context.get("pendingApproval") if isinstance(context, dict) else None
        if not isinstance(request, dict) or request.get("requestId") != request_id:
            raise ValueError("审批请求不存在或已失效")
        if request.get("status") != "pending":
            raise ValueError("审批请求已处理，请勿重复提交")
        if float(request.get("expiresAt") or 0) <= _time.time():
            raise ValueError("审批请求已失效，请重新发起任务")
        choice = str(choice or "").strip()
        option = next((item for item in request.get("options") or [] if item.get("id") == choice), None)
        if not option:
            raise ValueError("审批选项无效")
        resolved_value = ""
        if option.get("requiresInput"):
            resolved_value = str(input_value or "").strip()
            if not resolved_value:
                raise ValueError("该选项需要输入分组名称")
            if request.get("type") == "youtube_group_clarification" and choice == "create_other":
                _normalize_youtube_group_name(resolved_value)
                match = next(
                    (item for item in _agent_youtube_groups()
                     if str(item.get("name") or "").strip().casefold() == resolved_value.casefold()),
                    None,
                )
                if match:
                    resolved_value = int(match.get("id") or 0)
            else:
                groups = _agent_youtube_groups()
                match = next((item for item in groups if str(item.get("name") or "").strip().casefold() == resolved_value.casefold()), None)
                if not match:
                    raise ValueError("未找到同名已有分组，请重新输入")
                resolved_value = int(match.get("id") or 0)
        elif request.get("type") in {"youtube_import_group", "youtube_group_clarification"}:
            resolved_value = int(option.get("value") or 0)
            if not any(int(item.get("id") or 0) == resolved_value for item in _agent_youtube_groups()):
                raise ValueError("目标分组已不存在，请重新发起审批")
        request = {**request, "status": "resolved", "choice": choice, "resolvedValue": resolved_value, "inputValue": input_value if option.get("requiresInput") else "", "resolvedAt": _time.time()}
        if request.get("type") == "youtube_group_clarification" and choice == "create_other" and isinstance(resolved_value, int):
            request["reuseExisting"] = True
        updater = globals().get("update_agent_session_context")
        if callable(updater):
            updater(session_id, {"pendingApproval": request})
    backend_logger.info(
        "Agent approval resolved : request_id = %s | type = %s | choice = %s",
        request_id,
        request.get("type") or "-",
        choice,
    )
    return {
        "requestId": request_id,
        "status": "resolved",
        "choice": choice,
        "value": resolved_value,
        "resumeMessage": input_value if choice == "refine_plan" else request.get("originalMessage") or "继续执行刚才的任务",
        "shouldResume": choice in {"approve_execute", "approve_step", "refine_plan", "use_similar", "create_other"},
    }


def _cleanup_agent_import_proposals(now=None):
    now = float(now or _time.time())
    expired = [key for key, proposal in _AGENT_IMPORT_PROPOSALS.items() if float(proposal.get("expiresAt") or 0) <= now]
    for key in expired:
        _AGENT_IMPORT_PROPOSALS.pop(key, None)


def _restore_agent_import_proposal(proposal_id, session_id):
    loader = globals().get("get_agent_proposal_state")
    proposal = loader(session_id, "importProposal", proposal_id) if callable(loader) else None
    if not isinstance(proposal, dict) or proposal.get("status") != "pending":
        return None
    try:
        if float(proposal.get("expiresAt") or 0) <= _time.time():
            return None
    except (TypeError, ValueError):
        return None
    return {
        **proposal,
        "proposalId": proposal_id,
        "sessionId": session_id,
        "ownerUserId": proposal.get("ownerUserId"),
        "_persisted": bool(proposal.get("ownerUserId")),
    }


def _agent_claim_proposal(proposals, lock, proposal_id, session_id, proposal_key):
    """Claim one pending proposal before any external side effect is submitted."""
    owner_user_id = _agent_current_user_id()
    with lock:
        proposal = proposals.get(proposal_id)
        if not proposal or proposal.get("sessionId") != session_id:
            return None
        if proposal.get("status") not in (None, "", "pending"):
            return None
        if proposal.get("ownerUserId") not in (None, owner_user_id):
            return None
        claimer = globals().get("claim_agent_proposal_state")
        if (proposal.get("ownerUserId") is not None or proposal.get("_persisted")) and callable(claimer):
            # Persisted proposals must be claimed successfully before any side effect.
            if not claimer(session_id, proposal_id, proposal_key):
                return None
        proposal["status"] = "executing"
        return dict(proposal)


def _agent_release_proposal(proposals, lock, proposal_id, session_id, proposal_key):
    updater = globals().get("update_agent_proposal_state")
    if callable(updater):
        updater(session_id, proposal_id, proposal_key, "pending")
    with lock:
        proposal = proposals.get(proposal_id)
        if proposal and proposal.get("sessionId") == session_id:
            proposal["status"] = "pending"


def _create_agent_import_proposal(session_id, tool_results, page_context, message=""):
    candidates = []
    query = ""
    source = "search"
    for entry in tool_results or []:
        result = entry.get("result") or {}
        if entry.get("tool") == "search_youtube_candidates":
            query = str(result.get("query") or "").strip()
            candidates.extend(result.get("items") or [])
        elif entry.get("tool") == "inspect_youtube_url":
            source = "url"
            item = result.get("item") or {}
            if item:
                candidates.append(item)
                query = str(item.get("url") or "").strip()
    compacted = []
    seen = set()
    for item in candidates:
        candidate = _agent_compact_candidate(item)
        key = candidate["id"] or candidate["url"]
        title_key = _re.sub(r"\s+", " ", candidate["title"].strip().lower())
        channel_key = _re.sub(r"\s+", " ", candidate["channel"].strip().lower())
        duplicate_key = (title_key, channel_key)
        if not key or key in seen or duplicate_key in seen:
            continue
        seen.add(key)
        seen.add(duplicate_key)
        compacted.append(candidate)
    _agent_translate_import_titles(compacted)
    if not compacted:
        return None
    group_id = (page_context or {}).get("youtubeImportGroupId")
    group_name = str((page_context or {}).get("youtubeImportGroupName") or "").strip()
    if group_id in (None, ""):
        group_id = (page_context or {}).get("groupId")
    try:
        group_id = int(group_id) if group_id not in (None, "") else None
    except (TypeError, ValueError):
        group_id = None
    if not group_name and group_id:
        group_name = next(
            (str(item.get("name") or "") for item in _agent_youtube_groups() if int(item.get("id") or 0) == group_id),
            "",
        )
    for candidate in compacted:
        candidate["groupId"] = group_id
        candidate["groupName"] = group_name
    now = _time.time()
    proposal_id = _secrets.token_urlsafe(24)
    requested_action = _agent_requested_import_action(message)
    requested_schedule = _agent_requested_schedule(message)
    scheduled_at = _agent_schedule_with_minimum_lead(requested_schedule) if requested_action == "workflow_publish_scheduled" else ""
    proposal = {
        "proposalId": proposal_id,
        "sessionId": session_id,
        "ownerUserId": _agent_current_user_id(),
        "query": query or "Agent 检索",
        "source": source,
        "groupId": group_id,
        "groupName": group_name or "未分类",
        "requestedAction": requested_action,
        "actionLabel": {
            "download": "导入并下载",
            "workflow_process": "导入、下载并处理",
            "workflow_publish": "导入、下载、处理并发布",
            "workflow_publish_scheduled": "导入、下载、处理并定时发布",
        }.get(requested_action, "导入线索"),
        "platformHints": _agent_execution_platform_hints(message) if requested_action in {"workflow_publish", "workflow_publish_scheduled"} else [],
        "availableAccounts": _agent_available_publish_accounts() if requested_action in {"workflow_publish", "workflow_publish_scheduled"} else [],
        "requiresTargets": requested_action in {"workflow_publish", "workflow_publish_scheduled"},
        "requiresSchedule": requested_action == "workflow_publish_scheduled",
        "scheduledAt": scheduled_at,
        "scheduleNotice": "所选平台要求定时发布时间至少提前 2 小时，已调整为最早可用时间。" if requested_schedule and scheduled_at != requested_schedule else "",
        "status": "pending",
        "items": compacted,
        "expiresAt": now + _AGENT_IMPORT_PROPOSAL_TTL_SECONDS,
    }
    with _AGENT_IMPORT_PROPOSALS_LOCK:
        _cleanup_agent_import_proposals(now)
        _AGENT_IMPORT_PROPOSALS[proposal_id] = proposal
    return {key: value for key, value in proposal.items() if key != "sessionId"}


def _create_candidate_analysis_proposal(session_id, tool_results):
    candidates = []
    for entry in tool_results or []:
        result = entry.get("result") or {}
        if entry.get("tool") == "search_youtube_candidates":
            candidates.extend(result.get("items") or [])
        elif entry.get("tool") == "inspect_youtube_url":
            item = result.get("item") or {}
            if item:
                candidates.append(item)
    compacted = []
    seen = set()
    for item in candidates:
        candidate = _agent_compact_candidate(item)
        key = candidate.get("id") or candidate.get("url")
        if not key or key in seen:
            continue
        seen.add(key)
        compacted.append({
            "id": candidate.get("id") or "",
            "url": candidate.get("url") or "",
            "title": candidate.get("title") or "",
            "channel": candidate.get("channel") or "",
            "viewCount": candidate.get("viewCount") or 0,
            "durationSeconds": candidate.get("durationSeconds") or 0,
            "publishedAt": candidate.get("publishedAt") or "",
            "subscribers": candidate.get("subscribers") or "",
            "metadataScore": candidate.get("metadataScore") or 0,
            "metadataSignals": candidate.get("metadataSignals") or [],
        })
    if not compacted:
        return None
    proposal = {
        "proposalId": _secrets.token_urlsafe(24),
        "sessionId": session_id,
        "ownerUserId": _agent_current_user_id(),
        "status": "pending",
        "items": compacted,
        "expiresAt": _time.time() + _AGENT_IMPORT_PROPOSAL_TTL_SECONDS,
    }
    with _AGENT_CANDIDATE_ANALYSIS_PROPOSALS_LOCK:
        _AGENT_CANDIDATE_ANALYSIS_PROPOSALS[proposal["proposalId"]] = proposal
    return {key: value for key, value in proposal.items() if key != "sessionId"}


def confirm_candidate_analysis_proposal(proposal_id, session_id, selected_ids=None):
    proposal_id = str(proposal_id or "").strip()
    session_id = str(session_id or "").strip()
    with _AGENT_CANDIDATE_ANALYSIS_PROPOSALS_LOCK:
        proposal = _AGENT_CANDIDATE_ANALYSIS_PROPOSALS.get(proposal_id)
        if not proposal:
            loader = globals().get("get_agent_proposal_state")
            proposal = loader(session_id, "candidateAnalysisProposal", proposal_id) if callable(loader) else None
            if proposal:
                proposal = {
                    **proposal,
                    "proposalId": proposal_id,
                    "sessionId": session_id,
                    "_persisted": True,
                }
                _AGENT_CANDIDATE_ANALYSIS_PROPOSALS[proposal_id] = proposal
        if not proposal or proposal.get("sessionId") != session_id or proposal.get("status") not in {None, "pending"}:
            raise ValueError("候选分析提案不存在或已处理")
        if float(proposal.get("expiresAt") or 0) <= _time.time():
            raise ValueError("候选分析提案已失效，请重新检索")
        selected_set = {str(item).strip() for item in (selected_ids or []) if str(item).strip()}
        selected = [item for item in proposal.get("items") or [] if str(item.get("id") or "") in selected_set]
        if not selected:
            raise ValueError("请至少选择一个候选视频")
    claimed = _agent_claim_proposal(
        _AGENT_CANDIDATE_ANALYSIS_PROPOSALS, _AGENT_CANDIDATE_ANALYSIS_PROPOSALS_LOCK,
        proposal_id, session_id, "candidateAnalysisProposal",
    )
    if not claimed:
        raise ValueError("该候选分析提案已处理，请勿重复提交")
    try:
        jobs = create_candidate_analysis_jobs(session_id, selected)
        run = create_agent_workflow_run(session_id, proposal_id, "candidateAnalysisProposal", "candidate_analysis", analysis_jobs=jobs)
        update_agent_proposal_state(session_id, proposal_id, "candidateAnalysisProposal", "confirmed", selected_ids=[item.get("id") for item in selected], analysis_jobs=jobs, result_message=f"已创建 {len(jobs)} 个候选音频分析任务", proposal_updates={"workflowRunId": run.get("id") if run else ""})
    except Exception:
        _agent_release_proposal(
            _AGENT_CANDIDATE_ANALYSIS_PROPOSALS, _AGENT_CANDIDATE_ANALYSIS_PROPOSALS_LOCK,
            proposal_id, session_id, "candidateAnalysisProposal",
        )
        raise
    with _AGENT_CANDIDATE_ANALYSIS_PROPOSALS_LOCK:
        _AGENT_CANDIDATE_ANALYSIS_PROPOSALS.pop(proposal_id, None)
    return {"proposalId": proposal_id, "analysisJobs": jobs, "workflowRun": run, "message": f"已创建 {len(jobs)} 个候选音频分析任务。"}


def confirm_agent_import_proposal(proposal_id, session_id, selected_ids=None, targets=None, scheduled_at="", group_assignments=None):
    proposal_id = str(proposal_id or "").strip()
    session_id = str(session_id or "").strip()
    with _AGENT_IMPORT_PROPOSALS_LOCK:
        _cleanup_agent_import_proposals()
        proposal = _AGENT_IMPORT_PROPOSALS.get(proposal_id)
        if not proposal:
            proposal = _restore_agent_import_proposal(proposal_id, session_id)
            if proposal:
                _AGENT_IMPORT_PROPOSALS[proposal_id] = proposal
        if not proposal or proposal.get("sessionId") != session_id:
            raise ValueError("导入确认已超过 30 分钟有效期，候选视频尚未导入。请重新发送原链接或重新检索，以生成新的确认卡片。")
    if selected_ids is None:
        raise ValueError("请重新选择要导入的候选视频")
    requested = {str(item).strip() for item in selected_ids if str(item).strip()}
    candidates = proposal.get("items") or []
    selected = [item for item in candidates if item.get("id") in requested]
    if not selected:
        raise ValueError("请至少选择一个候选视频")
    requested_action = proposal.get("requestedAction") or ""
    is_publish_workflow = requested_action in {"workflow_publish", "workflow_publish_scheduled"}
    resolved_targets = _agent_execution_targets(targets) if is_publish_workflow else []
    schedule = _agent_valid_scheduled_at(scheduled_at, required=requested_action == "workflow_publish_scheduled")
    groups = (
        {int(item.get("id") or 0): item for item in _agent_youtube_groups() if item.get("id")}
        if group_assignments is not None else {}
    )
    assignment_map = {}
    for assignment in group_assignments or []:
        if not isinstance(assignment, dict):
            raise ValueError("分组映射格式不正确")
        candidate_id = str(assignment.get("candidateId") or "").strip()
        if candidate_id not in requested:
            raise ValueError("分组映射包含未选择的候选视频")
        if candidate_id in assignment_map:
            raise ValueError("分组映射包含重复候选视频")
        try:
            group_id = int(assignment.get("groupId")) if assignment.get("groupId") not in (None, "") else None
        except (TypeError, ValueError) as exc:
            raise ValueError("目标分组无效") from exc
        if group_id is not None and group_id not in groups:
            raise ValueError("目标分组不存在或无权访问")
        assignment_map[candidate_id] = group_id
    proposal = _agent_claim_proposal(
        _AGENT_IMPORT_PROPOSALS, _AGENT_IMPORT_PROPOSALS_LOCK,
        proposal_id, session_id, "importProposal",
    )
    if not proposal:
        raise ValueError("该导入确认已处理或不属于当前用户，请重新生成确认卡片。")
    created = []
    duplicate = []
    failed = []
    download_jobs = []
    workflow_jobs = []
    for item in selected:
        try:
            saved = save_one_youtube_video(
                item,
                proposal.get("query") or "Agent 检索",
                _agent_current_user_id(),
                group_id=assignment_map.get(item.get("id"), proposal.get("groupId")),
            )
            if saved.get("decision") == "blacklisted":
                failed.append({
                    "id": item.get("id") or "", "title": item.get("title") or "",
                    "message": f"原作者 {item.get('channel') or '未知作者'} 在你的黑名单中，视频未导入。",
                })
                continue
            target = created if saved.get("decision") == "created" else duplicate
            saved_item = saved.get("item") or item
            target.append(saved_item)
            if is_publish_workflow:
                _agent_assert_not_published_platform([saved_item], resolved_targets)
            if requested_action == "download" and int(saved_item.get("downloadStatus") or 0) != 1:
                job = create_youtube_workflow_job({
                    "ownerUserId": _agent_current_user_id(),
                    "videoId": saved_item.get("id") or item.get("id"),
                    "url": saved_item.get("url") or item.get("url"),
                    "channel": saved_item.get("channel") or item.get("channel") or "",
                    "subscribers": saved_item.get("subscribers") or item.get("subscribers") or "",
                    "publishedAt": saved_item.get("publishedAt") or item.get("publishedAt") or "",
                    "title": saved_item.get("title") or item.get("title") or "YouTube 视频",
                    "account": "",
                    "publishToDouyin": False,
                    "publishToBilibili": False,
                    "publishToXiaohongshu": False,
                    "publishToKuaishou": False,
                    "publishToTencent": False,
                    "description": "",
                    "tags": [],
                    "schedule": "",
                    "processVersion": PROCESS_VERSION_TRANSLATION,
                    "translationEnabled": False,
                    "highlightIntroEnabled": False,
                    "coverIntroEnabled": False,
                    "commentBurnEnabled": False,
                    "watermarkEnabled": False,
                    "watermarkText": "",
                    "contentSafetyReviewEnabled": False,
                })
                _submit_background_task("download", run_youtube_download_job, job["id"], owner_user_id=job.get("ownerUserId"))
                download_jobs.append(job)
            elif requested_action in {"workflow_process", "workflow_publish", "workflow_publish_scheduled"}:
                job = create_youtube_workflow_job(_agent_execution_workflow_payload(
                    saved_item,
                    resolved_targets if is_publish_workflow else [],
                    schedule=schedule,
                ))
                _submit_background_task(workflow_job_resource(job), run_youtube_workflow, job["id"], owner_user_id=job.get("ownerUserId"))
                workflow_jobs.append(job)
        except Exception as exc:
            _logging.exception("Agent 线索导入失败 : proposal_id = %s | video_id = %s | error_type = unexpected", proposal_id, item.get("id") or "-")
            failed.append({"id": item.get("id") or "", "title": item.get("title") or "", "message": sanitize_agent_output(str(exc))[:200]})
    result = {
        "proposalId": proposal_id,
        "created": created,
        "duplicate": duplicate,
        "failed": failed,
        "createdCount": len(created),
        "duplicateCount": len(duplicate),
        "failedCount": len(failed),
        "downloadJobs": download_jobs,
        "downloadJobCount": len(download_jobs),
        "workflowJobs": workflow_jobs,
        "workflowJobCount": len(workflow_jobs),
    }
    workflow_run = create_agent_workflow_run(
        session_id,
        proposal_id,
        "importProposal",
        requested_action or "download",
        workflow_jobs=[*download_jobs, *workflow_jobs],
    ) if (download_jobs or workflow_jobs) else None
    if workflow_run:
        result["workflowRun"] = workflow_run
    proposal_status = "partial" if failed else "confirmed"
    update_agent_proposal_state(
        session_id,
        proposal_id,
        "importProposal",
        proposal_status,
        selected_ids=[item.get("id") for item in selected],
        selected_account_ids=[target.get("accountId") for target in resolved_targets],
        scheduled_at=schedule,
        result_message=f"已导入 {len(created)} 个线索，重复 {len(duplicate)} 个。",
        workflow_jobs=[*download_jobs, *workflow_jobs],
        proposal_updates={
            "groupAssignments": [
                {"candidateId": item.get("id"), "groupId": assignment_map.get(item.get("id"), proposal.get("groupId"))}
                for item in selected
            ],
            "workflowRunId": workflow_run.get("id") if workflow_run else "",
        },
    )
    with _AGENT_IMPORT_PROPOSALS_LOCK:
        _AGENT_IMPORT_PROPOSALS.pop(proposal_id, None)
    return result


_AGENT_EXECUTION_ACTIONS = {
    "download": "下载视频",
    "process": "处理视频",
    "workflow_publish": "处理并立即发布",
    "publish_now": "立即发布",
    "publish_scheduled": "创建定时发布",
    "refresh_intro": "更新片头高光",
    "cover_reburn": "重新烧制封面",
}


def _agent_execution_intent(message, page_context, session_id=""):
    """识别当前页面视频或当前用户已选视频的受控执行意图。"""
    context = page_context if isinstance(page_context, dict) else {}
    video_context = context.get("videoContext") if isinstance(context.get("videoContext"), dict) else {}
    selection = get_agent_video_selection(session_id)
    explicit_video_id = _agent_message_video_id(message)
    if not str(video_context.get("videoId") or video_context.get("url") or "").strip() and not selection and not explicit_video_id:
        return ""
    text = str(message or "").lower()
    has_publish = any(word in text for word in ("发布", "分发", "publish"))
    has_process = any(word in text for word in ("处理", "转写", "字幕", "剪辑", "process"))
    if any(word in text for word in ("封面重烧", "重新烧制封面", "重烧封面", "cover_reburn")):
        return "cover_reburn"
    if any(word in text for word in ("更新片头", "更新高光", "重新生成高光", "片头高光", "refresh_intro")):
        return "refresh_intro"
    if has_publish and any(word in text for word in ("定时", "预约", "scheduled", "schedule")):
        return "publish_scheduled"
    if has_publish and has_process:
        return "workflow_publish"
    if has_publish:
        return "publish_now"
    if any(word in text for word in ("下载", "download")):
        return "download"
    if has_process:
        return "process"
    return ""


def _agent_message_video_id(message):
    match = _re.search(r"(?:#|\b)([A-Za-z0-9_-]{8,})(?:\b|$)", str(message or ""))
    return match.group(1) if match else ""


def prepare_video_action(action, session_id=""):
    action = str(action or "").strip()
    if action not in _AGENT_EXECUTION_ACTIONS:
        raise ValueError("不支持的 Agent 视频操作。")
    selected_ids = get_agent_video_selection(session_id)
    if not selected_ids:
        raise ValueError("请先在视频卡片中选择要执行操作的视频。")
    return {
        "action": action,
        "actionLabel": _AGENT_EXECUTION_ACTIONS[action],
        "videoIds": selected_ids,
        "requiresConfirmation": True,
    }


def _agent_context_video_detail_query(message, page_context):
    context = page_context if isinstance(page_context, dict) else {}
    video = context.get("videoContext") if isinstance(context.get("videoContext"), dict) else {}
    video_id = str(video.get("videoId") or video.get("url") or "").strip()
    if not video_id:
        return ""
    text = str(message or "").lower()
    if any(word in text for word in ("视频", "信息", "详情", "文案", "标题", "话题", "状态", "待发布稿")):
        return video_id
    return ""


def _agent_execution_platform_hints(message):
    text = str(message or "").lower()
    aliases = {
        1: ("小红书", "xiaohongshu"),
        2: ("视频号", "微信视频号", "tencent"),
        3: ("抖音", "douyin", "tiktok"),
        4: ("快手", "kuaishou"),
        5: ("b站", "哔哩哔哩", "bilibili"),
    }
    return [platform_type for platform_type, words in aliases.items() if any(word in text for word in words)]


def _agent_available_publish_accounts():
    owner_user_id = _agent_current_user_id()
    if owner_user_id is None:
        raise PermissionError("Agent 账号查询缺少当前用户身份")
    with _db_connect() as conn:
        conn.row_factory = True
        cursor = conn.cursor()
        cursor.execute(
            "SELECT id, type, userName FROM user_info WHERE owner_user_id = %s AND COALESCE(status, 0) = 1 ORDER BY type, id",
            (owner_user_id,),
        )
        rows = cursor.fetchall()
    return [
        {
            "id": int(row["id"]),
            "platformType": int(row["type"] or 0),
            "platformName": platform_name(row["type"]),
            "name": row["userName"] or "",
        }
        for row in rows
    ]


def _agent_assert_not_published_platform(videos, targets):
    if not targets:
        return
    requested_types = {int(target.get("platformType") or 0) for target in targets}
    for video in videos or []:
        published = get_publish_platforms(video.get("id") or "").get("items") or []
        published_types = {int(item.get("platformType") or 0) for item in published}
        conflict = requested_types & published_types
        if conflict:
            platform_type = sorted(conflict)[0]
            raise WorkflowConflictError(
                f"视频“{video.get('title') or video.get('id')}”已发布到{platform_name(platform_type)}，不能重复发布到同一平台。",
                "VF-PUBLISH-DUPLICATE-PLATFORM",
                "PUBLISH_DUPLICATE_PLATFORM",
                {"videoId": video.get("id") or "", "platformType": platform_type},
            )


def _agent_execution_publish_accounts(videos):
    published_types = set()
    for video in videos or []:
        published_types.update(
            int(item.get("platformType") or 0)
            for item in (get_publish_platforms(video.get("id") or "").get("items") or [])
        )
    return _agent_available_publish_accounts(), sorted(platform_type for platform_type in published_types if platform_type)


def _agent_execution_video(video_context):
    video_context = video_context if isinstance(video_context, dict) else {}
    video_id = str(video_context.get("videoId") or "").strip()
    url = str(video_context.get("url") or "").strip()
    if not video_id and not url:
        raise ValueError("请先在视频详情中选择要执行操作的视频")
    init_youtube_video_table()
    owner_user_id = _agent_current_user_id()
    if owner_user_id is None:
        raise PermissionError("Agent 视频查询缺少当前用户身份")
    with _db_connect() as conn:
        conn.row_factory = True
        cursor = conn.cursor()
        if video_id:
            cursor.execute(
                """
                SELECT videos.*, groups.name AS group_name, groups.is_default AS group_is_default
                FROM youtube_videos videos
                LEFT JOIN youtube_video_groups groups
                  ON groups.id = videos.group_id
                 AND groups.owner_user_id = videos.owner_user_id
                WHERE videos.video_id = %s AND videos.owner_user_id = %s
                """,
                (video_id, owner_user_id),
            )
        else:
            cursor.execute(
                """
                SELECT videos.*, groups.name AS group_name, groups.is_default AS group_is_default
                FROM youtube_videos videos
                LEFT JOIN youtube_video_groups groups
                  ON groups.id = videos.group_id
                 AND groups.owner_user_id = videos.owner_user_id
                WHERE videos.url = %s AND videos.owner_user_id = %s
                """,
                (url, owner_user_id),
            )
        row = cursor.fetchone()
        if not row:
            raise ValueError("当前视频不在本地线索列表中，请先导入后再执行")
        video = _row_to_youtube_video(row)
        _attach_source_title_translations(cursor, [video], owner_user_id)
        return video


def _agent_execution_video_summary(video):
    return {
        "id": video.get("id") or "",
        "shortCode": f"#{video.get('id') or ''}",
        "title": video.get("chineseTitle") or video.get("title") or "未命名视频",
        "originalTitle": video.get("title") or "",
        "chineseTitle": video.get("chineseTitle") or "",
        "channel": video.get("channel") or "",
        "duration": video.get("duration") or "",
        "publishedAt": video.get("publishedAt") or "",
        "groupName": video.get("groupName") or "",
        "downloadStatus": int(video.get("downloadStatus") or 0),
        "translateStatus": int(video.get("translateStatus") or 0),
        "publishStatus": int(video.get("publishStatus") or 0),
    }


def _cleanup_agent_execution_proposals(now=None):
    now = float(now or _time.time())
    expired = [key for key, proposal in _AGENT_EXECUTION_PROPOSALS.items() if float(proposal.get("expiresAt") or 0) <= now]
    for key in expired:
        _AGENT_EXECUTION_PROPOSALS.pop(key, None)


def _agent_execution_proposal_from_state(session_id, message, page_context, state):
    if not (state.get("safety_decision") or {}).get("allowed", True) or state.get("refused"):
        return None
    prepared = next((item.get("result") for item in state.get("tool_results") or [] if (
        item.get("tool") == "prepare_video_action" and not item.get("error") and isinstance(item.get("result"), dict)
    )), None)
    if prepared is None and AGENT_SKILL_ROUTING_MODE == "primary":
        return None
    try:
        return _create_agent_execution_proposal(session_id, message, page_context, prepared=prepared)
    except (ValueError, PermissionError) as exc:
        backend_logger.warning(
            "agent execution proposal rejected : session_id = %s | error_type = %s | reason = %s",
            session_id or "-", type(exc).__name__, sanitize_agent_output(exc),
        )
        return None


def _create_agent_execution_proposal(session_id, message, page_context, *, prepared=None):
    action = prepared.get("action") if prepared is not None else (
        _agent_execution_intent(message, page_context, session_id) if AGENT_SKILL_ROUTING_MODE == "shadow" else ""
    )
    if not action:
        return None
    if action not in _AGENT_EXECUTION_ACTIONS or (prepared is not None and prepared.get("requiresConfirmation") is not True):
        raise ValueError("执行提案准备结果无效。")
    selected_ids = get_agent_video_selection(session_id)
    if prepared is not None and set(selected_ids) != set(prepared.get("videoIds") or []):
        raise ValueError("视频选择已变更，请重新让 Agent 准备执行提案。")
    if not selected_ids:
        return None
    videos = [_agent_execution_video({"videoId": video_id}) for video_id in selected_ids if video_id]
    if not videos:
        raise ValueError("请先在视频卡片中选择要执行操作的视频")
    video = videos[0]
    action_label = _AGENT_EXECUTION_ACTIONS[action]
    if action == "process" and any(int(item.get("downloadStatus") or 0) != 1 for item in videos):
        action_label = "下载并处理视频"
    now = _time.time()
    proposal_id = _secrets.token_urlsafe(24)
    available_accounts, published_platform_types = (
        _agent_execution_publish_accounts(videos)
        if action in {"workflow_publish", "publish_now", "publish_scheduled"}
        else ([], [])
    )
    requires_processing_options = action in {"process", "workflow_publish"}
    processing_options, processing_capabilities = (
        _agent_execution_processing_options(_agent_current_user_id())
        if requires_processing_options else ({}, {})
    )
    proposal = {
        "proposalId": proposal_id,
        "sessionId": session_id,
        "ownerUserId": _agent_current_user_id(),
        "action": action,
        "actionLabel": action_label,
        "videoId": video.get("id") or "",
        "video": _agent_execution_video_summary(video),
        "videoIds": [video.get("id") or "" for video in videos],
        "selectionScoped": True,
        "videos": [_agent_execution_video_summary(item) for item in videos],
        "platformHints": _agent_execution_platform_hints(message),
        "availableAccounts": available_accounts,
        "publishedPlatformTypes": published_platform_types,
        "requiresTargets": action in {"workflow_publish", "publish_now", "publish_scheduled"},
        "requiresSchedule": action == "publish_scheduled",
        "requiresProcessingOptions": requires_processing_options,
        "processingOptions": processing_options if requires_processing_options else {},
        "processingOptionCapabilities": processing_capabilities if requires_processing_options else {},
        "status": "pending",
        "expiresAt": now + _AGENT_IMPORT_PROPOSAL_TTL_SECONDS,
    }
    with _AGENT_EXECUTION_PROPOSALS_LOCK:
        _cleanup_agent_execution_proposals(now)
        _AGENT_EXECUTION_PROPOSALS[proposal_id] = proposal
    response = {key: value for key, value in proposal.items() if key != "sessionId"}
    agent_telemetry_event(
        "proposal_create",
        output_data={"proposal_id": proposal_id, "action": action, "video_count": len(videos), "requires_targets": proposal["requiresTargets"]},
    )
    agent_telemetry_link_current(session_id=session_id, proposal_id=proposal_id)
    return response


def _agent_execution_targets(targets):
    if not isinstance(targets, list) or not targets:
        raise ValueError("请至少选择一个发布平台和账号")
    requested = []
    seen_platforms = set()
    for target in targets:
        if not isinstance(target, dict):
            raise ValueError("发布目标格式不正确")
        try:
            account_id = int(target.get("accountId"))
            platform_type = int(target.get("platformType"))
        except (TypeError, ValueError):
            raise ValueError("发布目标缺少平台或账号")
        if platform_type in seen_platforms:
            raise ValueError("每个平台只能选择一个账号")
        seen_platforms.add(platform_type)
        requested.append((platform_type, account_id))
    with _db_connect() as conn:
        conn.row_factory = True
        cursor = conn.cursor()
        resolved = []
        for platform_type, account_id in requested:
            cursor.execute(
                "SELECT id, type, filePath, userName, status FROM user_info WHERE id = %s AND owner_user_id = %s",
                (account_id, _agent_current_user_id()),
            )
            row = cursor.fetchone()
            if not row or int(row["type"] or 0) != platform_type:
                raise ValueError(f"{platform_name(platform_type)}账号不存在，请重新选择")
            if int(row["status"] or 0) != 1:
                raise ValueError(f"{platform_name(platform_type)}账号“{row['userName']}”当前状态异常，请重新连接")
            resolved.append({
                "platformType": platform_type,
                "platformName": platform_name(platform_type),
                "accountId": int(row["id"]),
                "accountFile": row["filePath"] or "",
                "accountName": row["userName"] or "",
            })
    return resolved


def _agent_execution_processing_options(owner_user_id, override=None):
    if owner_user_id is None:
        raise PermissionError("Agent 执行缺少当前登录用户身份")
    settings = get_workflow_settings(owner_user_id)
    if not isinstance(settings, dict):
        settings = {}
    capabilities = {
        "commentBurnAvailable": bool(settings.get("commentBurnAvailable")),
        "subtitleMaskAvailable": bool(settings.get("subtitleMaskAvailable")),
    }
    initial = {key: settings.get(key) for key in _AGENT_EXECUTION_PROCESSING_OPTION_KEYS if key in settings}
    initial["commentTranslationMode"] = initial.get("commentTranslationMode") or "google_llm"
    if override is None:
        normalized = _normalize_workflow_settings(initial)
        normalized["commentTranslationMode"] = initial["commentTranslationMode"]
        if normalized["subtitleMode"] != "force_burn":
            normalized["subtitleMaskEnabled"] = False
        return (
            {key: normalized.get(key) for key in _AGENT_EXECUTION_PROCESSING_OPTION_KEYS},
            capabilities,
        )
    if not isinstance(override, dict):
        raise ValueError("处理参数格式不正确")
    unknown_keys = set(override) - set(_AGENT_EXECUTION_PROCESSING_OPTION_KEYS)
    if unknown_keys:
        raise ValueError(f"处理参数包含不支持的字段：{', '.join(sorted(unknown_keys))}")
    for key, value in override.items():
        if key in _AGENT_EXECUTION_BOOLEAN_OPTIONS and not isinstance(value, bool):
            raise ValueError(f"处理参数 {key} 格式不正确")
        if key in _AGENT_EXECUTION_COUNT_OPTIONS and (not isinstance(value, int) or isinstance(value, bool)):
            raise ValueError(f"处理参数 {key} 格式不正确")
        if key not in (_AGENT_EXECUTION_BOOLEAN_OPTIONS | _AGENT_EXECUTION_COUNT_OPTIONS) and not isinstance(value, str):
            raise ValueError(f"处理参数 {key} 格式不正确")
    if "processVersion" in override and override["processVersion"] not in PROCESS_VERSIONS:
        raise ValueError("处理版本不正确")
    if "subtitleLanguage" in override and override["subtitleLanguage"] not in SUBTITLE_LANGUAGES:
        raise ValueError("字幕语言不正确")
    if "subtitleMode" in override and override["subtitleMode"] not in SUBTITLE_MODES:
        raise ValueError("字幕模式不正确")
    if "burnProfile" in override and override["burnProfile"] not in BURN_PROFILES:
        raise ValueError("烧录预设不正确")
    if "subtitleSize" in override and override["subtitleSize"] not in SUBTITLE_SIZE_PRESETS:
        raise ValueError("字幕字号不正确")
    if "highlightCount" in override and override["highlightCount"] not in {1, 2, 3}:
        raise ValueError("高光片段条数不正确")
    if "commentBurnCount" in override and override["commentBurnCount"] not in COMMENT_BURN_COUNT_OPTIONS:
        raise ValueError("评论数量不正确")
    if "commentTranslationMode" in override and override["commentTranslationMode"] not in _AGENT_EXECUTION_COMMENT_TRANSLATION_MODES:
        raise ValueError("评论翻译方式不正确")
    merged = {**initial, **override}
    normalized = _normalize_workflow_settings(merged)
    normalized["commentTranslationMode"] = merged["commentTranslationMode"]
    if normalized["subtitleMode"] != "force_burn":
        normalized["subtitleMaskEnabled"] = False
    return {key: normalized.get(key) for key in _AGENT_EXECUTION_PROCESSING_OPTION_KEYS}, capabilities


def _agent_execution_workflow_payload(video, targets=None, schedule="", processing_options=None):
    targets = targets or []
    draft = video.get("publishDraft") if isinstance(video.get("publishDraft"), dict) else {}
    owner_user_id = _agent_current_user_id()
    if owner_user_id is None:
        raise PermissionError("Agent 执行缺少当前登录用户身份")
    settings, _capabilities = _agent_execution_processing_options(owner_user_id, processing_options)
    payload = {
        "ownerUserId": int(owner_user_id),
        "videoId": video.get("id") or "",
        "url": video.get("url") or "",
        "channel": video.get("channel") or "",
        "subscribers": video.get("subscribers") or "",
        "publishedAt": video.get("publishedAt") or "",
        "title": draft.get("title") or video.get("title") or "YouTube 视频",
        "description": draft.get("description") or "",
        "tags": draft.get("tags") or [],
        "customTags": draft.get("customTags") or [],
        "schedule": str(schedule or "").strip(),
        "publishToDouyin": False,
        "publishToBilibili": False,
        "publishToXiaohongshu": False,
        "publishToKuaishou": False,
        "publishToTencent": False,
    }
    for key in (
        *_AGENT_EXECUTION_PROCESSING_OPTION_KEYS, "translationEnabled",
    ):
        if key in settings:
            payload[key] = settings[key]
    payload["translationEnabled"] = settings.get("subtitleMode") != "original"
    account_fields = {
        1: ("publishToXiaohongshu", "xiaohongshuAccount"),
        2: ("publishToTencent", "tencentAccount"),
        3: ("publishToDouyin", "account"),
        4: ("publishToKuaishou", "kuaishouAccount"),
        5: ("publishToBilibili", "bilibiliAccount"),
    }
    for target in targets:
        enabled_key, account_key = account_fields[target["platformType"]]
        payload[enabled_key] = True
        payload[account_key] = target["accountName"]
    return payload


def _agent_latest_processed_material(video_id):
    with _db_connect() as conn:
        conn.row_factory = True
        cursor = conn.cursor()
        material = _find_latest_youtube_material(
            cursor, video_id, "youtube_processed", _agent_current_user_id()
        )
    material = dict(material) if material else {}
    if not material or not str(material.get("file_path") or "").strip():
        raise ValueError("该视频尚未有可发布的处理后成片，请先完成处理")
    return material


def _complete_agent_execution_proposal(
    proposal_id,
    session_id,
    result,
    selected_account_ids=None,
    scheduled_at="",
    selected_video_ids=None,
    processing_options=None,
):
    workflow_jobs = (
        result.get("jobs")
        if isinstance(result.get("jobs"), list)
        else [result["job"]] if isinstance(result.get("job"), dict) else []
    )
    workflow_run = create_agent_workflow_run(
        session_id,
        proposal_id,
        "executionProposal",
        result.get("action") or "workflow",
        workflow_jobs=workflow_jobs,
    ) if workflow_jobs else None
    if workflow_run:
        result["workflowRun"] = workflow_run
    proposal_updates = {"processingOptions": dict(processing_options or {})}
    if workflow_run:
        proposal_updates["workflowRunId"] = workflow_run["id"]
    update_agent_proposal_state(
        session_id,
        proposal_id,
        "executionProposal",
        "confirmed",
        selected_ids=selected_video_ids,
        selected_account_ids=selected_account_ids,
        scheduled_at=scheduled_at,
        result_message=result.get("message") or "该确认已完成。",
        workflow_jobs=workflow_jobs,
        proposal_updates=proposal_updates,
    )
    with _AGENT_EXECUTION_PROPOSALS_LOCK:
        proposal = _AGENT_EXECUTION_PROPOSALS.get(proposal_id)
        if proposal and proposal.get("sessionId") == session_id:
            _AGENT_EXECUTION_PROPOSALS.pop(proposal_id, None)
    return result


def _agent_execution_direct_publish_payload(video, targets, scheduled_at=""):
    material = _agent_latest_processed_material(video.get("id") or "")
    draft = video.get("publishDraft") if isinstance(video.get("publishDraft"), dict) else {}
    payload = {
        "title": draft.get("title") or video.get("title") or "YouTube 视频",
        "description": draft.get("description") or "",
        "tags": draft.get("tags") or [],
        "customTags": draft.get("customTags") or [],
        "fileList": [material.get("file_path")],
        "targets": targets,
    }
    if scheduled_at:
        payload["scheduledAt"] = scheduled_at
    _assert_publish_targets_available(material, targets)
    validate_prepublish_guard_or_raise(payload, payload["fileList"], targets, [material], check_agent=False)
    return payload


def _agent_execution_prepare_videos(action, videos, targets, scheduled_at=""):
    prepared = []
    for video in videos:
        if action == "download" and _agent_execution_has_downloaded_source(video):
            raise ValueError(f"视频“{video.get('title') or video.get('id')}”已下载，无需重复创建下载任务")
        if action in {"refresh_intro", "cover_reburn"}:
            if int(video.get("translateStatus") or 0) != 1:
                raise ValueError(f"视频“{video.get('title') or video.get('id')}”尚未有处理后成片，无法更新片头")
        if action in {"publish_now", "publish_scheduled"}:
            prepared.append(_agent_execution_direct_publish_payload(video, targets, scheduled_at))
        else:
            prepared.append(None)
    return prepared


def _agent_execution_has_downloaded_source(video):
    try:
        _resolve_downloaded_source_file({
            "videoId": video.get("id") or "",
            "ownerUserId": _agent_current_user_id(),
        })
    except RuntimeError:
        return False
    return True


def _agent_execution_queue_requirements(action, videos):
    requirements = {}
    if action == "download":
        requirements["download"] = len(videos)
    elif action in {"process", "refresh_intro", "cover_reburn"}:
        requirements["processing"] = len(videos)
    elif action == "workflow_publish":
        owner_user_id = _agent_current_user_id()
        for video in videos:
            resource = workflow_job_resource({
                "videoId": video.get("id") or "",
                "ownerUserId": owner_user_id,
            })
            requirements[resource] = requirements.get(resource, 0) + 1
    elif action == "publish_now":
        requirements["publish_dispatch"] = len(videos)
    return requirements


def _agent_assert_execution_queue_capacity(action, videos):
    owner_user_id = _agent_current_user_id()
    labels = {
        "download": "下载",
        "processing": "处理",
        "publish": "发布",
        "publish_dispatch": "发布",
    }
    for resource, required in _agent_execution_queue_requirements(action, videos).items():
        if resource == "publish_dispatch":
            capacity = _publish_queue_capacity(owner_user_id)
        else:
            capacity = _background_queue_capacity(resource, owner_user_id)
        available = int(capacity.get("available") or 0)
        if required <= available:
            continue
        label = labels.get(resource, resource)
        owner_limit = int(capacity.get("ownerLimit") or 0)
        pending = int(capacity.get("ownerPending") or 0)
        backend_logger.warning(
            "Agent 执行队列容量不足 : action = %s | resource = %s | required = %s | available = %s | owner_limit = %s | owner_pending = %s",
            action, resource, required, available, owner_limit, pending,
        )
        raise ValueError(
            f"当前选择 {required} 个视频，但{label}队列当前仅可接收 {available} 个任务 "
            f"（队列上限 {owner_limit}，已有 {pending} 个任务），请减少选择数量后重试"
        )


def _agent_execution_submit_one(action, video, targets, scheduled_at="", publish_payload=None, processing_options=None):
    if action == "download":
        job = create_youtube_workflow_job({
            **_agent_execution_workflow_payload(video),
            "operation": _AGENT_DOWNLOAD_ONLY_OPERATION,
            "processVersion": PROCESS_VERSION_TRANSLATION,
            "translationEnabled": False,
            "highlightIntroEnabled": False,
            "coverIntroEnabled": False,
            "commentBurnEnabled": False,
            "watermarkEnabled": False,
            "watermarkText": "",
            "contentSafetyReviewEnabled": False,
        })
        _submit_background_task("download", run_youtube_download_job, job["id"], owner_user_id=job.get("ownerUserId"))
        return {"videoId": video.get("id") or "", "job": job}
    if action == "process":
        needs_download = not _agent_execution_has_downloaded_source(video)
        workflow_payload = (
            _agent_execution_workflow_payload(video, processing_options=processing_options)
            if processing_options is not None else _agent_execution_workflow_payload(video)
        )
        if needs_download:
            workflow_payload["operation"] = _AGENT_DOWNLOAD_THEN_PROCESS_OPERATION
        job = create_youtube_workflow_job(workflow_payload)
        runner = run_youtube_workflow if needs_download else run_youtube_translate_job
        _submit_background_task("processing", runner, job["id"], owner_user_id=job.get("ownerUserId"))
        return {"videoId": video.get("id") or "", "job": job}
    if action in {"refresh_intro", "cover_reburn"}:
        job_payload = {
            **_agent_execution_workflow_payload(video),
            "processVersion": PROCESS_VERSION_EDITING,
            "operation": "cover_reburn" if action == "cover_reburn" else "intro_refresh",
            "account": "",
            "publishToDouyin": False,
            "publishToBilibili": False,
            "publishToXiaohongshu": False,
            "publishToKuaishou": False,
            "publishToTencent": False,
            "schedule": "",
        }
        job = create_youtube_workflow_job(job_payload)
        _submit_background_task("processing", run_youtube_update_editing_intro_job, job["id"], owner_user_id=job.get("ownerUserId"))
        return {"videoId": video.get("id") or "", "job": job}
    if action == "workflow_publish":
        needs_download = not _agent_execution_has_downloaded_source(video)
        workflow_payload = (
            _agent_execution_workflow_payload(video, targets, processing_options=processing_options)
            if processing_options is not None else _agent_execution_workflow_payload(video, targets)
        )
        if needs_download:
            workflow_payload["operation"] = _AGENT_DOWNLOAD_THEN_PROCESS_OPERATION
        job = create_youtube_workflow_job(workflow_payload)
        _submit_background_task(workflow_job_resource(job), run_youtube_workflow, job["id"], owner_user_id=job.get("ownerUserId"))
        return {"videoId": video.get("id") or "", "job": job}
    if action == "publish_scheduled":
        return {"videoId": video.get("id") or "", "scheduledTask": create_scheduled_publish_task(publish_payload)}
    return {"videoId": video.get("id") or "", "publish": _publish_payload(publish_payload)}


def confirm_agent_execution_proposal(proposal_id, session_id, targets=None, scheduled_at="", video_ids=None, processing_options=None):
    proposal_id = str(proposal_id or "").strip()
    session_id = str(session_id or "").strip()
    with _AGENT_EXECUTION_PROPOSALS_LOCK:
        _cleanup_agent_execution_proposals()
        proposal = _AGENT_EXECUTION_PROPOSALS.get(proposal_id)
        if not proposal:
            restored = get_agent_proposal_state(session_id, 'executionProposal', proposal_id)
            if isinstance(restored, dict) and restored.get('status') == 'pending' and float(restored.get('expiresAt') or 0) > _time.time():
                proposal = {**restored, 'sessionId': session_id, '_persisted': True}
                _AGENT_EXECUTION_PROPOSALS[proposal_id] = proposal
        if not proposal or proposal.get("sessionId") != session_id:
            raise ValueError("该执行确认已失效，请重新让 Agent 生成提案")
        if proposal.get("ownerUserId") not in (None, _agent_current_user_id()):
            raise PermissionError("执行提案不属于当前用户。")

    action = proposal["action"]
    if proposal.get('checkpointScoped'):
        saved = get_agent_proposal_state(session_id, 'executionProposal', proposal_id)
        if not saved or saved.get('status') != 'pending':
            raise ValueError('该确认已处理或执行范围已变更，请重新生成提案。')
    if proposal.get("selectionScoped") and not proposal.get('checkpointScoped'):
        proposed_selection = {str(item) for item in proposal.get("videoIds") or [] if str(item)}
        current_selection = {str(item) for item in get_agent_video_selection() if str(item)}
        if not proposed_selection or proposed_selection != current_selection:
            raise ValueError("视频选择已变更，请重新让 Agent 生成执行提案。")
    requires_processing_options = bool(proposal.get("requiresProcessingOptions"))
    if processing_options is not None and not requires_processing_options:
        raise ValueError("当前操作不支持处理参数")
    normalized_processing_options = None
    if requires_processing_options:
        normalized_processing_options, _capabilities = _agent_execution_processing_options(
            _agent_current_user_id(),
            proposal.get("processingOptions") if processing_options is None else processing_options,
        )
    proposed_video_ids = [str(item) for item in proposal.get("videoIds") or [] if str(item)] or [str(proposal.get("videoId") or "")]
    if video_ids is None:
        video_ids = proposed_video_ids
    elif not isinstance(video_ids, list):
        raise ValueError("视频选择格式不正确。")
    else:
        requested = []
        for item in video_ids:
            video_id = str(item or "").strip()
            if video_id and video_id not in requested:
                requested.append(video_id)
        if not requested or any(video_id not in proposed_video_ids for video_id in requested):
            raise ValueError("所选视频不在当前执行提案中。")
        video_ids = requested
    videos = [_agent_execution_video({"videoId": video_id}) for video_id in video_ids if video_id]
    if not videos:
        raise ValueError("执行提案中没有可用视频，请重新生成。")
    resolved_targets = _agent_execution_targets(targets) if proposal.get("requiresTargets") else []
    _agent_assert_not_published_platform(videos, resolved_targets)
    normalized_schedule = _agent_valid_scheduled_at(scheduled_at, required=True) if action == "publish_scheduled" else ""
    prepared = _agent_execution_prepare_videos(action, videos, resolved_targets, normalized_schedule)
    _agent_assert_execution_queue_capacity(action, videos)
    proposal = _agent_claim_proposal(
        _AGENT_EXECUTION_PROPOSALS, _AGENT_EXECUTION_PROPOSALS_LOCK,
        proposal_id, session_id, "executionProposal",
    )
    if not proposal:
        raise ValueError("该执行确认已处理或不属于当前用户，请重新让 Agent 生成提案")
    submitted = []
    try:
        for index, video in enumerate(videos):
            submitted.append(_agent_execution_submit_one(
                action, video, resolved_targets, normalized_schedule,
                prepared[index], normalized_processing_options,
            ))
    except Exception:
        if submitted:
            update_agent_proposal_state(
                session_id, proposal_id, "executionProposal", "partial",
                selected_ids=[item.get("videoId") for item in submitted if item.get("videoId")],
                selected_account_ids=[target.get("accountId") for target in resolved_targets],
                scheduled_at=normalized_schedule,
                result_message=f"已创建 {len(submitted)} 个任务，后续视频提交失败。",
                workflow_jobs=[item.get("job") for item in submitted if isinstance(item.get("job"), dict)],
            )
            with _AGENT_EXECUTION_PROPOSALS_LOCK:
                _AGENT_EXECUTION_PROPOSALS.pop(proposal_id, None)
        else:
            _agent_release_proposal(
                _AGENT_EXECUTION_PROPOSALS, _AGENT_EXECUTION_PROPOSALS_LOCK,
                proposal_id, session_id, "executionProposal",
            )
        raise
    labels = {
        "download": "下载任务已创建",
        "process": "处理任务已创建",
        "workflow_publish": "处理并发布任务已创建",
        "publish_now": "发布任务已提交",
        "publish_scheduled": "定时发布任务已创建",
    }
    process_needs_download = action == "process" and any(
        not _agent_execution_has_downloaded_source(video) for video in videos
    )
    result = {
        "proposalId": proposal_id,
        "action": action,
        "items": submitted,
        "jobs": [item["job"] for item in submitted if isinstance(item.get("job"), dict)],
        "message": f"{'下载并处理任务已创建' if process_needs_download else labels[action]}：{len(submitted)} 个视频。",
    }
    if normalized_processing_options is not None:
        result["processingOptions"] = normalized_processing_options
    completed = _complete_agent_execution_proposal(
        proposal_id,
        session_id,
        result,
        [target.get("accountId") for target in resolved_targets],
        normalized_schedule,
        video_ids,
        normalized_processing_options,
    )
    agent_telemetry_proposal_confirmed(
        proposal_id,
        [item.get("id") for item in result.get("jobs") or [] if isinstance(item, dict)],
    )
    return completed


def _agent_video_card_item(video, status=""):
    video = video if isinstance(video, dict) else {}
    state = status or (
        "已发布" if int(video.get("publishStatus") or 0) else
        "已处理未发布" if int(video.get("translateStatus") or 0) else
        "已下载未处理" if int(video.get("downloadStatus") or 0) else "待处理"
    )
    return {
        "id": str(video.get("id") or ""),
        "title": video.get("title") or "未命名视频",
        "channel": video.get("channel") or "",
        "duration": video.get("duration") or "",
        "thumbnail": video.get("thumbnail") or "",
        "status": state,
        "detail": " · ".join(value for value in (video.get("channel"), video.get("duration"), state) if value),
        "videoContext": {
            "videoId": str(video.get("id") or ""),
            "title": video.get("title") or "",
            "channel": video.get("channel") or "",
            "duration": video.get("duration") or "",
        },
    }


def _agent_result_cards(tool_results, session_id=""):
    cards = []
    actions = []
    status_route = {
        "initial": "initial",
        "notDownloaded": "initial",
        "downloaded": "downloaded",
        "processed": "processed",
        "published": "published",
        "running": "running",
        "failed": "failed",
        "abnormal": "abnormal",
    }
    for item in tool_results:
        name = item.get("tool")
        result = item.get("result") or {}
        if name in {"list_videos_by_status", "list_pending_download_videos"}:
            status = result.get("status") or ("notDownloaded" if name == "list_pending_download_videos" else "initial")
            label = result.get("label") or "视频"
            cards.append(create_agent_video_status_card(session_id, status, label))
            if status in status_route:
                actions.append({
                    "type": "navigate",
                    "label": f"查看全部{label}视频",
                    "path": "/youtube-research",
                    "query": {"status": status_route[status]},
                })
        elif name == "get_video_detail" and result.get("found"):
            card = create_agent_video_selection_card(session_id, [result], "视频信息")
            card["type"] = "video_detail"
            cards.append(card)
        elif name == "list_failed_jobs":
            jobs = result.get("items") or []
            videos = []
            for job in jobs[:5]:
                detail = get_video_detail(job.get("videoId") or "")
                if detail.get("found"):
                    videos.append(detail)
            if videos:
                cards.append(create_agent_video_selection_card(session_id, videos, "失败或异常视频"))
            cards.append({
                "type": "failures",
                "title": "失败或异常任务",
                "count": len(jobs),
                "items": [
                    {"title": job.get("title") or "未命名视频", "detail": job.get("message") or "未提供失败原因", "status": job.get("status") or ""}
                    for job in jobs[:5]
                ],
            })
            actions.append({"type": "navigate", "label": "查看失败任务", "path": "/youtube-research", "query": {"status": "failed"}})
        elif name == "get_account_status":
            accounts = result.get("items") or []
            cards.append({
                "type": "accounts",
                "title": "账号状态",
                "count": len(accounts),
                "items": [{
                    "title": account.get("name") or account.get("platform") or "未命名账号",
                    "detail": f"{account.get('platform') or ''} · 账号 #{account.get('id') or ''}",
                    "status": account.get("status") or "",
                } for account in accounts[:20]],
            })
            actions.append({"type": "navigate", "label": "查看账号管理", "path": "/account-management", "query": {}})
        elif name in KUAISHOU_ANALYTICS_TOOL_NAMES:
            new_cards, new_actions = kuaishou_agent_result_cards(name, result)
            cards.extend(new_cards)
            actions.extend(new_actions)
        elif name in DOUYIN_ANALYTICS_TOOL_NAMES:
            new_cards, new_actions = douyin_agent_result_cards(name, result)
            cards.extend(new_cards)
            actions.extend(new_actions)
    tool_cards, tool_actions = agent_tool_result_cards(tool_results)
    cards.extend(tool_cards)
    actions.extend(tool_actions)
    unique_actions = []
    seen = set()
    for action in actions:
        key = (
            action.get("type"), action.get("path"), action.get("message"),
            _json.dumps(action.get("query") or {}, sort_keys=True),
        )
        if key not in seen:
            seen.add(key)
            unique_actions.append(action)
    return cards, unique_actions
