"""抖音分析工具的 Agent 参数校验与执行适配。"""

from __future__ import annotations


DOUYIN_ANALYTICS_TOOL_NAMES = {"list_douyin_video_metrics", "get_douyin_video_metrics"}


def normalize_douyin_agent_args(name, args):
    if name not in DOUYIN_ANALYTICS_TOOL_NAMES:
        return args
    args = dict(args or {})
    if "accountId" in args and args["accountId"] not in (None, ""):
        args["accountId"] = int(args["accountId"])
    if name == "list_douyin_video_metrics":
        args["limit"] = max(1, min(int(args.get("limit") or 50), 100))
        args["sortBy"] = args.get("sortBy") if args.get("sortBy") in {"views", "engagementRate", "completionRate", "followersGained"} else "views"
        args["includeStrategy"] = bool(args.get("includeStrategy", True))
    return args


def run_douyin_agent_tool(name, args):
    if name == "list_douyin_video_metrics":
        return True, list_douyin_video_metrics(args.get("accountId"), args.get("fromDate"), args.get("toDate"), args.get("sortBy"), args.get("limit"), args.get("includeStrategy", True))
    if name == "get_douyin_video_metrics":
        return True, get_douyin_video_metrics(args.get("titleHash"), args.get("title"), args.get("accountId"), args.get("fromDate"), args.get("toDate"))
    return False, None


def douyin_analytics_skill_loaded(observations):
    return any(item.get("tool") == "load_skill" and (item.get("result") or {}).get("name") == "douyin-analytics" for item in observations or [])


def douyin_agent_result_cards(name, result):
    result = result if isinstance(result, dict) else {}
    if result.get("needsClarification"):
        actions = [
            {
                "type": "ask",
                "label": candidate.get("accountName") or f"账号 #{candidate.get('accountId')}",
                "message": f"我选择 accountId={candidate.get('accountId')}，继续分析抖音作品。",
            }
            for candidate in (result.get("candidates") or [])[:8]
        ]
        return [], actions
    if name == "get_douyin_video_metrics":
        current = result.get("current") or {}
        metrics = current.get("metrics") or {}
        return [{
            "type": "douyin-metrics",
            "title": current.get("title") or "抖音作品数据",
            "count": metrics.get("views"),
            "items": [
                {"title": "播放", "detail": metrics.get("views"), "status": f"点赞 {metrics.get('likes')} / 评论 {metrics.get('comments')}"},
                {"title": "互动率", "detail": (current.get("derived") or {}).get("engagementRate"), "status": f"粉丝增量 {metrics.get('followersGained')}"},
            ],
        }], []
    items = result.get("items") or []
    return [{
        "type": "douyin-ranking",
        "title": f"抖音作品表现（样本 {result.get('sample_count', 0)} 条）",
        "count": result.get("sample_count", 0),
        "items": [
            {
                "title": item.get("title") or "未命名作品",
                "detail": f"播放 {item.get('metrics', {}).get('views')} / 互动率 {(item.get('derived') or {}).get('engagementRate')}",
                "status": item.get("reviewStatus") or "公开",
            }
            for item in items[:5]
        ],
    }], []

