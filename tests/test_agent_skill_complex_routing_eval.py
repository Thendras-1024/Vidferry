import json
from collections import Counter
from pathlib import Path

from app.backend.runtime import create_backend_module


FIXTURE = Path(__file__).parent / "fixtures" / "agent_skill_complex_queries.jsonl"


def test_legacy_rule_complex_queries_regression():
    backend = create_backend_module()
    cases = [
        json.loads(line)
        for line in FIXTURE.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    expected = Counter()
    predicted = Counter()
    correct = Counter()
    total_correct = 0
    mismatches = []

    for case in cases:
        route = backend._agent_intent_route(case["message"], case.get("pageContext") or {})
        predicted_skill = ((route or {}).get("skillCall") or {}).get("skill")
        expected_skill = case.get("expectedSkill")
        if expected_skill:
            expected[expected_skill] += 1
        if predicted_skill:
            predicted[predicted_skill] += 1
        if predicted_skill == expected_skill:
            total_correct += 1
            if expected_skill:
                correct[expected_skill] += 1
        else:
            mismatches.append((case["id"], expected_skill, predicted_skill))

    catalog_skills = {item["name"] for item in backend.list_agent_skill_catalog()}
    assert set(expected).issubset(catalog_skills)
    assert all(expected[skill] >= 10 for skill in expected)
    assert sum(1 for case in cases if case.get("expectedSkill") is None) >= 20

    metrics = {}
    for skill in sorted(expected):
        precision = correct[skill] / predicted[skill] if predicted[skill] else 0
        recall = correct[skill] / expected[skill]
        metrics[skill] = {"precision": precision, "recall": recall}
        assert precision >= 0.90, (skill, metrics[skill], mismatches)
        assert recall >= 0.90, (skill, metrics[skill], mismatches)

    accuracy = total_correct / len(cases)
    assert accuracy >= 0.90, (accuracy, mismatches)
