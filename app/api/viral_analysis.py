@app.route('/viral-analysis/batches', methods=['GET'])
def viral_analysis_batches_route():
    try:
        return _json_response(data=list_viral_batches(status=request.args.get("status") or ""))
    except Exception:
        backend_logger.exception("viral batches failed : error_type = unexpected")
        return _json_response(500, "获取爆款分析看板失败，请稍后重试", None, 500)


@app.route('/viral-analysis/batches/<batch_id>', methods=['GET'])
def viral_analysis_batch_route(batch_id):
    try:
        return _json_response(data=get_viral_batch(batch_id))
    except LookupError as exc:
        return _json_response(404, str(exc), None, 404)
    except Exception:
        backend_logger.exception("viral batch failed : batch_id = %s | error_type = unexpected", batch_id)
        return _json_response(500, "获取爆款分析批次失败，请稍后重试", None, 500)


def _viral_payload():
    return request.get_json(silent=True) or {}


@app.route('/viral-analysis/search', methods=['POST'])
def viral_analysis_search_route():
    payload = _viral_payload()
    try:
        result = create_viral_agent_search(
            payload.get("keyword"), payload.get("text", ""), payload.get("limit"),
            payload.get("language", ""), payload.get("analysisMode", "metadata_only"),
        )
        return _json_response(data=result, status=202)
    except ValueError as exc:
        return _json_response(400, str(exc), None, 400)
    except PermissionError as exc:
        return _json_response(403, str(exc), None, 403)
    except Exception:
        backend_logger.exception("viral analysis search failed : error_type = unexpected")
        return _json_response(500, "检索爆款视频失败，请稍后重试", None, 500)


@app.route('/viral-analysis/analyze', methods=['POST'])
def viral_analysis_analyze_route():
    payload = _viral_payload()
    try:
        result = start_viral_analysis(payload.get("itemIds"), payload.get("analysisMode", "deep"))
        return _json_response(data=result, status=202)
    except (ValueError, PermissionError) as exc:
        return _json_response(403 if isinstance(exc, PermissionError) else 400, str(exc), None, 403 if isinstance(exc, PermissionError) else 400)
    except BackgroundQueueFullError:
        return _json_response(429, "后台任务队列已满，请稍后重试", None, 429)
    except Exception:
        backend_logger.exception("viral analysis start failed : error_type = unexpected")
        return _json_response(500, "提交爆款分析失败，请稍后重试", None, 500)


@app.route('/viral-analysis/actions', methods=['POST'])
def viral_analysis_action_route():
    payload = _viral_payload()
    try:
        return _json_response(data=create_viral_action_proposal(payload.get("action"), payload.get("itemIds")))
    except (ValueError, PermissionError) as exc:
        return _json_response(403 if isinstance(exc, PermissionError) else 400, str(exc), None, 403 if isinstance(exc, PermissionError) else 400)
    except Exception:
        backend_logger.exception("viral action proposal failed : error_type = unexpected")
        return _json_response(500, "生成爆款动作提案失败，请稍后重试", None, 500)


@app.route('/viral-analysis/actions/<proposal_id>/confirm', methods=['POST'])
def viral_analysis_action_confirm_route(proposal_id):
    try:
        return _json_response(data=confirm_viral_action_proposal(proposal_id))
    except LookupError as exc:
        return _json_response(404, str(exc), None, 404)
    except ValueError as exc:
        return _json_response(400, str(exc), None, 400)
    except BackgroundQueueFullError:
        return _json_response(429, "后台任务队列已满，请稍后重试", None, 429)
    except Exception:
        backend_logger.exception("viral action confirmation failed : proposal_id = %s | error_type = unexpected", proposal_id)
        return _json_response(500, "确认爆款动作失败，请稍后重试", None, 500)


@app.route('/viral-analysis/items/state', methods=['POST'])
def viral_analysis_item_state_route():
    payload = _viral_payload()
    try:
        return _json_response(data=update_viral_item_state(payload.get("itemIds"), payload.get("state")))
    except (ValueError, PermissionError) as exc:
        return _json_response(403 if isinstance(exc, PermissionError) else 400, str(exc), None, 403 if isinstance(exc, PermissionError) else 400)
    except Exception:
        backend_logger.exception("viral item state update failed : error_type = unexpected")
        return _json_response(500, "更新视频状态失败，请稍后重试", None, 500)
