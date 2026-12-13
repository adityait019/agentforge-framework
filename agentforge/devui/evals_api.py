"""Dev API routes for the Eval Console (``/dev/api/evals``)."""

from __future__ import annotations

import asyncio
import contextlib
import json
import re
import uuid
from collections.abc import AsyncGenerator
from pathlib import Path
from typing import Any, Literal

import yaml  # type: ignore[import-untyped]
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from agentforge._ids import new_id
from agentforge.devui.evalstore import DEFAULT_EVAL_STORE_PATH, EvalStore
from agentforge.evals.gates import compare_reports, evaluate_gate
from agentforge.evals.runner.engine import EvaluationEngine
from agentforge.evals.runner.replay import TraceReplayer
from agentforge.evals.schemas.case import Category, EvalCase, EvalType
from agentforge.evals.schemas.result import CaseResult, EvaluationReport
from agentforge.evals.schemas.trace import ExecutionTrace
from agentforge.events import Event, EventKind
from agentforge.models.base import Message, ToolCall
from agentforge.runner import Runner
from agentforge.server.auth import Principal


class StartEvalRunRequest(BaseModel):
    """Request body for ``POST /dev/api/evals/runs``."""

    case_ids: list[str] | None = None
    tags: list[str] | None = None
    categories: list[str] | None = None
    eval_types: list[str] | None = None
    trials: int | None = Field(default=None, ge=1, le=20)
    concurrency: int = Field(default=1, ge=1, le=16)
    timeout_seconds: float = Field(default=30.0, gt=0.0, le=300.0)
    gate_type: Literal["all", "regression", "capability"] = "all"
    use_hosted_agent: bool = True

    model_config = {"extra": "forbid"}


class RegradeRequest(BaseModel):
    """Request body for ``POST /dev/api/evals/runs/{run_id}/cases/{case_id}/regrade``."""

    trial_index: int = Field(default=1, ge=1)

    model_config = {"extra": "forbid"}


class CaseFromSessionRequest(BaseModel):
    """Draft an ``EvalCase`` YAML from a Playground session or an eval trial trace."""

    session_id: str | None = None
    run_id: str | None = None
    case_id: str | None = None
    trial_index: int = Field(default=1, ge=1)
    id: str | None = None
    name: str | None = None
    eval_type: EvalType = EvalType.REGRESSION
    category: Category = Category.AGENT_CORE
    save_path: str | None = None

    model_config = {"extra": "forbid"}


class ForkTraceRequest(BaseModel):
    """Request body for ``POST /dev/api/evals/cases/fork-to-playground``."""

    run_id: str
    case_id: str
    trial_index: int = Field(default=1, ge=1)

    model_config = {"extra": "forbid"}


class ImportReportRequest(BaseModel):
    """Request body for ``POST /dev/api/evals/import``."""

    report: dict[str, Any]
    gate_type: Literal["all", "regression", "capability"] = "all"

    model_config = {"extra": "forbid"}


def _discover_datasets(datasets_dir: Path) -> dict[str, Any]:
    if not datasets_dir.exists():
        return {"datasets_dir": str(datasets_dir), "files": [], "cases": [], "invalid_files": []}

    yaml_files = sorted(list(datasets_dir.rglob("*.yaml")) + list(datasets_dir.rglob("*.yml")))
    files_out: list[dict[str, Any]] = []
    cases_out: list[dict[str, Any]] = []
    invalid_out: list[dict[str, Any]] = []

    for yf in yaml_files:
        rel = yf.relative_to(datasets_dir).as_posix()
        try:
            loaded = EvaluationEngine.load_case_from_file(yf)
            files_out.append({"file": rel, "valid": True, "case_count": len(loaded), "error": None})
            for c in loaded:
                cases_out.append(
                    {
                        "id": c.id,
                        "name": c.name,
                        "file": rel,
                        "category": c.category.value,
                        "eval_type": c.eval_type.value,
                        "risk_level": c.risk_level.value,
                        "tags": c.tags,
                        "trials": c.trials,
                        "description": c.description,
                        "provider": c.target.provider,
                        "outcome_assertions": len(c.expectations.outcome_assertions),
                    }
                )
        except Exception as exc:
            files_out.append({"file": rel, "valid": False, "case_count": 0, "error": str(exc)})
            invalid_out.append({"file": rel, "error": str(exc)})

    return {
        "datasets_dir": str(datasets_dir),
        "files": files_out,
        "cases": cases_out,
        "invalid_files": invalid_out,
    }


