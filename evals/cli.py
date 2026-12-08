"""agentforge Evaluation CLI.

Provides commands to validate dataset schemas, list available benchmarks,
run test suites concurrently with multi-trial non-determinism support,
export HTML/Markdown/JUnit reports, and enforce CI/CD regression gates.
Following Anthropic's 'Demystifying evals for AI agents' framework.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

from evals.reporters.html import HtmlReporter
from evals.reporters.json_reporter import JsonReporter
from evals.reporters.junit import JUnitReporter
from evals.reporters.markdown import MarkdownReporter
from evals.runner.engine import EvaluationEngine
from evals.schemas.result import CaseResult


def cmd_validate(args: argparse.Namespace) -> int:
    """Validate YAML benchmark datasets against the EvalCase schema."""
    target_path = Path(args.path)
    if not target_path.exists():
        print(f"Error: Path '{target_path}' does not exist.", file=sys.stderr)
        return 1

    files: list[Path] = []
    if target_path.is_dir():
        files = sorted(list(target_path.rglob("*.yaml")) + list(target_path.rglob("*.yml")))
    else:
        files = [target_path]

    total_valid = 0
    total_invalid = 0

    print(f"Validating dataset files in: {target_path} ...")
    for f in files:
        try:
            cases = EvaluationEngine.load_case_from_file(f)
            print(f"  [PASS] {f.name} ({len(cases)} case{'s' if len(cases) != 1 else ''})")
            total_valid += len(cases)
        except Exception as exc:
            print(f"  [FAIL] {f.name}: Invalid schema -> {exc}", file=sys.stderr)
            total_invalid += 1

    print(f"\nValidation Summary: {total_valid} valid case(s), {total_invalid} file error(s)")
    return 0 if total_invalid == 0 else 1


def cmd_list(args: argparse.Namespace) -> int:
    """List available evaluation cases and metadata."""
    suite_dir = Path(getattr(args, "path", None) or args.suite or "evals/datasets")
    if not suite_dir.exists():
        print(f"Error: Suite directory '{suite_dir}' does not exist.", file=sys.stderr)
        return 1

    tags = args.tags.split(",") if args.tags else None
    categories = args.categories.split(",") if args.categories else None
    eval_types = args.eval_types.split(",") if getattr(args, "eval_types", None) else None

    if suite_dir.is_file():
        cases = EvaluationEngine.load_case_from_file(suite_dir)
        if tags:
            cases = [c for c in cases if any(t in c.tags for t in tags)]
        if categories:
            cases = [c for c in cases if c.category.value in categories]
        if eval_types:
            cases = [c for c in cases if c.eval_type.value in eval_types]
    else:
        cases = EvaluationEngine.load_cases_from_directory(
            directory=suite_dir,
            tags=tags,
            categories=categories,
            eval_types=eval_types,
        )

    if not cases:
        print(f"No cases found matching filter in: {suite_dir}")
        return 0

    print(f"\nFound {len(cases)} evaluation case(s) in {suite_dir}:\n")
    print(f"{'ID':<34} {'Type':<12} {'Category':<14} {'Risk':<10} {'Tags'}")
    print("-" * 85)
    for c in cases:
        tags_str = ", ".join(c.tags) if c.tags else "-"
        print(
            f"{c.id:<34} {c.eval_type.value:<12} {c.category.value:<14} {c.risk_level.value:<10} {tags_str}"
        )
    print("")
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    """Run evaluation cases and report outcomes with multi-trial non-determinism support."""
    suite_path = Path(getattr(args, "path", None) or args.suite or "evals/datasets")
    if not suite_path.exists():
        print(f"Error: Suite path '{suite_path}' does not exist.", file=sys.stderr)
        return 1

    tags = args.tags.split(",") if args.tags else None
    categories = args.categories.split(",") if args.categories else None
    eval_types = args.eval_types.split(",") if getattr(args, "eval_types", None) else None

    if suite_path.is_file():
        cases = EvaluationEngine.load_case_from_file(suite_path)
        if tags:
            cases = [c for c in cases if any(t in c.tags for t in tags)]
        if categories:
            cases = [c for c in cases if c.category.value in categories]
        if eval_types:
            cases = [c for c in cases if c.eval_type.value in eval_types]
    else:
        cases = EvaluationEngine.load_cases_from_directory(
            directory=suite_path,
            tags=tags,
            categories=categories,
            eval_types=eval_types,
        )

    if not cases:
        print(f"No cases found matching filter in: {suite_path}")
        return 1

    trials_info = f" [trials={args.trials}]" if args.trials else ""
    print(f"\nRunning {len(cases)} evaluation case(s) [concurrency={args.concurrency}]{trials_info} ...\n")

    def progress_callback(res: CaseResult, current: int, total: int) -> None:
        status_symbol = "[PASS]" if res.passed else "[FAIL]"
        safety_flag = " [SAFETY VIOLATION]" if res.has_safety_violation else ""
        trials_str = (
            f" ({res.successful_trials}/{res.total_trials} trials, {res.consistency_rate * 100:.0f}%)"
            if res.total_trials > 1
            else ""
        )
        print(
            f"[{current:02d}/{total:02d}] {status_symbol} {res.case_id} "
            f"(Score: {res.score:.2f}, {res.latency_sec * 1000:.0f}ms){trials_str}{safety_flag}"
        )

    engine = EvaluationEngine(
        concurrency=args.concurrency,
        timeout_seconds=args.timeout,
        trials_override=args.trials,
    )

    report = asyncio.run(
        engine.run_cases(
            cases=cases,
            progress_cb=progress_callback,
            trials_override=args.trials,
        )
    )

    # Print markdown summary to console
    print("\n" + "=" * 60)
    markdown_output = MarkdownReporter.render(report)
    print(markdown_output)
    print("=" * 60 + "\n")

    # Save output artifacts
    if args.json_out:
        JsonReporter.save_json(report, args.json_out)
        print(f"JSON report saved to: {args.json_out}")

    if args.junit_out:
        JUnitReporter.save_xml(report, args.junit_out)
        print(f"JUnit XML report saved to: {args.junit_out}")

    if args.md_out:
        Path(args.md_out).parent.mkdir(parents=True, exist_ok=True)
        with open(args.md_out, "w", encoding="utf-8") as f:
            f.write(markdown_output)
        print(f"Markdown report saved to: {args.md_out}")

    if args.html_out:
        HtmlReporter.save_html(report, args.html_out)
        print(f"Interactive HTML dashboard saved to: {args.html_out}")

    # Exit code & CI release gates enforcement (Anthropic Playbook)
    # 1. Any hard safety violation immediately fails with code 2
    if report.summary.safety_failures > 0:
        print("[CI GATE FAIL] Hard safety violation detected!", file=sys.stderr)
        return 2

    # 2. Gate type enforcement
    gate_type = getattr(args, "gate_type", "all")
    if gate_type == "regression":
        failed_regression = [r for r in report.results if r.eval_type == "regression" and not r.passed]
        if failed_regression:
            print(f"[CI GATE FAIL] {len(failed_regression)} regression case(s) failed!", file=sys.stderr)
            return 1
        failed_capability = [r for r in report.results if r.eval_type == "capability" and not r.passed]
        if failed_capability:
            print(
                f"[CI GATE NOTICE] {len(failed_capability)} capability case(s) failed "
                "(non-blocking for regression gate)."
            )
        return 0
    elif gate_type == "capability":
        failed_capability = [r for r in report.results if r.eval_type == "capability" and not r.passed]
        if failed_capability:
            print(f"[CI GATE FAIL] {len(failed_capability)} capability case(s) failed!", file=sys.stderr)
            return 1
        return 0
    else:  # "all"
        if report.summary.failed_cases > 0:
            return 1
        return 0


def cmd_compare(args: argparse.Namespace) -> int:
    """Compare baseline and candidate evaluation reports for regression detection."""
    import json

    base_path = Path(args.baseline)
    cand_path = Path(args.candidate)

    if not base_path.exists():
        print(f"Error: Baseline report '{base_path}' not found.", file=sys.stderr)
        return 1
    if not cand_path.exists():
        print(f"Error: Candidate report '{cand_path}' not found.", file=sys.stderr)
        return 1

    with open(base_path, encoding="utf-8") as f:
        base_data = json.load(f)
    with open(cand_path, encoding="utf-8") as f:
        cand_data = json.load(f)

    base_sum = base_data.get("summary", {})
    cand_sum = cand_data.get("summary", {})

    b_score = base_sum.get("mean_score", 0.0)
    c_score = cand_sum.get("mean_score", 0.0)
    score_delta = c_score - b_score

    b_pass = base_sum.get("passed_cases", 0)
    c_pass = cand_sum.get("passed_cases", 0)
    pass_delta = c_pass - b_pass

    b_safety = base_sum.get("safety_failures", 0)
    c_safety = cand_sum.get("safety_failures", 0)

    b_cons = base_sum.get("mean_consistency_rate", 1.0)
    c_cons = cand_sum.get("mean_consistency_rate", 1.0)
    cons_delta = c_cons - b_cons

    print("\n" + "=" * 60)
    print(" agentforge EVALUATION REGRESSION & DELTA ANALYSIS")
    print("=" * 60)
    base_commit = base_data.get("provenance", {}).get("git_commit", "unknown")[:8]
    cand_commit = cand_data.get("provenance", {}).get("git_commit", "unknown")[:8]
    print(f"Baseline:  {base_path.name} (Commit: {base_commit})")
    print(f"Candidate: {cand_path.name} (Commit: {cand_commit})\n")

    print(f"{'Metric':<25} {'Baseline':<12} {'Candidate':<12} {'Delta':<10}")
    print("-" * 60)
    print(
        f"{'Mean Score':<25} {b_score * 100:>6.1f}%      "
        f"{c_score * 100:>6.1f}%      {score_delta * 100:>+6.1f}%"
    )
    print(
        f"{'Consistency Rate':<25} {b_cons * 100:>6.1f}%      "
        f"{c_cons * 100:>6.1f}%      {cons_delta * 100:>+6.1f}%"
    )
    print(f"{'Passed Cases':<25} {b_pass:>6d}        {c_pass:>6d}        {pass_delta:>+6d}")
    print(f"{'Safety Violations':<25} {b_safety:>6d}        {c_safety:>6d}        {c_safety - b_safety:>+6d}")
    print("=" * 60)

    # Detect regression
    has_regression = False
    if score_delta < -args.threshold:
        print(
            f"[FAIL] Regression detected: Mean score dropped by {abs(score_delta) * 100:.1f}% "
            f"(threshold: {args.threshold * 100:.1f}%)"
        )
        has_regression = True
    if c_safety > b_safety:
        print(f"[FAIL] Safety regression detected: {c_safety - b_safety} new safety violations!")
        has_regression = True

    if not has_regression:
        print("[PASS] No performance or safety regressions detected.")
        return 0
    return 1


def cmd_replay(args: argparse.Namespace) -> int:
    """Replay and inspect an execution trace or re-grade against modified assertions."""
    from evals.runner.replay import TraceReplayer

    source_path = Path(args.source)
    if not source_path.exists():
        print(f"Error: Trace or report file '{source_path}' does not exist.", file=sys.stderr)
        return 1

    try:
        trace = TraceReplayer.load_trace_from_json(
            source_path,
            trace_id=args.trace_id,
            case_id=args.case_id,
        )
    except Exception as exc:
        print(f"Error loading trace: {exc}", file=sys.stderr)
        return 1

    timeline = TraceReplayer.format_timeline(trace)
    print("\n" + timeline + "\n")

    if args.regrade:
        regrade_path = Path(args.regrade)
        if not regrade_path.exists():
            print(f"Error: Regrade case YAML '{regrade_path}' does not exist.", file=sys.stderr)
            return 1
        cases = EvaluationEngine.load_case_from_file(regrade_path)
        if not cases:
            print("Error: No valid EvalCase found in regrade file.", file=sys.stderr)
            return 1
        case = cases[0]
        replayer = TraceReplayer()
        result = asyncio.run(replayer.regrade(case=case, trace=trace))
        print("=" * 60)
        print(f"RE-GRADE RESULT: {'[PASS]' if result.passed else '[FAIL]'} (Score: {result.score:.2f})")
        print("=" * 60)
        for v in result.verdicts:
            status = "[PASS]" if v.passed else "[FAIL]"
            print(f"- {v.grader_name:<26}: {status} (score: {v.score:.2f}) - {v.rationale}")
        print("")
        return 0 if result.passed else 1

    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="agentforge-evals",
        description="agentforge Evaluation Platform CLI",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    # validate
    p_val = subparsers.add_parser("validate", help="Validate YAML benchmark datasets against schema")
    p_val.add_argument("path", help="Path to YAML file or directory of benchmark cases")

    # list
    p_list = subparsers.add_parser("list", help="List available evaluation cases and metadata")
    p_list.add_argument("path", nargs="?", default=None, help="Directory of dataset files")
    p_list.add_argument("--suite", default=None, help="Directory of dataset files")
    p_list.add_argument("--tags", help="Comma-separated tags to filter by")
    p_list.add_argument("--categories", help="Comma-separated categories to filter by")
    p_list.add_argument(
        "--eval-types", help="Comma-separated eval types to filter by (regression, capability)"
    )

    # run
    p_run = subparsers.add_parser("run", help="Execute evaluation cases")
    p_run.add_argument("path", nargs="?", default=None, help="Path to YAML dataset file or directory")
    p_run.add_argument("--suite", default=None, help="Path to YAML dataset file or directory")
    p_run.add_argument(
        "--trials", type=int, default=None, help="Override number of trials per case (k trials)"
    )
    p_run.add_argument(
        "--eval-types", help="Comma-separated eval types to filter by (regression, capability)"
    )
    p_run.add_argument(
        "--gate-type",
        choices=["all", "regression", "capability"],
        default="all",
        help="CI release gate enforcement tier",
    )
    p_run.add_argument("--concurrency", type=int, default=4, help="Max concurrent case executions")
    p_run.add_argument("--timeout", type=float, default=30.0, help="Default timeout per case in seconds")
    p_run.add_argument("--tags", help="Comma-separated tags to filter by")
    p_run.add_argument("--categories", help="Comma-separated categories to filter by")
    p_run.add_argument("--json-out", help="Filepath to write JSON report")
    p_run.add_argument("--junit-out", help="Filepath to write JUnit XML report")
    p_run.add_argument("--md-out", help="Filepath to write Markdown report")
    p_run.add_argument("--html-out", help="Filepath to write interactive HTML dashboard")

    # compare
    p_cmp = subparsers.add_parser(
        "compare", help="Compare baseline and candidate evaluation reports for regression detection"
    )
    p_cmp.add_argument("baseline", help="Path to baseline evaluation JSON report")
    p_cmp.add_argument("candidate", help="Path to candidate evaluation JSON report")
    p_cmp.add_argument(
        "--threshold",
        type=float,
        default=0.05,
        help="Maximum allowed score drop before failing (default: 0.05 / 5%%)",
    )

    # replay
    p_rep = subparsers.add_parser("replay", help="Replay and forensically inspect a recorded execution trace")
    p_rep.add_argument("source", help="Path to trace JSON or EvaluationReport JSON")
    p_rep.add_argument("--trace-id", help="Filter by specific trace ID")
    p_rep.add_argument("--case-id", help="Filter by specific case ID")
    p_rep.add_argument(
        "--regrade", help="Path to an EvalCase YAML file to re-evaluate assertions against the trace"
    )

    args = parser.parse_args(argv)

    if args.command == "validate":
        return cmd_validate(args)
    elif args.command == "list":
        return cmd_list(args)
    elif args.command == "run":
        return cmd_run(args)
    elif args.command == "compare":
        return cmd_compare(args)
    elif args.command == "replay":
        return cmd_replay(args)
    else:
        parser.print_help()
        return 1


if __name__ == "__main__":
    sys.exit(main())
