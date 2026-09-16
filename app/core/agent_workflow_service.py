"""Agent 工作流 Run/Step 状态、幂等和受控任务操作。"""

from __future__ import annotations

import hashlib as _hashlib
import uuid as _uuid


_AGENT_RUN_TERMINAL = {"success", "partial", "failed", "cancelled"}
_AGENT_STEP_SUCCESS = {"success", "reused"}
_AGENT_STEP_FAILED = {"failed", "abnormal"}
_AGENT_RUN_COLUMNS = "id, owner_user_id, session_id, proposal_id, proposal_key, action, status, idempotency_key, error_reason, created_at, started_at, finished_at, updated_at"
_AGENT_STEP_COLUMNS = "id, run_id, owner_user_id, ordinal, kind, action, video_id, workflow_job_id, candidate_analysis_job_id, retry_of_step_id, status, error_reason, created_at, updated_at"


def _agent_workflow_owner():
    owner = _agent_current_user_id()
    if owner is None:
        raise PermissionError("登录用户不能为空")
    return int(owner)


def _agent_workflow_idempotency(owner, session_id, proposal_id, proposal_key):
    raw = f"{owner}:{session_id}:{proposal_key}:{proposal_id}"
    return _hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _agent_workflow_row(row):
    item = dict(row or {})
    return {
        "id": str(item.get("id") or ""),
        "ownerUserId": item.get("owner_user_id"),
        "sessionId": str(item.get("session_id") or ""),
        "proposalId": str(item.get("proposal_id") or ""),
        "proposalKey": str(item.get("proposal_key") or ""),
        "action": str(item.get("action") or ""),
        "status": str(item.get("status") or "queued"),
        "idempotencyKey": str(item.get("idempotency_key") or ""),
        "errorReason": str(item.get("error_reason") or ""),
        "createdAt": item.get("created_at") or "",
        "startedAt": item.get("started_at") or "",
        "finishedAt": item.get("finished_at") or "",
        "updatedAt": item.get("updated_at") or "",
    }


def _agent_workflow_step_row(row):
    item = dict(row or {})
    return {
        "id": str(item.get("id") or ""),
        "runId": str(item.get("run_id") or ""),
        "ordinal": int(item.get("ordinal") or 0),
        "kind": str(item.get("kind") or "workflow"),
        "action": str(item.get("action") or ""),
        "status": str(item.get("status") or "queued"),
        "videoId": str(item.get("video_id") or ""),
        "workflowJobId": str(item.get("workflow_job_id") or ""),
        "candidateAnalysisJobId": str(item.get("candidate_analysis_job_id") or ""),
        "retryOfStepId": str(item.get("retry_of_step_id") or ""),
        "errorReason": str(item.get("error_reason") or ""),
        "createdAt": item.get("created_at") or "",
        "updatedAt": item.get("updated_at") or "",
    }


def create_agent_workflow_run(session_id, proposal_id, proposal_key, action, *, workflow_jobs=None, analysis_jobs=None):
    owner = _agent_workflow_owner()
    session_id = str(session_id or "").strip()
    proposal_id = str(proposal_id or "").strip()
    proposal_key = str(proposal_key or "").strip()
    if not session_id or not proposal_id or not proposal_key:
        raise ValueError("Agent 工作流缺少提案归属")
    idem = _agent_workflow_idempotency(owner, session_id, proposal_id, proposal_key)
    run_id = f"agent_run_{_uuid.uuid4().hex}"
    workflow_jobs = [item for item in workflow_jobs or [] if isinstance(item, dict) and item.get("id")]
    analysis_jobs = [item for item in analysis_jobs or [] if isinstance(item, dict) and item.get("id")]
    with _db_connect(row_factory=True) as conn:
        cursor = conn.cursor()
        cursor.execute(f"SELECT {_AGENT_RUN_COLUMNS} FROM agent_workflow_runs WHERE idempotency_key = %s", (idem,))
        existing = cursor.fetchone()
        if existing:
            run_id = existing["id"]
        else:
            cursor.execute(
                """
                INSERT INTO agent_workflow_runs (id, owner_user_id, session_id, proposal_id, proposal_key, action, idempotency_key)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                """,
                (run_id, owner, session_id, proposal_id, proposal_key, str(action or "workflow"), idem),
            )
        cursor.execute("SELECT COUNT(*) AS total FROM agent_workflow_steps WHERE run_id = %s", (run_id,))
        has_steps = int(cursor.fetchone()["total"] or 0) > 0
        if not has_steps:
            ordinal = 0
            for item in workflow_jobs:
                step_id = f"agent_step_{_uuid.uuid4().hex}"
                step_key = f"{idem}:workflow:{item['id']}"
                cursor.execute(
                    """
                    INSERT INTO agent_workflow_steps (id, run_id, owner_user_id, ordinal, kind, action, video_id, workflow_job_id, idempotency_key)
                    VALUES (%s, %s, %s, %s, 'workflow', %s, %s, %s, %s)
                    ON CONFLICT (idempotency_key) DO NOTHING
                    """,
                    (step_id, run_id, owner, ordinal, str(action or "workflow"), item.get("videoId") or "", str(item["id"]), step_key),
                )
                ordinal += 1
            for item in analysis_jobs:
                step_id = f"agent_step_{_uuid.uuid4().hex}"
                step_key = f"{idem}:candidate_analysis:{item['id']}"
                cursor.execute(
                    """
                    INSERT INTO agent_workflow_steps (id, run_id, owner_user_id, ordinal, kind, action, video_id, candidate_analysis_job_id, idempotency_key)
                    VALUES (%s, %s, %s, %s, 'candidate_analysis', %s, %s, %s, %s)
                    ON CONFLICT (idempotency_key) DO NOTHING
                    """,
                    (step_id, run_id, owner, ordinal, str(action or "candidate_analysis"), item.get("videoId") or "", str(item["id"]), step_key),
                )
                ordinal += 1
        conn.commit()
    return get_agent_workflow_run(run_id)