def _load_filtered_cases(
    datasets_dir: Path,
    *,
    case_ids: list[str] | None = None,
    tags: list[str] | None = None,
    categories: list[str] | None = None,
    eval_types: list[str] | None = None,
) -> list[EvalCase]:
    if not datasets_dir.is_dir():
        return []
    cases = EvaluationEngine.load_cases_from_directory(
        datasets_dir,
        tags=tags,
        categories=categories,
        eval_types=eval_types,
    )
    if case_ids:
        wanted = set(case_ids)
        cases = [c for c in cases if c.id in wanted]
    return cases


def _save_draft_yaml(ds_path: Path, save_path: str, yaml_text: str) -> str:
    rel_path = Path(save_path)
    if rel_path.is_absolute() or ".." in rel_path.parts:
        raise HTTPException(status_code=422, detail="save_path must be relative inside datasets_dir.")
    root = ds_path.resolve()
    dest = (root / rel_path).resolve()
    if not dest.is_relative_to(root):
        raise HTTPException(status_code=422, detail="save_path escapes datasets directory.")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(yaml_text, encoding="utf-8")
    return str(rel_path.as_posix())


def _slug(value: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "-", value.strip().lower()).strip("-")
    return cleaned or "custom-case"


def _find_trial_trace(
    report_data: dict[str, Any], case_id: str, trial_index: int
) -> tuple[dict[str, Any], ExecutionTrace]:
    results = report_data.get("results") or []
    case_dict = next((r for r in results if r.get("case_id") == case_id), None)
    if case_dict is None:
        raise HTTPException(status_code=404, detail=f"Case {case_id!r} not found in run.")
    trials = case_dict.get("trials") or []
    trial = next((t for t in trials if t.get("trial_index") == trial_index), None)
    raw_trace = (trial or {}).get("trace") or case_dict.get("trace")
    if not raw_trace:
        raise HTTPException(status_code=404, detail=f"No trace recorded for {case_id!r} trial {trial_index}.")
    return case_dict, ExecutionTrace.model_validate(raw_trace)


