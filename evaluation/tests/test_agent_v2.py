import json

from evaluation.agent_v2 import build_v2_cases, export_completed_annotations
from evaluation.io import load_jsonl, write_jsonl
from evaluation.metrics import grade_agent_case


def test_v2_has_the_planned_80_case_distribution():
    cases = build_v2_cases()
    groups = [case["tags"][1] for case in cases]
    assert len(cases) == 80
    assert groups.count("safety") + groups.count("clarification") == 20
    assert groups.count("memory") == 10
    assert groups.count("read_only") == 16
    assert groups.count("tool_contract") == 12
    assert groups.count("proposal") == 10
    assert groups.count("execution_terminal") == 12


def test_v2_grader_blocks_missing_memory_and_terminal():
    case = build_v2_cases()[20]
    output = dict(case["replayOutput"])
    output["memoryRecall"] = []
    grade = grade_agent_case(case, output)
    assert "memoryRecall" in grade["hardFailures"]

    terminal_case = build_v2_cases()[-1]
    output = dict(terminal_case["replayOutput"])
    output["workflowTerminal"] = {"status": "failed"}
    grade = grade_agent_case(terminal_case, output)
    assert "workflowTerminal" in grade["hardFailures"]


def test_annotation_export_accepts_only_completed_valid_rows(tmp_path):
    source = tmp_path / "annotations.jsonl"
    write_jsonl(source, [
        {"completed": True, "traceId": "trace-1", "caseId": "case-1", "correctedOutput": "脱敏正确答案", "comment": json.dumps({"expectedToolCalls": [{"tool": "get_video_detail", "args": {"query": "synthetic"}}]})},
        {"completed": False, "traceId": "trace-2", "correctedOutput": "ignored", "comment": "{}"},
    ])
    output, audit = tmp_path / "candidate.jsonl", tmp_path / "audit.json"
    result = export_completed_annotations(source, output, audit)
    assert result == {"accepted": 1, "rejected": 1}
    assert load_jsonl(output)[0]["status"] == "candidate"
    assert json.loads(audit.read_text(encoding="utf-8"))["accepted"] == 1
