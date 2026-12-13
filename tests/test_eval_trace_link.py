"""An eval result links to its span tree, and its token counts are real."""

from __future__ import annotations

import pytest

from agentforge import Agent, MockLlm
from agentforge.evals.runner.deterministic import CaseExecutionRunner
from agentforge.evals.runner.engine import EvaluationEngine
from agentforge.evals.schemas.case import Category, EvalCase, EvalInput, MockTurn, RiskLevel, TargetSpec
from agentforge.tracing import InMemorySpanExporter, SpanKind, tracer


def _case(case_id: str = "case_link", **target) -> EvalCase:
    return EvalCase(
        id=case_id,
        name="link",
        category=Category.AGENT_CORE,
        risk_level=RiskLevel.LOW,
        input=EvalInput(prompt="hello"),
        target=TargetSpec(name="bot", **target),
    )


@pytest.mark.asyncio
async def test_run_case_records_the_tracer_trace_id_and_tags_the_spans():
    exporter = InMemorySpanExporter()
    tracer.add_exporter(exporter)
    try:
        agent = Agent(name="bot", model=MockLlm(["hi there"]), instruction="x")
        trace = await CaseExecutionRunner().run_case(_case(), target_agent=agent, trial_index=2)
    finally:
        tracer.remove_exporter(exporter)

    trace_id = trace.metadata["tracer_trace_id"]
    spans = [s for s in exporter.get_finished_spans() if s.trace_id == trace_id]
    by_name = {s.name: s for s in spans}
    case_span = by_name["eval.case"]
    assert case_span.attributes["agentforge.eval.case_id"] == "case_link"
    assert case_span.attributes["agentforge.eval.trial"] == 2
    assert case_span.attributes["agentforge.session_id"] == trace.session_id
    # the framework's own spans nest under the case span, in the same trace
    assert any(s.kind == SpanKind.AGENT for s in spans) and any(s.kind == SpanKind.LLM for s in spans)
    assert all(s.parent_span_id for s in spans if s is not case_span)


@pytest.mark.asyncio
async def test_recorder_reads_token_usage_from_events():
    agent = Agent(name="bot", model=MockLlm(["hi there"]), instruction="x")
    trace = await CaseExecutionRunner().run_case(_case(), target_agent=agent)
    # MockLlm reports 1 prompt + 1 completion token per call; this used to be recorded as 0
    assert (trace.prompt_tokens, trace.completion_tokens, trace.total_tokens) == (1, 1, 2)
    assert trace.estimated_cost_usd > 0


@pytest.mark.asyncio
async def test_each_trial_of_an_engine_run_gets_its_own_trace_id():
    case = _case("case_trials", mock_responses=[MockTurn(content="ok")])
    report = await EvaluationEngine().run_cases(cases=[case], trials_override=2)

    (result,) = report.results
    ids = [t.trace.metadata["tracer_trace_id"] for t in result.trials]
    assert len(ids) == 2 and ids[0] != ids[1]
