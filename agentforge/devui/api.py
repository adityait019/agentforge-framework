"""Dev-only FastAPI router (``/dev/api``) for introspection, traces, and session forking."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from agentforge.agents.base import BaseAgent
from agentforge.agents.llm_agent import Agent
from agentforge.agents.sub import AgentTool
from agentforge.agents.workflow import LoopAgent, ParallelAgent, RouterAgent, SequentialAgent
from agentforge.devui.evals_api import make_evals_router
from agentforge.devui.evalstore import EvalStore
from agentforge.devui.fork import fork_session, valid_fork_points
from agentforge.models.base import BaseLlm
from agentforge.models.config import LlmConfig
from agentforge.runner import Runner
from agentforge.server.auth import Principal
from agentforge.server.models import event_to_out
from agentforge.tracing.semantic import (
    GEN_AI_USAGE_COMPLETION_TOKENS,
    GEN_AI_USAGE_COST_USD,
    GEN_AI_USAGE_PROMPT_TOKENS,
    GEN_AI_USAGE_TOTAL_TOKENS,
    agentforge_SESSION_ID,
    agentforge_TOOL_NAME,
)
from agentforge.tracing.store import SpanStore, StoreSpanExporter
from agentforge.tracing.tracer import get_tracer

# ---- request / response models ----------------------------------------------------------------


class ForkRequest(BaseModel):
    """Body for ``POST /dev/api/sessions/{session_id}/fork``."""

    before_index: int | None = None
    state_mode: Literal["copy_current", "empty"] | None = None
    state: dict[str, Any] | None = None
    session_id: str | None = None

    model_config = {"extra": "forbid"}


class ForkResponse(BaseModel):
    """Response from ``POST /dev/api/sessions/{session_id}/fork``."""

    session_id: str
    source_session_id: str
    before_index: int
    copied_events: int
    state_mode: str
    state_warning: str | None = None
    valid_fork_points: list[int] = Field(default_factory=list)


# ---- introspection helpers --------------------------------------------------------------------


def _describe_model(model_spec: LlmConfig | BaseLlm | Any) -> dict[str, Any] | None:
    if model_spec is None:
        return None
    if isinstance(model_spec, LlmConfig):
        return {
            "type": "LlmConfig",
            "model": model_spec.model,
            "temperature": model_spec.temperature,
            "max_tokens": model_spec.max_tokens,
        }
    if isinstance(model_spec, BaseLlm):
        return {
            "type": type(model_spec).__name__,
            "model": getattr(model_spec, "model", type(model_spec).__name__),
        }
    return {"type": type(model_spec).__name__, "model": str(model_spec)}


def _callable_name(obj: Any) -> str | None:
    if obj is None:
        return None
    return getattr(obj, "__name__", type(obj).__name__)


def introspect_agent(agent: BaseAgent) -> dict[str, Any]:
    """Build a JSON-serialisable introspection summary of an agent or workflow."""
    info: dict[str, Any] = {
        "name": agent.name,
        "description": agent.description,
        "agent_type": type(agent).__name__,
    }

    if isinstance(agent, Agent):
        instruction = agent.instruction if isinstance(agent.instruction, str) else "<dynamic callable>"
        tools_info: list[dict[str, Any]] = []
        sub_agents_info: list[dict[str, Any]] = []

        for t in agent.tools:
            spec = t.spec()
            is_sub = isinstance(t, AgentTool)
            entry: dict[str, Any] = {
                "name": t.name,
                "description": spec.description,
                "parameters": spec.parameters,
                "requires_human_approval": t.requires_human_approval,
                "is_async": bool(getattr(t, "is_async", False)),
                "is_sub_agent": is_sub,
            }
            tools_info.append(entry)
            if isinstance(t, AgentTool):
                sub_agents_info.append(
                    {
                        "tool_name": t.name,
                        "shared_state": t.shared_state,
                        "agent": introspect_agent(t.agent),
                    }
                )

        skills_info: list[dict[str, Any]] = []
        if agent.skills is not None:
            for sk in agent.skills:
                skills_info.append(
                    {
                        "name": sk.name,
                        "description": sk.description,
                        "version": sk.version,
                        "digest": sk.digest,
                    }
                )

        info.update(
            {
                "model": _describe_model(agent._model_spec),
                "instruction": instruction,
                "max_steps": agent.max_steps,
                "tool_timeout_sec": agent.tool_timeout_sec,
                "tools": tools_info,
                "sub_agents": sub_agents_info,
                "skills": skills_info,
                "memory": {
                    "enabled": agent.memory is not None,
                    "auto_recall": agent.auto_recall,
                    "min_score": agent.memory_min_score,
                },
                "hitl": {
                    "has_approval_handler": agent.approval_handler is not None,
                    "approval_handler": _callable_name(agent.approval_handler),
                    "has_input_handler": agent.input_handler is not None,
                    "input_handler": _callable_name(agent.input_handler),
                    "has_approval_policy": agent.gate.approval_policy is not None,
                },
            }
        )
    elif isinstance(agent, SequentialAgent):
        info["workflow"] = {
            "shape": "sequential",
            "fail_fast": agent._fail_fast,
            "agents": [introspect_agent(a) for a in agent._agents],
        }
    elif isinstance(agent, ParallelAgent):
        info["workflow"] = {
            "shape": "parallel",
            "fail_fast": agent._fail_fast,
            "agents": [introspect_agent(a) for a in agent._agents],
        }
    elif isinstance(agent, LoopAgent):
        info["workflow"] = {
            "shape": "loop",
            "max_iterations": agent._max_iter,
            "agents": [introspect_agent(agent._agent)],
        }
    elif isinstance(agent, RouterAgent):
        info["model"] = _describe_model(agent._model_spec)
        info["workflow"] = {
            "shape": "router",
            "default_agent": agent._default.name if agent._default is not None else None,
            "agents": [introspect_agent(a) for a in agent._agents.values()],
        }

    if agent.spec is not None:
        try:
            info["agent_card"] = agent.agent_card()
        except Exception:
            info["agent_card"] = None
    else:
        info["agent_card"] = None

    return info


# ---- trace helpers ----------------------------------------------------------------------------


def _resolve_span_store(explicit: SpanStore | None) -> SpanStore:
    if explicit is not None:
        return explicit
    for exp in get_tracer().exporters:
        if isinstance(exp, StoreSpanExporter):
            return exp.store
    raise HTTPException(
        status_code=503,
        detail="SpanStore is not configured. Enable it with install_span_store() or 'agentforge dev'.",
    )


def _summarize_spans(trace_id: str, spans: list[dict[str, Any]]) -> dict[str, Any]:
    span_ids = {s["span_id"] for s in spans}
    roots = [s for s in spans if not s.get("parent_span_id") or s["parent_span_id"] not in span_ids]
    error_count = sum(1 for s in spans if s.get("status") == "error")

    prompt_tokens = 0
    completion_tokens = 0
    total_tokens = 0
    cost_usd: float | None = None
    session_id: str | None = None
    tool_calls: list[dict[str, Any]] = []

    for s in spans:
        attrs = s.get("attributes") or {}
        if session_id is None and attrs.get(agentforge_SESSION_ID):
            session_id = str(attrs[agentforge_SESSION_ID])
        if s.get("kind") == "llm":
            prompt_tokens += int(attrs.get(GEN_AI_USAGE_PROMPT_TOKENS) or 0)
            completion_tokens += int(attrs.get(GEN_AI_USAGE_COMPLETION_TOKENS) or 0)
            total_tokens += int(attrs.get(GEN_AI_USAGE_TOTAL_TOKENS) or 0)
            c = attrs.get(GEN_AI_USAGE_COST_USD)
            if c is not None:
                cost_usd = round((cost_usd or 0.0) + float(c), 8)
        elif s.get("kind") == "tool":
            tool_calls.append(
                {
                    "span_id": s["span_id"],
                    "name": attrs.get(agentforge_TOOL_NAME) or s["name"],
                    "status": s.get("status"),
                    "duration_ms": s.get("duration_ms"),
                }
            )

    # Trace duration: root span if single root, else wall-clock span of start_time..end_time
    duration_ms = 0.0
    if roots and roots[0].get("duration_ms") is not None:
        duration_ms = round(float(roots[0]["duration_ms"]), 2)
    else:
        starts = [datetime.fromisoformat(s["start_time"]).timestamp() for s in spans if s.get("start_time")]
        ends = [datetime.fromisoformat(s["end_time"]).timestamp() for s in spans if s.get("end_time")]
        if starts and ends:
            duration_ms = round(max(0.0, (max(ends) - min(starts)) * 1000.0), 2)

    return {
        "trace_id": trace_id,
        "session_id": session_id,
        "root_name": roots[0]["name"] if roots else spans[0]["name"],
        "root_span_ids": [r["span_id"] for r in roots],
        "span_count": len(spans),
        "error_count": error_count,
        "status": "error" if error_count else "ok",
        "duration_ms": duration_ms,
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "total_tokens": total_tokens,
        "cost_usd": cost_usd,
        "tool_calls": tool_calls,
    }


def _compare_traces(
    trace_a: str,
    spans_a: list[dict[str, Any]],
    trace_b: str,
    spans_b: list[dict[str, Any]],
) -> dict[str, Any]:
    sum_a = _summarize_spans(trace_a, spans_a)
    sum_b = _summarize_spans(trace_b, spans_b)

    tools_a = [t["name"] for t in sum_a["tool_calls"]]
    tools_b = [t["name"] for t in sum_b["tool_calls"]]
    max_len = max(len(tools_a), len(tools_b))
    tool_steps = []
    for idx in range(max_len):
        ta = sum_a["tool_calls"][idx] if idx < len(sum_a["tool_calls"]) else None
        tb = sum_b["tool_calls"][idx] if idx < len(sum_b["tool_calls"]) else None
        same_name = (ta["name"] if ta else None) == (tb["name"] if tb else None)
        tool_steps.append({"step": idx, "a": ta, "b": tb, "matched": same_name})

    cost_delta: float | None = None
    if sum_a["cost_usd"] is not None or sum_b["cost_usd"] is not None:
        cost_delta = round(float(sum_b["cost_usd"] or 0.0) - float(sum_a["cost_usd"] or 0.0), 8)

    return {
        "a": sum_a,
        "b": sum_b,
        "deltas": {
            "span_count": sum_b["span_count"] - sum_a["span_count"],
            "error_count": sum_b["error_count"] - sum_a["error_count"],
            "duration_ms": round(sum_b["duration_ms"] - sum_a["duration_ms"], 2),
            "prompt_tokens": sum_b["prompt_tokens"] - sum_a["prompt_tokens"],
            "completion_tokens": sum_b["completion_tokens"] - sum_a["completion_tokens"],
            "total_tokens": sum_b["total_tokens"] - sum_a["total_tokens"],
            "cost_usd": cost_delta,
            "tool_sequence_identical": tools_a == tools_b,
        },
        "tool_sequence_diff": tool_steps,
    }


# ---- router factory ---------------------------------------------------------------------------


def make_dev_router(
    runner: Runner,
    get_principal: Any,
    *,
    span_store: SpanStore | None = None,
    eval_store: EvalStore | None = None,
    datasets_dir: Path | str = "evals/datasets",
    runtime_meta: dict[str, Any] | None = None,
) -> APIRouter:
    """Create the ``/dev/api`` router for developer console endpoints."""
    router = APIRouter(prefix="/dev/api", tags=["devui"])
    router.include_router(
        make_evals_router(
            runner,
            get_principal,
            eval_store=eval_store,
            datasets_dir=datasets_dir,
        )
    )

    @router.get("/config", summary="Dev console runtime configuration & warnings")
    async def get_dev_config(
        principal: Principal = Depends(get_principal),  # noqa: ARG001
    ) -> dict[str, Any]:
        from agentforge.tracing import content_capture_enabled

        store_enabled = span_store is not None or any(
            isinstance(e, StoreSpanExporter) for e in get_tracer().exporters
        )
        meta = dict(runtime_meta or {})
        return {
            "agent_name": runner.agent.name,
            "content_capture_enabled": content_capture_enabled(),
            "span_store_enabled": store_enabled,
            **meta,
        }

    @router.get("/agent", summary="Introspect the hosted agent or workflow")
    async def get_agent_info(
        principal: Principal = Depends(get_principal),  # noqa: ARG001
    ) -> dict[str, Any]:
        store_enabled = span_store is not None or any(
            isinstance(e, StoreSpanExporter) for e in get_tracer().exporters
        )
        data = introspect_agent(runner.agent)
        data["span_store_enabled"] = store_enabled
        return data

    @router.get("/traces", summary="List trace summaries")
    async def list_traces(
        principal: Principal = Depends(get_principal),  # noqa: ARG001
        session_id: str | None = None,
        status: Literal["ok", "error"] | None = None,
        since: datetime | None = None,
        limit: int = Query(default=50, ge=1, le=500),
        offset: int = Query(default=0, ge=0),
    ) -> dict[str, Any]:
        store = _resolve_span_store(span_store)
        items = store.list_traces(
            session_id=session_id,
            status=status,
            since=since,
            limit=limit,
            offset=offset,
        )
        return {"traces": [t.to_dict() for t in items]}

    @router.get("/traces/compare", summary="Compare two traces side-by-side")
    async def compare_traces(
        a: str,
        b: str,
        principal: Principal = Depends(get_principal),  # noqa: ARG001
    ) -> dict[str, Any]:
        store = _resolve_span_store(span_store)
        spans_a = store.get_trace(a)
        if not spans_a:
            raise HTTPException(status_code=404, detail=f"Trace {a!r} not found.")
        spans_b = store.get_trace(b)
        if not spans_b:
            raise HTTPException(status_code=404, detail=f"Trace {b!r} not found.")
        return _compare_traces(a, spans_a, b, spans_b)

    @router.get("/traces/{trace_id}", summary="Get all spans of a trace")
    async def get_trace(
        trace_id: str,
        principal: Principal = Depends(get_principal),  # noqa: ARG001
    ) -> dict[str, Any]:
        store = _resolve_span_store(span_store)
        spans = store.get_trace(trace_id)
        if not spans:
            raise HTTPException(status_code=404, detail=f"Trace {trace_id!r} not found.")
        summary = _summarize_spans(trace_id, spans)
        return {**summary, "spans": spans}

    @router.get("/sessions/{session_id}/traces", summary="Get traces for a session")
    async def get_session_traces(
        session_id: str,
        principal: Principal = Depends(get_principal),
    ) -> dict[str, Any]:
        session = await runner.session_service.get_session(
            app_name=runner.app_name,
            user_id=principal.user_id,
            session_id=session_id,
        )
        if session is None or session.user_id != principal.user_id:
            raise HTTPException(status_code=404, detail="Session not found.")
        store = _resolve_span_store(span_store)
        trace_ids = store.trace_ids_for_session(session_id)
        traces: list[dict[str, Any]] = []
        for tid in trace_ids:
            spans = store.get_trace(tid)
            if spans:
                traces.append(_summarize_spans(tid, spans))
        return {"session_id": session_id, "trace_ids": trace_ids, "traces": traces}

    @router.get("/sessions/{session_id}/child-events", summary="Get events for a child sub-agent session")
    async def get_child_session_events(
        session_id: str,
        child_agent: str | None = None,
        principal: Principal = Depends(get_principal),
    ) -> dict[str, Any]:
        # Child sessions live under "{parent_app}:{child_name}..." and carry ":child:<name>:<seq>"
        app_name = runner.app_name
        if ":child:" in session_id:
            parts = session_id.split(":child:")[1:]
            child_names = [seg.split(":", 1)[0] for seg in parts if seg]
            if child_names:
                app_name = ":".join([runner.app_name, *child_names])
        elif child_agent:
            app_name = f"{runner.app_name}:{child_agent}"

        session = await runner.session_service.get_session(
            app_name=app_name,
            user_id=principal.user_id,
            session_id=session_id,
        )
        if session is None or session.user_id != principal.user_id:
            raise HTTPException(status_code=404, detail="Child session not found.")
        return {
            "session_id": session_id,
            "app_name": app_name,
            "events": [event_to_out(e).model_dump(mode="json") for e in session.events],
        }

    @router.get("/sessions/{session_id}/state", summary="Get current session state JSON")
    async def get_session_state(
        session_id: str,
        principal: Principal = Depends(get_principal),
    ) -> dict[str, Any]:
        session = await runner.session_service.get_session(
            app_name=runner.app_name,
            user_id=principal.user_id,
            session_id=session_id,
        )
        if session is None or session.user_id != principal.user_id:
            raise HTTPException(status_code=404, detail="Session not found.")
        return {"session_id": session_id, "state": session.state}

    @router.get("/sessions/{session_id}/fork-points", summary="List valid fork boundaries for a session")
    async def get_fork_points(
        session_id: str,
        principal: Principal = Depends(get_principal),
    ) -> dict[str, Any]:
        session = await runner.session_service.get_session(
            app_name=runner.app_name,
            user_id=principal.user_id,
            session_id=session_id,
        )
        if session is None or session.user_id != principal.user_id:
            raise HTTPException(status_code=404, detail="Session not found.")
        return {
            "session_id": session_id,
            "event_count": len(session.events),
            "has_state": bool(session.state),
            "valid_fork_points": valid_fork_points(session),
        }

    @router.post("/sessions/{session_id}/fork", status_code=201, summary="Fork a session at a turn boundary")
    async def fork_session_route(
        session_id: str,
        body: ForkRequest,
        principal: Principal = Depends(get_principal),
    ) -> ForkResponse:
        source = await runner.session_service.get_session(
            app_name=runner.app_name,
            user_id=principal.user_id,
            session_id=session_id,
        )
        if source is None or source.user_id != principal.user_id:
            raise HTTPException(status_code=404, detail="Session not found.")

        try:
            result = await fork_session(
                runner.session_service,
                app_name=runner.app_name,
                user_id=principal.user_id,
                source_session=source,
                before_index=body.before_index,
                state_mode=body.state_mode,
                state_override=body.state,
                new_session_id=body.session_id,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        return ForkResponse(
            session_id=result.session.id,
            source_session_id=session_id,
            before_index=result.before_index,
            copied_events=result.copied_events,
            state_mode=result.state_mode,
            state_warning=result.state_warning,
            valid_fork_points=valid_fork_points(result.session),
        )

    return router
