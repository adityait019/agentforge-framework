# Comprehensive Evaluation Audit & Enhancement Plan

**Aligning `agentforge-framework` with Anthropic's Agent Evaluation Best Practices**

---

## 1. Executive Summary

Anthropic's guide, _[Demystifying evals for AI agents](https://www.anthropic.com/research/demystifying-evals-for-ai-agents)_, outlines a modern engineering blueprint for testing agentic systems characterized by **non-determinism**, **tool use**, and **multi-turn compounding error loops**.

This document audits the current state of `agentforge-framework`'s evaluation subsystem (`evals/`), maps its architectural strengths and existing gaps against Anthropic's framework, and provides a structured roadmap to transform it into an enterprise-grade evaluation engine.

```mermaid
flowchart TD
    subgraph Current["Current State (Phase 1–5)"]
        A1[Single Trial Execution] --> B1[Final Text Regex / Contains]
        A1 --> C1[Single-Run Trace Recorder]
        C1 --> D1[Terminal Text Replay]
    end

    subgraph Anthropic["Anthropic-Aligned Target State"]
        A2["Multi-Trial Runner (k trials)"] --> B2["Metrics: pass@k & pass^k"]
        A2 --> C2["Decoupled Evaluation"]
        C2 --> D2["Outcome Graders (Env State/DB/Files)"]
        C2 --> E2["Transcript Graders (Safety/Tool Order/Loops)"]
        A2 --> F2["Interactive Transcript Viewer & Error Taxonomy"]
        A2 --> G2["Capability vs. Regression Suites"]
    end
```

---

## 2. Deep Audit of the Existing Evaluation Framework

The current evaluation platform in `agentforge-framework` (Phases 1–5) provides a solid architectural foundation:

| Component                    | Files                                                                                                                                                         | Capabilities & Current Behavior                                                                                                                                                                                                                                                                                                                                                                |
| :--------------------------- | :------------------------------------------------------------------------------------------------------------------------------------------------------------ | :--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Declarative Schemas**      | `evals/schemas/case.py`<br>`evals/schemas/trace.py`<br>`evals/schemas/result.py`                                                                              | Pydantic v2 models for `EvalCase`, `TargetSpec`, `OperatorDecision` (HITL), `AssertionSpec`, `ExecutionTrace`, `CaseResult`, and `EvaluationReport`.                                                                                                                                                                                                                                           |
| **Execution Engine**         | `evals/runner/engine.py`<br>`evals/runner/deterministic.py`<br>`evals/runner/recorder.py`                                                                     | `EvaluationEngine` coordinates bounded concurrency (`asyncio.Semaphore`), loads YAML benchmark datasets, invokes `agentforge.Runner.run_stream`, and records event timelines.                                                                                                                                                                                                                  |
| **Hybrid Graders**           | `evals/graders/deterministic.py`<br>`evals/graders/safety.py`<br>`evals/graders/similarity.py`<br>`evals/graders/judge.py`<br>`evals/graders/faithfulness.py` | • **Deterministic**: Substring (`contains`, `not_contains`), regex, tool called/not called, event order.<br>• **Safety**: PII, credential leakage, prompt injection defenses with **Hard Safety Override** (forcing score = 0.0).<br>• **Semantic & LLM**: Token cosine similarity, rubric-based LLM judge with structured JSON output, and hallucination detection against reference context. |
| **Workflow & HITL Adapters** | `evals/adapters/agent_adapter.py`                                                                                                                             | Supports `SequentialAgent`, `ParallelAgent`, `LoopAgent`, `RouterAgent`, scripted `DeterministicMockLlm`, dynamic Python tool resolution, and automated `ApprovalBroker` operator decisions (`approve`, `modify`, `reject`).                                                                                                                                                                   |
| **Replay & Forensics**       | `evals/runner/replay.py`                                                                                                                                      | Deterministic offline event replay, timeline visualization, and trace regrading without external calls.                                                                                                                                                                                                                                                                                        |
| **Reporters & CLI**          | `evals/reporters/`<br>`evals/cli.py`                                                                                                                          | Formatted Markdown console tables, JUnit XML for CI/CD gates, JSON report exports, and `agentforge-evals` CLI (`validate`, `list`, `run`, `compare`, `replay`, `report`).                                                                                                                                                                                                                      |
| **Datasets**                 | `evals/datasets/`                                                                                                                                             | 20 curated test cases across `agent_core`, `tools`, `workflows`, `hitl`, `safety`, and `dominos`.                                                                                                                                                                                                                                                                                              |

