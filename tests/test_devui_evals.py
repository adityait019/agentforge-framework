"""Tests for Phase 8.5 Eval Console API endpoints and EvalStore."""

from __future__ import annotations

import time
from pathlib import Path

from fastapi.testclient import TestClient

from agentforge import Agent, MockLlm, Runner
from agentforge.devui import EvalStore, create_dev_app
from agentforge.evals.schemas.result import CaseResult, EvaluationReport, EvaluationSummary
from agentforge.server import DevAuth
from agentforge.sessions import InMemorySessionService


def _write_sample_dataset(ds_dir: Path) -> None:
    ds_dir.mkdir(parents=True, exist_ok=True)
    (ds_dir / "sample.yaml").write_text(
        """
- id: greet-ok
  name: Basic Greeting
  category: agent_core
  eval_type: regression
  tags: [smoke]
  input:
    prompt: "Say hello"
  expectations:
    min_score: 1.0
    assertions:
      - type: contains
        patterns: ["Hello"]
- id: cap-miss
  name: Capability Stretch
  category: agent_core
  eval_type: capability
  tags: [stretch]
  input:
    prompt: "Say magic"
  expectations:
    min_score: 1.0
    assertions:
      - type: contains
        patterns: ["Abracadabra"]
""".strip(),
        encoding="utf-8",
    )


def _make_eval_client(tmp_path: Path, replies: list[str] | None = None) -> TestClient:
    ds_dir = tmp_path / "datasets"
    _write_sample_dataset(ds_dir)
    ag = Agent(model=MockLlm(replies or ["Hello developer!", "Hello developer!"]), name="eval_bot")
    runner = Runner(ag, session_service=InMemorySessionService(), validate_config=False)
    store = EvalStore(tmp_path / "evals.db")
    app = create_dev_app(runner, auth=DevAuth(), eval_store=store, datasets_dir=ds_dir)
    return TestClient(app, raise_server_exceptions=False)


def test_evals_datasets_run_regrade_compare_fork_and_draft(tmp_path: Path) -> None:
    client = _make_eval_client(tmp_path)
    h = {"Authorization": "Bearer dev"}

    assert client.get("/dev/static/evals.js").status_code == 200

    # 1. Discover & validate datasets
    ds = client.get("/dev/api/evals/datasets", headers=h)
    assert ds.status_code == 200
    assert len(ds.json()["cases"]) == 2
    assert ds.json()["invalid_files"] == []

    # 2. Run single case against hosted agent
    start1 = client.post(
        "/dev/api/evals/runs",
        json={"case_ids": ["greet-ok"], "gate_type": "regression"},
        headers=h,
    )
    assert start1.status_code == 202
    run1_id = start1.json()["run_id"]

    # Wait briefly for background task to complete
    run1: dict[str, object] = {}
    for _ in range(40):
        run1 = client.get(f"/dev/api/evals/runs/{run1_id}", headers=h).json()
        if run1["status"] != "running":
            break
        time.sleep(0.05)

    assert run1["status"] == "completed"
    assert run1["gate_passed"] is True
    assert run1["gate_exit_code"] == 0

    # 3. Offline regrade (explicitly marks OutcomeGrader excluded)
    regrade = client.post(f"/dev/api/evals/runs/{run1_id}/cases/greet-ok/regrade", json={}, headers=h)
    assert regrade.status_code == 200
    assert regrade.json()["excluded_graders"] == ["OutcomeGrader"]
    assert regrade.json()["result"]["passed"] is True

    # 4. Fork trace to Playground session
    forked = client.post(
        "/dev/api/evals/cases/fork-to-playground",
        json={"run_id": run1_id, "case_id": "greet-ok", "trial_index": 1},
        headers=h,
    )
    assert forked.status_code == 201
    forked_sid = forked.json()["session_id"]
    ev_resp = client.get(f"/v1/sessions/{forked_sid}/events", headers=h)
    assert ev_resp.status_code == 200
    assert len(ev_resp.json()["events"]) >= 2

    # 5. Draft EvalCase YAML from session & block path escape
    draft = client.post(
        "/dev/api/evals/cases/from-session",
        json={"session_id": forked_sid, "id": "drafted-hello"},
        headers=h,
    )
    assert draft.status_code == 200
    assert "drafted-hello" in draft.json()["yaml"]

    escape = client.post(
        "/dev/api/evals/cases/from-session",
        json={"session_id": forked_sid, "save_path": "../escape.yaml"},
        headers=h,
    )
    assert escape.status_code == 422

    # 6. Import report & compare two runs
    imported_rep = EvaluationReport(
        run_id="imported_baseline",
        summary=EvaluationSummary(total_cases=1, passed_cases=0, failed_cases=1, mean_score=0.0),
        results=[CaseResult(case_id="greet-ok", passed=False, score=0.0)],
    ).model_dump(mode="json")
    imp = client.post("/dev/api/evals/import", json={"report": imported_rep}, headers=h)
    assert imp.status_code == 200
    assert imp.json()["gate_passed"] is False

    cmp_resp = client.get(f"/dev/api/evals/compare?a=imported_baseline&b={run1_id}", headers=h)
    assert cmp_resp.status_code == 200
    assert [f["case_id"] for f in cmp_resp.json()["fixes"]] == ["greet-ok"]


def test_eval_run_cancel_endpoint(tmp_path: Path) -> None:
    client = _make_eval_client(tmp_path)
    h = {"Authorization": "Bearer dev"}
    rep = EvaluationReport(
        run_id="run_to_cancel",
        summary=EvaluationSummary(total_cases=1, passed_cases=1, failed_cases=0, mean_score=1.0),
        results=[CaseResult(case_id="greet-ok", passed=True, score=1.0)],
    ).model_dump(mode="json")
    client.post("/dev/api/evals/import", json={"report": rep}, headers=h)
    cancel = client.post("/dev/api/evals/runs/run_to_cancel/cancel", headers=h)
    assert cancel.status_code == 200
    assert cancel.json()["status"] == "cancelled"
