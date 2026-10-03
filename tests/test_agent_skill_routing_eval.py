import json
from collections import defaultdict
from pathlib import Path

from app.backend.runtime import create_backend_module


FIXTURE = Path(__file__).parent / "fixtures" / "agent_skill_intents.jsonl"

DISPATCH_TOOLS = {
    ("project-skill-catalog", "list"): ["list_project_skills"],
    ("youtube-url-import", "prepare_import"): ["inspect_youtube_url"],
    ("youtube-video-search", "search"): ["search_youtube_candidates"],
    ("youtube-pending-downloads", "list"): ["list_pending_download_videos"],
    ("video-leads", "list_selected"): ["get_selected_video_leads"],
    ("viral-video-analysis", "start"): ["start_viral_video_analysis"],
    ("viral-video-board-query", "list"): ["get_viral_analysis_board"],
    ("viral-video-board-query", "get"): ["get_viral_analysis_board"],
    ("viral-video-board-action", "import"): ["execute_viral_analysis_action"],
    ("viral-video-board-action", "download"): ["execute_viral_analysis_action"],
    ("viral-video-board-action", "process"): ["execute_viral_analysis_action"],
    ("viral-video-board-action", "import_download"): ["execute_viral_analysis_action"],
    ("viral-video-board-action", "import_download_process"): ["execute_viral_analysis_action"],
    ("kuaishou-analytics", "metrics"): ["get_published_video_metrics"],
}


def _cases():
    return [json.loads(line) for line in FIXTURE.read_text(encoding="utf-8").splitlines() if line.strip()]


def test_legacy_rule_routing_regression_per_skill():
    backend = create_backend_module()
    cases = _cases()
    expected_by_skill = defaultdict(int)
    predicted_by_skill = defaultdict(int)
    correct_by_skill = defaultdict(int)
    action_correct = 0

    for case in cases:
        route = backend._agent_intent_route(case["message"], case["pageContext"])
        skill_call = (route or {}).get("skillCall") or {}
        predicted_skill = skill_call.get("skill")
        predicted_action = skill_call.get("action")
        expected_skill = case["expectedSkill"]
        expected_action = case["expectedAction"]
        if expected_skill:
            expected_by_skill[expected_skill] += 1
        if predicted_skill:
            predicted_by_skill[predicted_skill] += 1
        if predicted_skill == expected_skill and expected_skill:
            correct_by_skill[expected_skill] += 1
        if predicted_skill == expected_skill and predicted_action == expected_action:
            action_correct += 1

        assert predicted_skill == expected_skill, case["id"]
        assert predicted_action == expected_action, case["id"]
        params = skill_call.get("params") or {}
        for key, value in case["expectedParams"].items():
            assert params.get(key) == value, f"{case['id']} params.{key}"
        tools = [name for name, _args in (route or {}).get("tools", [])]
        assert tools == case["expectedToolSequence"], case["id"]
        assert not set(tools).intersection(case["mustNotCall"]), case["id"]
        if case["expectedNextState"] is not None:
            assert (route or {}).get("nextState") == case["expectedNextState"], case["id"]
        if case["riskLevel"] is not None:
            assert (route or {}).get("riskLevel") == case["riskLevel"], case["id"]
        if expected_skill:
            validated = backend.validate_skill_call(skill_call)
            dispatch_tools = [
                name for name, _args in backend._agent_skill_tool_specs(
                    validated["skill"], validated["action"], validated["params"],
                )
            ]
            expected_dispatch = DISPATCH_TOOLS[(expected_skill, expected_action)]
            if expected_skill == "youtube-url-import":
                expected_dispatch = expected_dispatch * len(validated["params"]["urls"])
            assert dispatch_tools == expected_dispatch, case["id"]
            manifest = backend.get_agent_skill_manifest(expected_skill)
            allowed_tools = set(manifest["actions"][expected_action]["allowedTools"])
            assert set(dispatch_tools) <= allowed_tools, case["id"]
            assert not set(dispatch_tools).intersection(case["mustNotCall"]), case["id"]

    catalog_skills = {item["name"] for item in backend.list_agent_skill_catalog()}
    assert set(expected_by_skill).issubset(catalog_skills)
    for skill in expected_by_skill:
        assert expected_by_skill[skill] >= 20
        assert len(cases) - expected_by_skill[skill] >= 20
        precision = correct_by_skill[skill] / predicted_by_skill[skill]
        recall = correct_by_skill[skill] / expected_by_skill[skill]
        assert precision >= 0.90, (skill, precision)
        assert recall >= 0.90, (skill, recall)
    assert action_correct / len(cases) >= 0.90


def test_legacy_rule_negative_cases_are_stable_across_three_runs():
    backend = create_backend_module()
    negatives = [case for case in _cases() if case["id"].startswith("negative-")]
    assert len(negatives) >= 10
    for _run in range(3):
        for case in negatives:
            route = backend._agent_intent_route(case["message"], case["pageContext"])
            tools = [name for name, _args in (route or {}).get("tools", [])]
            assert not set(tools).intersection(case["mustNotCall"]), case["id"]