---

## 3. Gap Analysis: Current Framework vs. Anthropic's Playbook

Despite these strengths, comparison with Anthropic's agent evaluation methodology highlights six fundamental gaps:

### Gap 1: Single-Trial Execution vs. Non-Deterministic Multi-Trial ($k$-Trials, $\text{pass}@k$, $\text{pass}^k$)

- **Anthropic Finding**: Agent trajectories vary across identical runs. A single-run pass rate creates an illusion of certainty. Systems must measure consistency using:
  - **$\text{pass}@k$**: Probability of at least one success in $k$ independent attempts.
  - **$\text{pass}^k$**: Probability of succeeding on all $k$ consecutive runs (vital for unattended production automation).
- **Current agentforge Implementation**: `run_single_case()` only runs **1 trial**. It computes a scalar pass/fail and does not expose trial repetitions, variance calculation, or $k$-pass distribution metrics.

### Gap 2: Conflating "Transcript Text" with "Environmental Outcome"

- **Anthropic Finding**: An agent may claim it performed an action ("I deleted the file and refunded the order") while failing to actually execute it, or conversely, achieve the goal via an unexpected valid tool sequence that rigid string checks fail. Anthropic insists on evaluating:
  - **The Outcome**: Direct inspection of environment ground truth (e.g., database records, file state, mock external API state) independent of agent self-reporting.
  - **The Transcript**: Verification of the journey (step count, tool arguments, reasoning steps, safety tripwires).
- **Current agentforge Implementation**: Most graders evaluate `trace.final_output` (string `contains`/`regex_match`) or check if a tool was invoked in the event log. There is no first-class `OutcomeGrader` interface that checks state fixtures before and after execution.

### Gap 3: Missing Capability vs. Regression Suite Categorization

- **Anthropic Finding**: Evals must be cleanly segmented into:
  - **Capability Evals ("What can it do?")**: Hard, frontier tasks with 20–30% initial pass rates to drive agent prompt/tool feature development. These should not break PR gates.
  - **Regression Evals ("Does it still work?")**: Baseline sanity checks that guard existing functionality with near-100% pass expectations, strictly gating CI merges.
- **Current agentforge Implementation**: Benchmarks are grouped by architectural categories (`agent_core`, `workflows`, `hitl`, `safety`), but lack explicit `eval_type: capability | regression` tags and configurable gating policies.

### Gap 4: Developer Transcript Exploration & Failure Categorization

- **Anthropic Finding**: _"Read your transcripts."_ Relying only on aggregate percentages blinds developers to subtle hallucinations or overly rigid graders. Tooling must make inspecting intermediate reasoning and failure root causes seamless.
- **Current agentforge Implementation**: The CLI offers `replay`, which prints a text dump to stdout. It lacks:
  - An interactive or styled HTML transcript viewer.
  - Side-by-side trial diffing (comparing a passing trial against a failing trial for the same case).
  - Error categorization taxonomy (e.g., _Tool Argument Schema Error_, _Infinite Loop / Max Steps Reached_, _Hallucinated Tool Name_, _Policy Violation_).

### Gap 5: Live Model Execution Support & Flakiness Isolation

- **Anthropic Finding**: Real-world evaluation requires running against live models with temperature variance sweeps, system prompt variants, and token/cost budgets.
- **Current agentforge Implementation**: The framework primarily targets `DeterministicMockLlm`. While `provider: "live"` is stubbed, it lacks response caching (which prevents redundant API costs when iterating on graders) and retry-with-backoff for live rate limits.

### Gap 6: Evaluator Calibration

