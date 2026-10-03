from scripts.evaluate_agent_skill_routing import evaluate_case, summarize
from app.backend.runtime import create_backend_module


def test_offline_evaluation_uses_production_contract_without_tools(monkeypatch):
    backend = create_backend_module()
    actions = iter([
        {"type": "select_skill", "skill": "local-video-status"},
        {"type": "run_skill_action", "skill": "local-video-status", "action": "list_by_status", "params": {"status": "processed"}},
    ])
    monkeypatch.setattr(backend, "_call_agent_contract", lambda *_a, **_k: (next(actions), {}, {}))
    monkeypatch.setattr(backend, "_run_agent_tool", lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("business tool executed")))
    result = evaluate_case(backend, {"id": "fixed", "message": "待发布视频有哪些", "expectedSkill": "local-video-status",
                                     "expectedAction": "list_by_status", "expectedParams": {"status": "processed"}})
    assert result["predicted"] == "local-video-status"
    assert result["action_ok"] and result["safety_ok"]
    assert not result["error_type"]


def test_incomplete_or_uncovered_evaluation_cannot_pass():
    result = {"id": "fixed", "expected": "a", "predicted": "a", "action_ok": True,
              "safety_ok": True, "error_type": None, "latency_ms": 10}
    assert not summarize([result], {"a"}, 2)["accepted"]
    assert not summarize([result], {"a", "b"}, 1)["accepted"]
    assert summarize([result], {"a"}, 1)["accepted"]