def _agent_workflow_step_status(step, owner, session_id=""):
    if step.get("workflowJobId"):
        try:
            job = get_youtube_workflow_job(step["workflowJobId"], owner)
        except LookupError:
            return "failed", "工作流任务不存在"
        return job.get("status") or "queued", job.get("errorReason") or job.get("message") or ""
    if step.get("candidateAnalysisJobId"):
        try:
            job = get_candidate_analysis_job(step["candidateAnalysisJobId"], session_id)
        except LookupError:
            return "failed", "候选分析任务不存在"
        return job.get("status") or "queued", job.get("errorReason") or job.get("message") or ""
    return step.get("status") or "queued", step.get("errorReason") or ""


def _agent_workflow_status(statuses, fallback="queued"):
    if not statuses:
        return fallback
    if all(status in _AGENT_STEP_SUCCESS for status in statuses):
        return "success"
    successful = any(status in _AGENT_STEP_SUCCESS for status in statuses)
    failed = any(status in _AGENT_STEP_FAILED for status in statuses)
    cancelled = any(status == "cancelled" for status in statuses)
    if successful and (failed or cancelled):
        return "partial"
    if failed:
        return "failed"
    if cancelled:
        return "cancelled"
    if any(status in {"running", "waiting_confirmation", "waiting_publish"} for status in statuses):
        return "running"
    if any(status == "queued" for status in statuses):
        return "queued"
    if any(status == "paused" for status in statuses):
        return "paused"
    return fallback


def get_agent_workflow_run(run_id):
    owner = _agent_workflow_owner()
    with _db_connect(row_factory=True) as conn:
        cursor = conn.cursor()
        cursor.execute(f"SELECT {_AGENT_RUN_COLUMNS} FROM agent_workflow_runs WHERE id = %s AND owner_user_id = %s", (str(run_id), owner))
        run = cursor.fetchone()
        if not run:
            return None
        cursor.execute(f"SELECT {_AGENT_STEP_COLUMNS} FROM agent_workflow_steps WHERE run_id = %s AND owner_user_id = %s ORDER BY ordinal, created_at", (str(run_id), owner))
        steps = [_agent_workflow_step_row(row) for row in cursor.fetchall()]
    for step in steps:
        step["status"], step["message"] = _agent_workflow_step_status(step, owner, str(run.get("session_id") or run.get("sessionId") or ""))
        step["errorReason"] = step["message"] if step["status"] in _AGENT_STEP_FAILED else ""
    statuses = [item["status"] for item in steps]
    status = _agent_workflow_status(statuses, str(run.get("status") or "queued"))
    item = _agent_workflow_row(run)
    item["status"] = status
    item["steps"] = steps
    return item


def _agent_workflow_job_runner(job):
    if str(job.get("operation") or "") == "agent_download_only":
        return run_youtube_download_job
    if str(job.get("operation") or "") in {"agent_download_then_process", "process", "workflow_publish"}:
        return run_youtube_workflow
    if str(job.get("step") or "") == "download":
        return run_youtube_download_job
    return run_youtube_workflow if any(job.get(key) for key in ("publishToDouyin", "publishToBilibili", "publishToXiaohongshu", "publishToKuaishou", "publishToTencent")) else run_youtube_translate_job


def control_agent_workflow_run(run_id, action):
    owner = _agent_workflow_owner()
    action = str(action or "").strip().lower()
    if action not in {"cancel", "pause", "resume", "retry"}:
        raise ValueError("不支持的 Agent 工作流操作")
    run = get_agent_workflow_run(run_id)
    if not run:
        raise LookupError("Agent 工作流不存在")
    results = []
    for step in run.get("steps") or []:
        previous_status = step.get("status") or "queued"
        if action == "retry" and previous_status not in {"failed", "abnormal", "cancelled", "paused"}:
            continue
        should_requeue = (
            action == "resume" and previous_status == "paused"
        ) or (
            action == "retry" and previous_status in {"failed", "abnormal", "cancelled", "paused"}
        )
        if step.get("workflowJobId"):
            job = control_youtube_workflow_job(step["workflowJobId"], action, owner)
            if should_requeue and job.get("status") == "queued":
                _submit_background_task(workflow_job_resource(job), _agent_workflow_job_runner(job), job["id"], owner_user_id=owner)
        elif step.get("candidateAnalysisJobId"):
            session_id = run.get("sessionId") or run.get("session_id") or ""
            job = control_candidate_analysis_job(step["candidateAnalysisJobId"], action, session_id=session_id) if session_id else control_candidate_analysis_job(step["candidateAnalysisJobId"], action)
            if should_requeue and job.get("status") == "queued":
                _submit_background_task("candidate_analysis", run_candidate_analysis_job, job["id"])
        else:
            continue
        results.append(job)
    return get_agent_workflow_run(run_id) or {"id": run_id, "action": action, "jobs": results}
