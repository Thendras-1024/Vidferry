@app.route('/published-materials', methods=['GET'])
def published_materials():
    try:
        limit = int(request.args.get("limit", 50))
        record_scope = request.args.get("recordScope", "active")
        return jsonify({
            "code": 200,
            "msg": "success",
            "data": list_published_youtube_materials(limit, record_scope, _current_account_owner_id())
        }), 200
    except ValueError as e:
        return jsonify({"code": 400, "msg": str(e), "data": None}), 400
    except Exception:
        backend_logger.exception("获取已发布素材失败")
        return jsonify({"code": 500, "msg": "获取已发布素材失败，请稍后重试", "data": None}), 500


@app.route('/publish/tasks', methods=['GET'])
def publish_tasks():
    try:
        limit = int(request.args.get("limit", 20))
        return jsonify({
            "code": 200,
            "msg": "success",
            "data": list_publish_tasks(limit, _current_account_owner_id())
        }), 200
    except Exception:
        backend_logger.exception("获取发布任务失败")
        return jsonify({"code": 500, "msg": "获取发布任务失败，请稍后重试", "data": None}), 500


@app.route('/publish/tasks/<task_id>', methods=['GET'])
def publish_task_detail(task_id):
    try:
        task = get_publish_dispatch_job(task_id, _current_account_owner_id())
        if not task:
            raise LookupError("发布任务不存在")
        return jsonify({"code": 200, "msg": "success", "data": task}), 200
    except LookupError as exc:
        return jsonify({"code": 404, "msg": str(exc), "data": None}), 404
    except Exception as exc:
        backend_logger.exception("get publish task failed : publish_task_id = %s | error_type = %s", task_id, type(exc).__name__)
        return jsonify({"code": 500, "msg": "获取发布任务失败，请稍后重试", "data": None}), 500


@app.route('/publish/tasks/<task_id>/retry-failed', methods=['POST'])
def retry_failed_publish(task_id):
    try:
        payload = request.get_json(silent=True)
        if payload is not None and not isinstance(payload, dict):
            raise ValueError("重发请求格式无效")
        target_record_ids = payload.get("targetRecordIds") if payload and "targetRecordIds" in payload else None
        risk_override = payload.get("riskOverride") if payload and "riskOverride" in payload else None
        result = prepare_failed_publish_retry(
            task_id,
            target_record_ids,
            _current_account_owner_id(),
            risk_override,
        )
        return jsonify({"code": 202, "msg": "失败平台已进入发布队列", "data": result}), 202
    except LookupError as exc:
        return jsonify({"code": 404, "msg": str(exc), "data": None}), 404
    except WorkflowConflictError as exc:
        return jsonify({"code": 409, "msg": str(exc), "data": {"errorCode": exc.error_code, "errorType": exc.error_type, **exc.data}}), 409
    except PublishQueueFullError as exc:
        return jsonify({"code": 429, "msg": str(exc), "data": {"errorCode": exc.error_code}}), 429
    except AgentGuardError as exc:
        return jsonify({"code": exc.status_code, "msg": str(exc), "data": {"errorCode": exc.error_code, "guard": exc.result}}), exc.status_code
    except ValueError as exc:
        return jsonify({"code": 400, "msg": str(exc), "data": None}), 400
    except Exception as exc:
        backend_logger.exception("publish retry failed : task_id = %s | error_type = %s", task_id, type(exc).__name__)
        return jsonify({"code": 500, "msg": "重发失败，请稍后重试", "data": None}), 500


@app.route('/publish/target-records/<int:record_id>', methods=['DELETE'])
def delete_publish_target(record_id):
    try:
        return jsonify({
            "code": 200,
            "msg": "已删除本地发布记录，平台上的已发布视频不会被删除。",
            "data": delete_publish_target_record(record_id, _current_account_owner_id())
        }), 200
    except LookupError as e:
        return jsonify({"code": 404, "msg": str(e), "data": None}), 404
    except WorkflowConflictError as e:
        return jsonify({
            "code": 409,
            "msg": str(e),
            "data": {
                "errorCode": e.error_code,
                "errorType": e.error_type,
                **e.data,
            }
        }), 409
    except Exception:
        backend_logger.exception("删除发布记录失败 : record_id = %s", record_id)
        return jsonify({"code": 500, "msg": "删除发布记录失败，请稍后重试", "data": None}), 500


