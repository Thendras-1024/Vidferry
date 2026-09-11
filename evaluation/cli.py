"""Vidferry 评测命令行入口。"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .io import (
    DEFAULT_MANIFEST_ROOT,
    DEFAULT_RESULT_ROOT,
    load_jsonl,
    run_metadata,
    safe_run_directory,
    validate_manifest,
    write_json,
)
from .manifests import initialize_manifests
from .agent_v2 import export_completed_annotations, initialize_v2_manifest
from .reporting import compare_runs
from .source_subtitle import (
    apply_source_subtitle_annotations,
    build_source_subtitle_dataset,
    compare_source_subtitle_runs,
)
from .suites import run_evaluation


DEFAULT_SYSTEMS = {"asr": "faster-whisper", "translation": "google-review", "agent": "agent", "source_subtitle": "vision"}
SYSTEMS = {
    "asr": ("faster-whisper", "replay"),
    "translation": ("google", "review", "google-review", "replay"),
    "agent": ("agent", "replay"),
    "source_subtitle": ("vision", "ocr"),
}


def build_parser():
    parser = argparse.ArgumentParser(description="Vidferry 可重复效果评测")
    commands = parser.add_subparsers(dest="command", required=True)

    run = commands.add_parser("run", help="运行一个评测 suite")
    run.add_argument("--suite", choices=tuple(DEFAULT_SYSTEMS), required=True)
    run.add_argument("--run-id", required=True)
    run.add_argument("--manifest", type=Path)
    run.add_argument("--system")
    run.add_argument("--trials", type=int, default=3)
    run.add_argument("--result-root", type=Path, default=DEFAULT_RESULT_ROOT)
    run.add_argument("--resume", action="store_true")
    run.add_argument("--frame-count", type=int, choices=(12, 30), default=12)
    run.add_argument("--input-layout", choices=("individual", "montage4"))

    compare = commands.add_parser("compare", help="比较基线和候选运行")
    compare.add_argument("--baseline", required=True)
    compare.add_argument("--candidate", required=True)
    compare.add_argument("--output-id")
    compare.add_argument("--annotations", type=Path)
    compare.add_argument("--review-limit", type=int, default=60)
    compare.add_argument("--result-root", type=Path, default=DEFAULT_RESULT_ROOT)

    validate = commands.add_parser("validate", help="只校验清单")
    validate.add_argument("--suite", choices=tuple(DEFAULT_SYSTEMS), required=True)
    validate.add_argument("--manifest", type=Path)
    validate.add_argument("--system")

    initialize = commands.add_parser("init", help="生成 v1 标注工作清单")
    initialize.add_argument("--root", type=Path, default=DEFAULT_MANIFEST_ROOT)
    initialize.add_argument("--force", action="store_true")

    initialize_v2 = commands.add_parser("init-agent-v2", help="生成 v2 Agent Golden")
    initialize_v2.add_argument("--manifest", type=Path)
    initialize_v2.add_argument("--force", action="store_true")

    annotation_export = commands.add_parser("export-agent-annotations", help="校验已完成的 Langfuse 标注并生成 Golden 候选")
    annotation_export.add_argument("--source", type=Path, required=True)
    annotation_export.add_argument("--output", type=Path, required=True)
    annotation_export.add_argument("--audit", type=Path, required=True)

    source_build = commands.add_parser("source-subtitle-build", help="抽取原视频字幕识别评测帧")
    source_build.add_argument("--video-root", type=Path, default=Path("videos/youtube"))
    source_build.add_argument("--transcript-root", type=Path, default=Path("videos/transcripts"))
    source_build.add_argument("--media-root", type=Path, default=Path("evaluation/media/source_subtitle"))
    source_build.add_argument("--manifest", type=Path, default=Path("evaluation/manifests/v1/source_subtitle.jsonl"))
    source_build.add_argument("--force", action="store_true")

    source_annotate = commands.add_parser("source-subtitle-annotate", help="合并 GPT 视觉标注到字幕评测清单")
    source_annotate.add_argument("--manifest", type=Path, default=Path("evaluation/manifests/v1/source_subtitle.jsonl"))
    source_annotate.add_argument("--annotations", type=Path)
    source_annotate.add_argument("--output", type=Path)

    source_compare = commands.add_parser("source-subtitle-compare", help="比较 12 帧和 30 帧字幕识别结果")
    source_compare.add_argument("--run-12", type=Path, required=True)
    source_compare.add_argument("--run-30", type=Path, required=True)
    source_compare.add_argument("--output", type=Path, required=True)
    return parser


def _manifest(args):
    return args.manifest or DEFAULT_MANIFEST_ROOT / f"{args.suite}.jsonl"


def _system(args):
    system = args.system or DEFAULT_SYSTEMS[args.suite]
    if system not in SYSTEMS[args.suite]:
        raise ValueError(f"suite {args.suite} 不支持 system {system}，可选值为 {', '.join(SYSTEMS[args.suite])}")
    return system


def _validate(args):
    manifest, system = _manifest(args), _system(args)
    cases = load_jsonl(manifest)
    errors = validate_manifest(cases, args.suite, system=system)
    if errors:
        _print_manifest_errors(args.suite, errors)
        return 2
    print(f"eval manifest valid : suite = {args.suite} | cases = {len(cases)} | file = {manifest}")
    return 0


def _run(args, argv):
    manifest, system = _manifest(args), _system(args)
    cases = load_jsonl(manifest)
    errors = validate_manifest(cases, args.suite, system=system)
    if errors:
        _print_manifest_errors(args.suite, errors)
        return 2
    run_dir = safe_run_directory(args.run_id, args.result_root, resume=args.resume)
    metadata = run_metadata(run_id=args.run_id, suite=args.suite, system=system, manifest=manifest, command=argv)
    metadata["trials"] = max(1, args.trials) if args.suite == "agent" else 1
    if args.suite == "source_subtitle":
        metadata["frameCount"] = args.frame_count
        metadata["inputLayout"] = args.input_layout or str((cases[0].get("inputLayout") if cases else "") or "individual")
    existing_metadata_path = run_dir / "metadata.json"
    if args.resume and existing_metadata_path.is_file():
        existing = json.loads(existing_metadata_path.read_text(encoding="utf-8"))
        fields = ("suite", "system", "manifestHash")
        mismatched = [field for field in fields if existing.get(field) != metadata.get(field)]
        if mismatched:
            raise ValueError(f"--resume 运行契约不一致 : fields = {','.join(mismatched)}")
        metadata["resumedAt"] = metadata["createdAt"]
        metadata["createdAt"] = existing.get("createdAt") or metadata["createdAt"]
    write_json(run_dir / "metadata.json", metadata)
    summary = run_evaluation(
        cases,
        suite=args.suite,
        system=system,
        trials=max(1, args.trials),
        run_dir=run_dir,
        metadata=metadata,
        resume=args.resume,
    )
    (run_dir / "report.md").write_text(_run_report(summary), encoding="utf-8")
    print(f"eval run finished : suite = {args.suite} | run_id = {args.run_id} | succeeded = {summary['succeeded']} | failed = {summary['failed']}")
    return 0 if summary["complete"] else 2


def _resolve_run(value, root):
    path = Path(value)
    return path if path.is_dir() else Path(root) / value


def _compare(args):
    baseline = _resolve_run(args.baseline, args.result_root)
    candidate = _resolve_run(args.candidate, args.result_root)
    output_id = args.output_id or f"compare-{baseline.name}--{candidate.name}"
    output_dir = safe_run_directory(output_id, args.result_root)
    try:
        comparison = compare_runs(
            baseline,
            candidate,
            output_dir,
            annotations_path=args.annotations,
            review_limit=max(1, args.review_limit),
        )
    except Exception:
        if output_dir.is_dir() and not any(output_dir.iterdir()):
            output_dir.rmdir()
        raise
    classification_code = {
        "确认提升": "confirmed_improvement",
        "倾向提升": "likely_improvement",
        "无明确差异": "no_clear_difference",
        "确认回归": "confirmed_regression",
    }.get(comparison["classification"], "unknown")
    print(f"eval compare finished : baseline = {baseline.name} | candidate = {candidate.name} | classification = {classification_code} | hard_gate = {comparison['hardGate']['passed']}")
    return 0 if comparison["hardGate"]["passed"] else 3


def _run_report(summary):
    return "\n".join([
        f"# {summary['suite']} 评测运行",
        "",
        f"- Run ID：`{summary['runId']}`",
        f"- System：`{summary['system']}`",
        f"- 数据集：`{summary['datasetVersion']}`",
        f"- 完成：{'是' if summary['complete'] else '否'}",
        f"- 成功 / 失败：{summary['succeeded']} / {summary['failed']}",
        "",
        "## 指标",
        "",
        "```json",
        json.dumps(summary.get("metrics") or {}, ensure_ascii=False, indent=2, sort_keys=True),
        "```",
        "",
    ])


def _print_manifest_errors(suite, errors, limit=20):
    for error in errors[:limit]:
        print(f"eval manifest invalid : suite = {suite} | {error}", file=sys.stderr)
    if len(errors) > limit:
        print(f"eval manifest invalid : suite = {suite} | omitted_errors = {len(errors) - limit}", file=sys.stderr)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    args = build_parser().parse_args(argv)
    try:
        if args.command == "init":
            paths = initialize_manifests(args.root, force=args.force)
            print(f"eval manifests initialized : root = {args.root} | files = {len(paths)}")
            return 0
        if args.command == "init-agent-v2":
            path = initialize_v2_manifest(args.manifest or DEFAULT_MANIFEST_ROOT.parent / "v2" / "agent.jsonl", force=args.force)
            print(f"eval agent v2 initialized : manifest = {path}")
            return 0
        if args.command == "export-agent-annotations":
            result = export_completed_annotations(args.source, args.output, args.audit)
            print(f"eval agent annotations exported : accepted = {result['accepted']} | rejected = {result['rejected']}")
            return 0 if not result["rejected"] else 2
        if args.command == "source-subtitle-build":
            result = build_source_subtitle_dataset(
                video_root=args.video_root,
                transcript_root=args.transcript_root,
                media_root=args.media_root,
                manifest_path=args.manifest,
                force=args.force,
            )
            print(
                "eval source subtitle dataset built : "
                f"videos = {result['videos']} | cases = {result['cases']} | "
                f"frames = {result['frames']} | errors = {result['errors']}"
            )
            return 0 if not result["errors"] else 2
        if args.command == "source-subtitle-annotate":
            annotations = args.annotations or args.manifest.with_name(args.manifest.stem + ".annotations.jsonl")
            result = apply_source_subtitle_annotations(
                manifest_path=args.manifest,
                annotations_path=annotations,
                output_path=args.output,
            )
            print(f"eval source subtitle annotations applied : updated = {result['updated']} | total = {result['total']}")
            return 0
        if args.command == "source-subtitle-compare":
            result = compare_source_subtitle_runs(args.run_12, args.run_30)
            write_json(args.output, result)
            print(f"eval source subtitle comparison finished : paired = {result['pairedCases']} | corrected_by_30 = {result['correctedBy30']} | regressed_by_30 = {result['regressedBy30']}")
            return 0
        if args.command == "validate":
            return _validate(args)
        if args.command == "run":
            return _run(args, argv)
        return _compare(args)
    except Exception as exc:
        print(f"eval command failed : command = {args.command} | error_type = {exc.__class__.__name__} | reason = {' '.join(str(exc).split())[:300]}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