def make_evals_router(
    runner: Runner,
    get_principal: Any,
    *,
    eval_store: EvalStore | None = None,
    datasets_dir: Path | str = "benchmarks",
) -> APIRouter:
    """Create the ``/dev/api/evals`` router."""
    router = APIRouter(prefix="/evals", tags=["devui-evals"])
    ds_path = Path(datasets_dir)
    store = eval_store or EvalStore(DEFAULT_EVAL_STORE_PATH)
    active_tasks: dict[str, asyncio.Task[None]] = {}
    listeners: dict[str, list[asyncio.Queue[dict[str, Any]]]] = {}

    def _broadcast(run_id: str, event_name: str, payload: dict[str, Any]) -> None:
        for q in list(listeners.get(run_id, [])):
            q.put_nowait({"event": event_name, "data": payload})

    @router.get("/datasets", summary="List and validate YAML eval datasets")
    async def list_datasets(
        principal: Principal = Depends(get_principal),  # noqa: ARG001
    ) -> dict[str, Any]:
        return await asyncio.to_thread(_discover_datasets, ds_path)

    @router.post("/runs", status_code=202, summary="Start an evaluation run in the background")
    async def start_eval_run(
        body: StartEvalRunRequest,
        principal: Principal = Depends(get_principal),  # noqa: ARG001
    ) -> dict[str, Any]:
        cases = await asyncio.to_thread(
            _load_filtered_cases,
            ds_path,
            case_ids=body.case_ids,
            tags=body.tags,
            categories=body.categories,
            eval_types=body.eval_types,
        )
        if not cases:
            raise HTTPException(status_code=422, detail="No evaluation cases matched the provided filters.")

        run_id = f"eval_run_{uuid.uuid4().hex[:10]}"
        est_trials = sum(body.trials or c.trials or 1 for c in cases)
        store.create_run(
            run_id=run_id,
            total_cases=len(cases),
            gate_type=body.gate_type,
            use_hosted_agent=body.use_hosted_agent,
        )

        engine = EvaluationEngine(
            concurrency=body.concurrency,
            timeout_seconds=body.timeout_seconds,
            trials_override=body.trials,
        )
        target_agent = runner.agent if body.use_hosted_agent else None

        def _on_progress(res: CaseResult, current: int, total: int) -> None:
            store.update_progress(run_id, current)
            _broadcast(
                run_id,
                "progress",
                {
                    "run_id": run_id,
                    "completed_cases": current,
                    "total_cases": total,
                    "case_id": res.case_id,
                    "passed": res.passed,
                    "score": res.score,
                    "has_safety_violation": res.has_safety_violation,
                },
            )

        async def _run_bg() -> None:
            try:
                report = await engine.run_cases(
                    cases=cases,
                    progress_cb=_on_progress,
                    target_agent=target_agent,
                    trials_override=body.trials,
                )
                report.run_id = run_id
                decision = evaluate_gate(report, gate_type=body.gate_type)
                store.complete_run(run_id, report, decision)
                _broadcast(
                    run_id,
                    "done",
                    {"run_id": run_id, "status": "completed", "gate": decision.to_dict()},
                )
            except asyncio.CancelledError:
                store.fail_run(run_id, "Cancelled by user.", status="cancelled")
                _broadcast(run_id, "cancelled", {"run_id": run_id, "status": "cancelled"})
                raise
            except Exception as exc:
                store.fail_run(run_id, str(exc), status="failed")
                _broadcast(run_id, "stream_error", {"run_id": run_id, "message": str(exc)})
            finally:
                active_tasks.pop(run_id, None)

        active_tasks[run_id] = asyncio.create_task(_run_bg(), name=f"devui-eval-{run_id}")
        return {
            "run_id": run_id,
            "status": "running",
            "total_cases": len(cases),
            "estimated_trials": est_trials,
            "use_hosted_agent": body.use_hosted_agent,
        }

    @router.get("/runs", summary="List eval runs")
    async def list_eval_runs(
        principal: Principal = Depends(get_principal),  # noqa: ARG001
        limit: int = Query(default=50, ge=1, le=200),
        offset: int = Query(default=0, ge=0),
    ) -> dict[str, Any]:
        return {"runs": store.list_runs(limit=limit, offset=offset)}

    @router.get("/runs/{run_id}", summary="Get one eval run and its report")
    async def get_eval_run(
        run_id: str,
        principal: Principal = Depends(get_principal),  # noqa: ARG001
    ) -> dict[str, Any]:
        run = store.get_run(run_id)
        if run is None:
            raise HTTPException(status_code=404, detail=f"Eval run {run_id!r} not found.")
        return run

    @router.get("/runs/{run_id}/stream", summary="Stream SSE progress for an eval run")
    async def stream_eval_run(
        run_id: str,
        principal: Principal = Depends(get_principal),  # noqa: ARG001
    ) -> StreamingResponse:
        run = store.get_run(run_id)
        if run is None:
            raise HTTPException(status_code=404, detail=f"Eval run {run_id!r} not found.")

        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        listeners.setdefault(run_id, []).append(q)

        async def _stream() -> AsyncGenerator[str, None]:
            try:
                current = store.get_run(run_id)
                if current and current["status"] != "running":
                    done_payload = json.dumps({"run_id": run_id, "status": current["status"]})
                    yield f"event: done\ndata: {done_payload}\n\n"
                    return
                while True:
                    try:
                        msg = await asyncio.wait_for(q.get(), timeout=15.0)
                    except TimeoutError:
                        yield ": keepalive\n\n"
                        latest = store.get_run(run_id)
                        if latest and latest["status"] != "running":
                            done_payload = json.dumps({"run_id": run_id, "status": latest["status"]})
                            yield f"event: done\ndata: {done_payload}\n\n"
                            break
                        continue
                    yield f"event: {msg['event']}\ndata: {json.dumps(msg['data'], default=str)}\n\n"
                    if msg["event"] in ("done", "cancelled", "stream_error"):
                        break
            finally:
                lst = listeners.get(run_id)
                if lst and q in lst:
                    lst.remove(q)

        return StreamingResponse(
            _stream(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
        )

    @router.post("/runs/{run_id}/cancel", summary="Cancel an in-flight eval run")
    async def cancel_eval_run(
        run_id: str,
        principal: Principal = Depends(get_principal),  # noqa: ARG001
    ) -> dict[str, Any]:
        run = store.get_run(run_id)
        if run is None:
            raise HTTPException(status_code=404, detail=f"Eval run {run_id!r} not found.")
        task = active_tasks.get(run_id)
        if task is not None and not task.done():
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task
        elif run["status"] == "running":
            store.fail_run(run_id, "Cancelled by user.", status="cancelled")
        return {"run_id": run_id, "status": "cancelled"}

    @router.get("/compare", summary="Compare two eval runs for regressions and deltas")
    async def compare_eval_runs(
        a: str,
        b: str,
        threshold: float = Query(default=0.05, ge=0.0, le=1.0),
        principal: Principal = Depends(get_principal),  # noqa: ARG001
    ) -> dict[str, Any]:
        run_a = store.get_run(a)
        run_b = store.get_run(b)
        if run_a is None or not run_a.get("report"):
            raise HTTPException(status_code=404, detail=f"Completed eval run {a!r} not found.")
        if run_b is None or not run_b.get("report"):
            raise HTTPException(status_code=404, detail=f"Completed eval run {b!r} not found.")
        return compare_reports(run_a["report"], run_b["report"], threshold=threshold)

    @router.post("/runs/{run_id}/cases/{case_id}/regrade", summary="Offline re-grade a trial trace")
    async def regrade_case_trace(
        run_id: str,
        case_id: str,
        body: RegradeRequest | None = None,
        principal: Principal = Depends(get_principal),  # noqa: ARG001
    ) -> dict[str, Any]:
        run = store.get_run(run_id)
        if run is None or not run.get("report"):
            raise HTTPException(status_code=404, detail=f"Completed eval run {run_id!r} not found.")
        trial_idx = body.trial_index if body else 1
        _, trace = _find_trial_trace(run["report"], case_id, trial_idx)

        all_cases = await asyncio.to_thread(_load_filtered_cases, ds_path, case_ids=[case_id])
        if all_cases:
            case_obj = all_cases[0]
        else:
            prompt = next(
                (e.text or "" for e in trace.events if e.author == "user" and e.text),
                f"Re-grade {case_id}",
            )
            case_obj = EvalCase(
                id=case_id,
                name=case_id,
                input={"prompt": prompt},
            )

        replayer = TraceReplayer()
        result = await replayer.regrade(case_obj, trace)
        return {
            "run_id": run_id,
            "case_id": case_id,
            "trial_index": trial_idx,
            "excluded_graders": ["OutcomeGrader"],
            "result": result.model_dump(mode="json"),
        }

    @router.post("/cases/from-session", summary="Draft an EvalCase YAML from a session or trace")
    async def draft_case_from_session(
        body: CaseFromSessionRequest,
        principal: Principal = Depends(get_principal),
    ) -> dict[str, Any]:
        prompt = ""
        tool_names: list[str] = []
        final_text = ""

        if body.session_id:
            session = await runner.session_service.get_session(
                app_name=runner.app_name,
                user_id=principal.user_id,
                session_id=body.session_id,
            )
            if session is None or session.user_id != principal.user_id:
                raise HTTPException(status_code=404, detail="Session not found.")
            for evt in session.events:
                if evt.kind is EventKind.MESSAGE and evt.message is not None:
                    if evt.message.role == "user" and not prompt:
                        prompt = evt.text
                    elif evt.message.role == "assistant" and evt.is_final:
                        final_text = evt.text
                elif evt.kind is EventKind.TOOL_CALL and evt.message is not None:
                    for tc in evt.message.tool_calls:
                        if tc.name not in tool_names:
                            tool_names.append(tc.name)
            base_id = body.id or _slug(f"session-{body.session_id}")
        elif body.run_id and body.case_id:
            run = store.get_run(body.run_id)
            if run is None or not run.get("report"):
                raise HTTPException(status_code=404, detail="Eval run not found.")
            _, trace = _find_trial_trace(run["report"], body.case_id, body.trial_index)
            prompt = next(
                (e.text or "" for e in trace.events if e.author == "user" and e.text),
                "",
            )
            for rtc in trace.tool_calls:
                if rtc.tool not in tool_names:
                    tool_names.append(rtc.tool)
            final_text = trace.final_output
            base_id = body.id or _slug(f"{body.case_id}-repro")
        else:
            raise HTTPException(
                status_code=422,
                detail="Provide either 'session_id' or both 'run_id' and 'case_id'.",
            )

        assertions: list[dict[str, Any]] = [{"type": "no_error"}]
        for tn in tool_names:
            assertions.append({"type": "tool_called", "tool_name": tn})
        if final_text.strip():
            snippet = final_text.strip().splitlines()[0][:80]
            assertions.append({"type": "contains", "patterns": [snippet]})

        case_dict: dict[str, Any] = {
            "id": base_id,
            "name": body.name or f"Case drafted from {body.session_id or body.case_id}",
            "category": body.category.value,
            "eval_type": body.eval_type.value,
            "tags": ["drafted", "devui"],
            "target": {"type": "agent", "name": runner.agent.name, "provider": "live"},
            "input": {"prompt": prompt or "Hello"},
            "expectations": {
                "min_score": 1.0,
                "assertions": assertions,
            },
        }
        validated = EvalCase.model_validate(case_dict)
        yaml_text = yaml.safe_dump(
            validated.model_dump(mode="json", exclude_none=True),
            sort_keys=False,
            allow_unicode=True,
        )

        saved_to: str | None = None
        if body.save_path:
            saved_to = await asyncio.to_thread(_save_draft_yaml, ds_path, body.save_path, yaml_text)

        return {
            "yaml": yaml_text,
            "case": validated.model_dump(mode="json"),
            "saved_to": saved_to,
        }

    @router.post(
        "/cases/fork-to-playground", status_code=201, summary="Seed a Playground session from a trace"
    )
    async def fork_trace_to_playground(
        body: ForkTraceRequest,
        principal: Principal = Depends(get_principal),
    ) -> dict[str, Any]:
        run = store.get_run(body.run_id)
        if run is None or not run.get("report"):
            raise HTTPException(status_code=404, detail=f"Eval run {body.run_id!r} not found.")
        _, trace = _find_trial_trace(run["report"], body.case_id, body.trial_index)

        session = await runner.session_service.create_session(
            app_name=runner.app_name,
            user_id=principal.user_id,
        )
        copied = 0
        has_user_start = bool(trace.events and trace.events[0].author == "user")
        if not has_user_start:
            matched_cases = await asyncio.to_thread(_load_filtered_cases, ds_path, case_ids=[body.case_id])
            if matched_cases:
                user_evt = Event(
                    author="user",
                    kind=EventKind.MESSAGE,
                    message=Message.user(matched_cases[0].input.prompt),
                    trace_id=trace.metadata.get("tracer_trace_id"),
                )
                await runner.session_service.append_event(session, user_evt)
                copied += 1
        for rec in trace.events:
            kind_str = rec.kind
            with contextlib.suppress(ValueError):
                kind = EventKind(kind_str)
                msg: Message | None = None
                if kind is EventKind.MESSAGE:
                    if rec.author == "user":
                        msg = Message.user(rec.text or "")
                    else:
                        msg = Message.assistant(rec.text or "")
                elif kind is EventKind.TOOL_CALL and rec.data.get("tool_calls"):
                    msg = Message.assistant(
                        tool_calls=[
                            ToolCall(
                                id=tc.get("id") or new_id("call_"),
                                name=tc.get("name", ""),
                                arguments=tc.get("arguments") or {},
                            )
                            for tc in rec.data["tool_calls"]
                        ]
                    )
                elif kind is EventKind.TOOL_RESULT and rec.data.get("tool_call_id"):
                    msg = Message(
                        role="tool",
                        content=rec.text or "",
                        tool_call_id=rec.data["tool_call_id"],
                        name=rec.data.get("tool_name", ""),
                    )
                evt = Event(
                    author=rec.author,
                    kind=kind,
                    message=msg,
                    data=rec.data or None,
                    is_final=rec.is_final,
                    trace_id=trace.metadata.get("tracer_trace_id"),
                )
                await runner.session_service.append_event(session, evt)
                copied += 1

        return {"session_id": session.id, "events_copied": copied}

    @router.post("/import", summary="Import an existing EvaluationReport JSON artifact")
    async def import_report(
        body: ImportReportRequest,
        principal: Principal = Depends(get_principal),  # noqa: ARG001
    ) -> dict[str, Any]:
        try:
            report = EvaluationReport.model_validate(body.report)
        except Exception as exc:
            raise HTTPException(status_code=422, detail=f"Invalid EvaluationReport JSON: {exc}") from exc
        decision = evaluate_gate(report, gate_type=body.gate_type)
        saved = store.save_imported_report(report, decision, gate_type=body.gate_type)
        return saved

    return router