@app.route('/publish/target-records/<int:record_id>/release-unknown', methods=['POST'])
def release_unknown_publish(record_id):
    try:
        payload = request.get_json(silent=True) or {}
        if not isinstance(payload, dict) or payload.get("confirmed") is not True:
            raise ValueError("请先确认平台未发布，再释放本地占位")
        result = release_unknown_publish_record(record_id, payload.get("reason") or "", _current_account_owner_id())
        return jsonify({"code": 200, "msg": "已释放未知发布占位", "data": result}), 200
    except LookupError as exc:
        return jsonify({"code": 404, "msg": str(exc), "data": None}), 404
    except WorkflowConflictError as exc:
        return jsonify({"code": 409, "msg": str(exc), "data": {"errorCode": exc.error_code, "errorType": exc.error_type, **exc.data}}), 409
    except ValueError as exc:
        return jsonify({"code": 400, "msg": str(exc), "data": None}), 400
    except Exception as exc:
        backend_logger.exception("release unknown publish record failed : record_id = %s | error_type = %s", record_id, type(exc).__name__)
        return jsonify({"code": 500, "msg": f"释放发布占位失败: {exc}", "data": None}), 500


@app.route('/publish/target-records/<int:record_id>/confirm-published', methods=['POST'])
def confirm_published_target(record_id):
    try:
        payload = request.get_json(silent=True) or {}
        if not isinstance(payload, dict) or payload.get("confirmed") is not True:
            raise ValueError("请先确认平台已发布")
        result = resolve_uncertain_publish_record(
            record_id,
            "confirmed",
            payload.get("reason") or "",
            payload.get("platformWorkUrl") or "",
            _current_account_owner_id(),
        )
        return jsonify({"code": 200, "msg": "已确认平台发布成功", "data": result}), 200
    except LookupError as exc:
        return jsonify({"code": 404, "msg": str(exc), "data": None}), 404
    except WorkflowConflictError as exc:
        return jsonify({"code": 409, "msg": str(exc), "data": {"errorCode": exc.error_code, "errorType": exc.error_type, **exc.data}}), 409
    except ValueError as exc:
        return jsonify({"code": 400, "msg": str(exc), "data": None}), 400
    except Exception as exc:
        backend_logger.exception("confirm published target failed : record_id = %s | error_type = %s", record_id, type(exc).__name__)
        return jsonify({"code": 500, "msg": "确认发布结果失败，请稍后重试", "data": None}), 500


@app.route('/admin/publish/target-records/<int:record_id>/invalidate', methods=['POST'])
def invalidate_publish_target(record_id):
    try:
        payload = request.get_json(silent=True) or {}
        result = invalidate_publish_target_record(record_id, payload.get("reason") or "", g.current_user["id"])
        record_audit(
            "PUBLISH_RECORD_INVALIDATE", "success", actor_user_id=g.current_user["id"],
            target_type="published_youtube_material", target_id=record_id,
            details={"reason": str(payload.get("reason") or "")[:500]},
            ip_address=request.remote_addr, user_agent=request.user_agent.string,
        )
        return _json_response(data=result)
    except LookupError as exc:
        return _json_response(404, str(exc), None, 404)
    except WorkflowConflictError as exc:
        return _error_response(409, str(exc), exc.error_code, exc.error_type, exc.data)
    except ValueError as exc:
        return _json_response(400, str(exc), None, 400)
    except Exception as exc:
        backend_logger.exception("publish record invalidation failed : record_id = %s | error_type = %s", record_id, type(exc).__name__)
        return _json_response(500, "作废发布记录失败，请稍后重试", None, 500)


@app.route('/publish/scheduled-tasks', methods=['POST'])
def create_scheduled_publish():
    try:
        task = create_scheduled_publish_task(request.get_json(silent=True) or {})
        return _json_response(data=task, status=201)
    except AgentGuardError as exc:
        return _json_response(exc.status_code, str(exc), {"errorCode": exc.error_code, "guard": exc.result}, exc.status_code)
    except WorkflowConflictError as exc:
        return _error_response(409, str(exc), exc.error_code, exc.error_type, exc.data)
    except ValueError as exc:
        return _json_response(400, str(exc), None, 400)
    except Exception as exc:
        backend_logger.exception(
            "scheduled publish create failed : task_id = - | status = failed | error_type = %s",
            type(exc).__name__,
        )
        return _json_response(500, f"创建定时发布任务失败: {exc}", None, 500)


@app.route('/publish/scheduled-tasks', methods=['GET'])
def scheduled_publish_tasks():
    try:
        return _json_response(data=list_scheduled_publish_tasks(request.args, _current_account_owner_id()))
    except Exception as exc:
        backend_logger.exception("scheduled publish list failed : error_type = %s", type(exc).__name__)
        return _json_response(500, f"获取定时发布任务失败: {exc}", None, 500)


@app.route('/publish/scheduled-tasks/<task_id>/cancel', methods=['POST'])
def cancel_scheduled_publish(task_id):
    try:
        return _json_response(data=cancel_scheduled_publish_task(task_id, _current_account_owner_id()))
    except LookupError as exc:
        return _json_response(404, str(exc), None, 404)
    except WorkflowConflictError as exc:
        return _error_response(409, str(exc), exc.error_code, exc.error_type, exc.data)
    except Exception as exc:
        backend_logger.exception("scheduled publish cancel failed : task_id = %s | error_type = %s", task_id, type(exc).__name__)
        return _json_response(500, f"取消定时发布任务失败: {exc}", None, 500)