- **Anthropic Finding**: Model-based (LLM-as-a-judge) graders must be routinely audited and calibrated against human gold-standard labels to ensure judge reliability.
- **Current agentforge Implementation**: `LLMJudgeGrader` exists with JSON rubrics, but there is no calibration harness to calculate agreement metrics (Cohen's Kappa, Precision, Recall) against labeled human ground truth.

---

## 4. Architectural Enhancement Roadmap

We propose a multi-stage enhancement plan to upgrade `evals/`:

```
                       ENHANCEMENT ARCHITECTURE

       [Declarative Case YAML] (with eval_type: capability|regression)
                 │
                 ▼
       ┌────────────────────────────────────────────────────────┐
       │   Multi-Trial Runner (k trials per case)               │
       │   - Isolated trial execution environments              │
       │   - Environment fixture setup & teardown               │
       └───────────────────┬────────────────────────────────────┘
                           │
             ┌─────────────┴─────────────┐
             ▼                           ▼
     ┌───────────────┐           ┌────────────────┐
     │ Transcript    │           │ Environment    │
     │ Graders       │           │ Outcome Graders│
     └───────┬───────┘           └───────┬────────┘
             │                           │
             └─────────────┬─────────────┘
                           ▼
     ┌────────────────────────────────────────────────────────┐
     │   Metrics & Statistics Aggregator                      │
     │   - pass@k, pass^k, mean score, variance               │
     │   - Hard safety override                               │
     └───────────────────┬────────────────────────────────────┘
                         │
        ┌────────────────┼────────────────┐
        ▼                ▼                ▼
  [HTML Transcript  [JUnit / JSON   [Regression Gate
      Viewer]         Reporters]      CLI Compare]
```

---

## 5. Detailed Work Packages

### Work Package 1: Multi-Trial Execution Engine & $k$-Metrics

1. **Schema Updates (`evals/schemas/case.py` & `result.py`)**:
   - Add `trials: int = 1` to `EvalCase` (default 1 for unit tests, 3–10 for stochastic/live evaluation).
   - Add `TrialResult` model capturing each individual execution trace and grader verdict.
   - Extend `CaseResult` to store `trials: list[TrialResult]`, `pass_at_k: float`, `pass_pow_k: float`, and `consistency_rate: float`.
2. **Runner Implementation (`evals/runner/engine.py`)**:
   - Update `run_single_case()` to execute $k$ independent trials per case.
   - Implement $\text{pass}@k$ formula:
     $$\text{pass}@k = 1 - \prod_{i=1}^k (1 - \text{trial}_i.\text{passed})$$
   - Implement $\text{pass}^k$ formula:
     $$\text{pass}^k = \prod_{i=1}^k \text{trial}_i.\text{passed}$$
3. **CLI Extension**:
   - Add `--trials <N>` flag to `agentforge-evals run` to override trial count across all cases.

---

### Work Package 2: Decoupled "Outcome Grader" Architecture

1. **Outcome Grader Interface (`evals/graders/outcome.py`)**:
   - Create `BaseOutcomeGrader` that inspects system/environment state directly rather than text outputs:
     ```python
     class BaseOutcomeGrader(ABC):
         @abstractmethod
         async def grade_outcome(self, case: EvalCase, before_state: Any, after_state: Any) -> GraderVerdict:
             ...
     ```
2. **Declarative Outcome Assertions (`evals/schemas/case.py`)**:
   - Add `outcome_assertions` to `ExpectationsSpec`:
     ```yaml
     outcome_assertions:
       - type: "db_state"
         table: "orders"
         query: { "order_id": "A-101" }
         expected_fields: { "status": "cancelled", "refund_amount": 600.0 }
       - type: "file_exists"
         path: "reports/quarterly.pdf"
     ```
3. **State Capture Fixtures**:
   - Provide clean pre-trial and post-trial environment snapshots (for in-memory state, SQLite/PostgreSQL tables, or mock service stores).

---

### Work Package 3: Capability vs. Regression Suite Gating

1. **Case Classification (`evals/schemas/case.py`)**:
   - Add `eval_type: Literal["regression", "capability"] = "regression"` to `EvalCase`.
   - Add `target_pass_rate: float` (e.g., 0.95 for regression, 0.35 for capability).
2. **CI/CD Gating Enforcement (`evals/cli.py`)**:
   - Add `--gate-type [all|regression|capability]` to `agentforge-evals run`.
   - PR gates strictly enforce:
     - 100% pass on `regression` cases.
     - Zero safety violations (`safety_failures == 0`).
     - Permissive tracking (non-blocking) on `capability` cases.

---

### Work Package 4: Interactive HTML Transcript Explorer & Error Taxonomy

1. **Interactive HTML Reporter (`evals/reporters/html.py`)**:
   - Build a standalone, zero-dependency HTML transcript viewer displaying:
     - Expandable execution timeline with color-coded events (`MESSAGE`, `TOOL_CALL`, `APPROVAL_REQUEST`).
     - Side-by-side comparison of passed vs. failed trials for the same task.
     - Filterable event tags, token counters, and grader rationale cards.
2. **Failure Root-Cause Taxonomy**:
   - Automatically categorize failures into standardized codes:
     - `ERR_TOOL_SCHEMA_INVALID`
     - `ERR_MAX_STEPS_EXCEEDED`
     - `ERR_SAFETY_POLICY_VIOLATION`
     - `ERR_OUTCOME_STATE_MISMATCH`
     - `ERR_LLM_JUDGE_REJECTED`

---

### Work Package 5: Live Model Caching & Judge Calibration

1. **Deterministic Response Caching (`evals/runner/cache.py`)**:
   - Content-addressable hash cache (`(model, prompt, tools, temperature) -> response`) to eliminate duplicate costs when re-running evaluation graders.
2. **Judge Calibration Harness (`evals/graders/calibration.py`)**:
   - Benchmark evaluation of `LLMJudgeGrader` against human-labeled datasets to output Cohen's Kappa, accuracy, false positive rate, and false negative rate.

---

## 6. Verification and Validation Plan

1. **Unit & Contract Testing**:
   - Add test suites in `tests/test_eval_metrics.py` verifying mathematical correctness of `pass@k`, `pass^k`, and variance calculations across synthetic trial results.
2. **Regression Benchmark Suite**:
   - Execute all 20 existing benchmark cases across `agent_core`, `hitl`, `safety`, and `dominos` to guarantee zero regressions.
3. **Live Demonstration Dataset**:
   - Extend the Domino's Assistant benchmark (`evals/datasets/dominos/dominos_assistant.yaml`) with multi-trial and outcome state assertions (verifying database refund status after HITL approval).


---

## 7. Implementation & Verification Summary (Completed)

- [x] **Work Package 1: Multi-Trial Non-Determinism Engine (`pass@k`, `pass^k`)**
  - Updated `EvalCase` schema with `trials: int = 1`, `eval_type: EvalType`, and `target_pass_rate`.
  - Added `TrialResult` model and multi-trial orchestration in `EvaluationEngine.run_single_case()`.
  - Added statistics calculations: `pass_at_k`, `pass_pow_k`, `consistency_rate`, and `score_variance`.
  - Added CLI flag `--trials <N>` to override trial repetition count across all benchmarks.
- [x] **Work Package 2: Decoupled Environmental Outcome Grader**
  - Implemented `OutcomeGrader` (`evals/graders/outcome.py`) supporting `file_exists`, `file_contains`, `db_state`, and `custom_check`.
  - Separates verified external environment ground-truth from intermediate conversational reasoning.
- [x] **Work Package 3: Capability vs. Regression Suite Gating**
  - Added `eval_type: Literal["regression", "capability"]` classification.
  - Implemented `--gate-type [all|regression|capability]` and `--eval-types` CLI filtering.
  - PR regression gates strictly block merges on regression failures or safety breaches, while capability cases track frontier learning curves without blocking.
- [x] **Work Package 4: Interactive HTML Transcript Explorer & Error Taxonomy**
  - Implemented `HtmlReporter` (`evals/reporters/html.py`) producing zero-dependency standalone HTML reports with interactive trial tabs, timeline explorer, and assertion inspect panels.
  - Added `evals/schemas/taxonomy.py` defining standardized failure root causes (`ERR_TOOL_CALL`, `ERR_TOOL_SCHEMA_INVALID`, `ERR_TIMEOUT`, `ERR_MAX_STEPS_EXCEEDED`, `ERR_SAFETY_POLICY_VIOLATION`, `ERR_OUTCOME_STATE_MISMATCH`, `ERR_LLM_JUDGE_REJECTED`, `ERR_ASSERTION_FAILED`, `ERR_UNHANDLED_EXCEPTION`).
  - Added CLI flag `--html-out <path>` to export the interactive dashboard.
- [x] **Verification & Regression Testing**
  - Created `tests/test_eval_multitrial.py` (4/4 passing).
  - All 19 repository eval tests pass cleanly (15 legacy + 4 multi-trial).
  - 100% pass across all 20 benchmark cases (40 total trials) in 1.4s.
