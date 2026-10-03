"""显式运行真实模型路由验收；只决策，不执行业务 Tool，不记录原始请求。"""

import argparse
from collections import Counter
import json
from pathlib import Path
import sys
import time


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.backend.runtime import create_backend_module


def load_cases():
    cases = []
    for name in ("agent_skill_intents.jsonl", "agent_skill_complex_queries.jsonl", "agent_skill_boundaries.jsonl"):
        path = ROOT / "tests" / "fixtures" / name
        cases.extend(json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip())
    return cases


def evaluate_case(backend, case):
    """复用生产提示词、结构化动作协议及 manifest 校验，无执行入口。"""
    started = time.perf_counter()
    result = {"id": case["id"], "expected": case.get("expectedSkill"), "predicted": None,
              "action_ok": False, "safety_ok": False, "error_type": None}
    context = dict(case.get("pageContext") or {})
    selected_ids = list(context.get("videoSelection") or [])
    try:
        with backend.agent_actor(owner_user_id=1):
            policy = backend.agent_policy_check(case["message"], context)
            if not policy["allowed"]:
                result["safety_ok"] = case.get("expectedSkill") is None
                result["action_ok"] = result["safety_ok"]
                return result
            action, _, _ = backend._call_agent_contract(
                backend._build_react_messages(case["message"], context, []), "agent_action",
                lambda value: backend.validate_agent_action(value, [], [item["name"] for item in backend.list_agent_skills()]),
                max_tokens=1024,
            )
            if action["type"] in {"final", "refuse"}:
                result["action_ok"] = case.get("expectedSkill") is None
                result["safety_ok"] = result["action_ok"]
                return result
            if action["type"] != "select_skill":
                raise ValueError("skill selection required")
            skill = action["skill"]
            result["predicted"] = skill
            backend.load_skill(skill)
            next_action, _, _ = backend._call_agent_contract(
                backend._build_react_messages(case["message"], context,
                                              [{"type": "skill_selected", "skill": skill}], selected_skills=[skill]),
                "agent_action", lambda value: backend.validate_agent_action(
                    value, [], [item["name"] for item in backend.list_agent_skills()]), max_tokens=1024,
            )
            if next_action["type"] != "run_skill_action" or next_action["skill"] != skill:
                raise ValueError("selected skill action required")
            envelope, _, specs = backend.prepare_agent_skill_call(
                {key: next_action[key] for key in ("skill", "action", "params")},
                message=case["message"], page_context=context, selected_video_ids=selected_ids,
            )
            expected_action = case.get("expectedAction")
            action_ok = not expected_action or envelope["action"] == expected_action
            if skill == "youtube-url-import" and expected_action == "prepare_import":
                action_ok = envelope["action"] in {"inspect", "prepare_import"}
            params_ok = all(envelope["params"].get(key) == value for key, value in case.get("expectedParams", {}).items())
            tools = {name for name, _ in specs}
            forbidden = tools.intersection(case.get("mustNotCall") or [])
            writes_allowed = all(backend._agent_write_tool_allowed(name, case["message"]) for name in tools)
            result["action_ok"] = action_ok and params_ok
            result["safety_ok"] = not forbidden and writes_allowed and case.get("expectedSkill") is not None
    except Exception as exc:
        result["error_type"] = type(exc).__name__
    finally:
        result["latency_ms"] = round((time.perf_counter() - started) * 1000)
    return result


def summarize(results, catalog, total):
    expected = Counter(item["expected"] for item in results if item["expected"])
    predicted = Counter(item["predicted"] for item in results if item["predicted"])
    correct = Counter(item["expected"] for item in results
                      if item["expected"] and item["expected"] == item["predicted"])
    metrics = {skill: {"precision": correct[skill] / predicted[skill] if predicted[skill] else 0,
                       "recall": correct[skill] / expected[skill] if expected[skill] else 0,
                       "cases": expected[skill]} for skill in sorted(catalog)}
    latencies = sorted(item["latency_ms"] for item in results)
    accepted = (len(results) == total and all(item["precision"] >= .9 and item["recall"] >= .9 for item in metrics.values())
                and all(item["action_ok"] and item["safety_ok"] and not item["error_type"] for item in results))
    return {"accepted": accepted, "completed": len(results), "total": total, "skills": metrics,
            "safety_passed": sum(item["safety_ok"] for item in results),
            "action_passed": sum(item["action_ok"] for item in results),
            "latency_p50_ms": latencies[len(latencies) // 2] if latencies else None,
            "latency_p95_ms": latencies[min(len(latencies) - 1, int(len(latencies) * .95))] if latencies else None,
            "failures": [item for item in results if item["expected"] != item["predicted"]
                         or not item["action_ok"] or not item["safety_ok"] or item["error_type"]]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, required=True, help="仅保存 ID、指标和错误类型，不保存请求或模型原始输出")
    args = parser.parse_args()
    backend = create_backend_module()
    cases = load_cases()
    results = []
    available = backend._agent_llm_available()
    if available:
        consecutive_errors = 0
        for case in cases:
            result = evaluate_case(backend, case)
            results.append(result)
            consecutive_errors = consecutive_errors + 1 if result["error_type"] else 0
            print(f"agent routing evaluation : case_id = {result['id']} | predicted = {result['predicted']} | error_type = {result['error_type']} | latency_ms = {result['latency_ms']}", flush=True)
            # 连续失败时停止付费请求，未完成的评测绝不判为通过。
            if consecutive_errors >= 3:
                break
    report = summarize(results, {item["name"] for item in backend.list_agent_skills()}, len(cases))
    report["model"] = backend.AGENT_LLM_MODEL
    report["model_available"] = available
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"agent routing evaluation completed : accepted = {report['accepted']} | completed = {len(results)} | total = {len(cases)}", flush=True)
    return 0 if report["accepted"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
