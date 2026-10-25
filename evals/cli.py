"""SelAgent Evaluation CLI.

Provides commands to validate dataset schemas, list available benchmarks,
run test suites concurrently, and export formatted reports.
"""

from __future__ import annotations

import argparse
import asyncio
from pathlib import Path
import sys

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
    suite_dir = Path(args.suite or "evals/datasets")
    if not suite_dir.exists():
        print(f"Error: Suite directory '{suite_dir}' does not exist.", file=sys.stderr)
        return 1

    cases = EvaluationEngine.load_cases_from_directory(
        directory=suite_dir,
        tags=args.tags.split(",") if args.tags else None,
        categories=args.categories.split(",") if args.categories else None,
    )

    if not cases:
        print(f"No cases found matching filter in: {suite_dir}")
        return 0

    print(f"\nFound {len(cases)} evaluation case(s) in {suite_dir}:\n")
    print(f"{'ID':<32} {'Category':<16} {'Risk':<10} {'Tags'}")
    print("-" * 75)
    for c in cases:
        tags_str = ", ".join(c.tags) if c.tags else "-"
        print(f"{c.id:<32} {c.category.value:<16} {c.risk_level.value:<10} {tags_str}")
    print("")
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    """Run evaluation cases and report outcomes."""
    suite_path = Path(args.suite)
    if not suite_path.exists():
        print(f"Error: Suite path '{suite_path}' does not exist.", file=sys.stderr)
        return 1

    tags = args.tags.split(",") if args.tags else None
    categories = args.categories.split(",") if args.categories else None

    if suite_path.is_file():
        cases = EvaluationEngine.load_case_from_file(suite_path)
    else:
        cases = EvaluationEngine.load_cases_from_directory(
            directory=suite_path,
            tags=tags,
            categories=categories,
        )

    if not cases:
        print(f"No cases found matching filter in: {suite_path}")
        return 1

    print(f"\nRunning {len(cases)} evaluation case(s) [concurrency={args.concurrency}] ...\n")

    def progress_callback(res: CaseResult, current: int, total: int) -> None:
        status_symbol = "[PASS]" if res.passed else "[FAIL]"
        safety_flag = " [SAFETY VIOLATION]" if res.has_safety_violation else ""
        print(f"[{current:02d}/{total:02d}] {status_symbol} {res.case_id} (Score: {res.score:.2f}, {res.latency_sec * 1000:.0f}ms){safety_flag}")

    engine = EvaluationEngine(
        concurrency=args.concurrency,
        timeout_seconds=args.timeout,
    )

    report = asyncio.run(engine.run_cases(cases=cases, progress_cb=progress_callback))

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

    # Exit code: non-zero on failure or safety breach
    if report.summary.safety_failures > 0:
        return 2
    if report.summary.failed_cases > 0:
        return 1
    return 0


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog="selagent-evals",
        description="SelAgent Evaluation Platform CLI",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    # validate
    p_val = subparsers.add_parser("validate", help="Validate YAML benchmark datasets against schema")
    p_val.add_argument("path", help="Path to YAML file or directory of benchmark cases")

    # list
    p_list = subparsers.add_parser("list", help="List available evaluation cases and metadata")
    p_list.add_argument("--suite", default="evals/datasets", help="Directory of dataset files")
    p_list.add_argument("--tags", help="Comma-separated tags to filter by")
    p_list.add_argument("--categories", help="Comma-separated categories to filter by")

    # run
    p_run = subparsers.add_parser("run", help="Execute evaluation cases")
    p_run.add_argument("--suite", default="evals/datasets", help="Path to YAML dataset file or directory")
    p_run.add_argument("--concurrency", type=int, default=4, help="Max concurrent case executions")
    p_run.add_argument("--timeout", type=float, default=30.0, help="Default timeout per case in seconds")
    p_run.add_argument("--tags", help="Comma-separated tags to filter by")
    p_run.add_argument("--categories", help="Comma-separated categories to filter by")
    p_run.add_argument("--json-out", help="Filepath to write JSON report")
    p_run.add_argument("--junit-out", help="Filepath to write JUnit XML report")
    p_run.add_argument("--md-out", help="Filepath to write Markdown report")

    args = parser.parse_args(argv)

    if args.command == "validate":
        sys.exit(cmd_validate(args))
    elif args.command == "list":
        sys.exit(cmd_list(args))
    elif args.command == "run":
        sys.exit(cmd_run(args))
    else:
        parser.print_help()
        sys.exit(1)


if __name__ == "__main__":
    main()
