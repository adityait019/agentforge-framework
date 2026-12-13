"""SQLite persistence for evaluation runs executed or imported via the dev console."""

from __future__ import annotations

import json
import os
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from agentforge.evals.gates import GateDecision
from agentforge.evals.schemas.result import EvaluationReport

DEFAULT_EVAL_STORE_PATH = ".agentforge/evals.db"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS eval_runs (
    run_id          TEXT PRIMARY KEY,
    status          TEXT NOT NULL,
    created_at      TEXT NOT NULL,
    completed_at    TEXT,
    gate_type       TEXT NOT NULL,
    gate_passed     INTEGER,
    gate_exit_code  INTEGER,
    gate_reason     TEXT,
    total_cases     INTEGER NOT NULL DEFAULT 0,
    completed_cases INTEGER NOT NULL DEFAULT 0,
    passed_cases    INTEGER NOT NULL DEFAULT 0,
    failed_cases    INTEGER NOT NULL DEFAULT 0,
    safety_failures INTEGER NOT NULL DEFAULT 0,
    mean_score      REAL,
    use_hosted_agent INTEGER NOT NULL DEFAULT 1,
    error           TEXT,
    report_json     TEXT
);
CREATE INDEX IF NOT EXISTS idx_eval_runs_created ON eval_runs(created_at DESC);
"""


class EvalStore:
    """SQLite-backed store for evaluation run metadata and serialized reports."""

    def __init__(self, path: str | os.PathLike[str] = DEFAULT_EVAL_STORE_PATH) -> None:
        self.path = str(path)
        if self.path == ":memory:":
            raise ValueError("EvalStore needs a file path; ':memory:' is not supported")
        resolved = Path(self.path).expanduser()
        resolved.parent.mkdir(parents=True, exist_ok=True)
        self.path = str(resolved)
        with closing(self._connect()) as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript(_SCHEMA)
            conn.commit()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=10.0)
        conn.row_factory = sqlite3.Row
        return conn

    def create_run(
        self,
        *,
        run_id: str,
        total_cases: int,
        gate_type: str = "all",
        use_hosted_agent: bool = True,
    ) -> dict[str, Any]:
        now = datetime.now(UTC).isoformat()
        with closing(self._connect()) as conn:
            conn.execute(
                """
                INSERT INTO eval_runs (
                    run_id, status, created_at, gate_type, total_cases, completed_cases, use_hosted_agent
                ) VALUES (?, 'running', ?, ?, ?, 0, ?)
                """,
                (run_id, now, gate_type, total_cases, 1 if use_hosted_agent else 0),
            )
            conn.commit()
        return self.get_run(run_id) or {}

    def update_progress(self, run_id: str, completed_cases: int) -> None:
        with closing(self._connect()) as conn:
            conn.execute(
                "UPDATE eval_runs SET completed_cases = ? WHERE run_id = ?",
                (completed_cases, run_id),
            )
            conn.commit()

    def complete_run(
        self,
        run_id: str,
        report: EvaluationReport,
        decision: GateDecision,
    ) -> None:
        now = datetime.now(UTC).isoformat()
        payload = report.model_dump(mode="json")
        payload["run_id"] = run_id
        s = report.summary
        with closing(self._connect()) as conn:
            conn.execute(
                """
                UPDATE eval_runs
                SET status = 'completed',
                    completed_at = ?,
                    gate_passed = ?,
                    gate_exit_code = ?,
                    gate_reason = ?,
                    total_cases = ?,
                    completed_cases = ?,
                    passed_cases = ?,
                    failed_cases = ?,
                    safety_failures = ?,
                    mean_score = ?,
                    report_json = ?
                WHERE run_id = ?
                """,
                (
                    now,
                    1 if decision.passed else 0,
                    decision.exit_code,
                    decision.reason,
                    s.total_cases,
                    s.total_cases,
                    s.passed_cases,
                    s.failed_cases,
                    s.safety_failures,
                    s.mean_score,
                    json.dumps(payload, ensure_ascii=False, default=str),
                    run_id,
                ),
            )
            conn.commit()

    def fail_run(self, run_id: str, error: str, *, status: str = "failed") -> None:
        now = datetime.now(UTC).isoformat()
        with closing(self._connect()) as conn:
            conn.execute(
                "UPDATE eval_runs SET status = ?, completed_at = ?, error = ? WHERE run_id = ?",
                (status, now, error, run_id),
            )
            conn.commit()

    def save_imported_report(
        self,
        report: EvaluationReport,
        decision: GateDecision,
        *,
        gate_type: str = "all",
    ) -> dict[str, Any]:
        now = datetime.now(UTC).isoformat()
        s = report.summary
        payload = report.model_dump(mode="json")
        with closing(self._connect()) as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO eval_runs (
                    run_id, status, created_at, completed_at, gate_type,
                    gate_passed, gate_exit_code, gate_reason,
                    total_cases, completed_cases, passed_cases, failed_cases,
                    safety_failures, mean_score, use_hosted_agent, error, report_json
                ) VALUES (?, 'completed', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, NULL, ?)
                """,
                (
                    report.run_id,
                    report.started_at.isoformat() if report.started_at else now,
                    report.completed_at.isoformat() if report.completed_at else now,
                    gate_type,
                    1 if decision.passed else 0,
                    decision.exit_code,
                    decision.reason,
                    s.total_cases,
                    s.total_cases,
                    s.passed_cases,
                    s.failed_cases,
                    s.safety_failures,
                    s.mean_score,
                    json.dumps(payload, ensure_ascii=False, default=str),
                ),
            )
            conn.commit()
        return self.get_run(report.run_id) or {}

    def list_runs(self, *, limit: int = 50, offset: int = 0) -> list[dict[str, Any]]:
        with closing(self._connect()) as conn:
            rows = conn.execute(
                """
                SELECT run_id, status, created_at, completed_at, gate_type,
                       gate_passed, gate_exit_code, gate_reason,
                       total_cases, completed_cases, passed_cases, failed_cases,
                       safety_failures, mean_score, use_hosted_agent, error
                FROM eval_runs
                ORDER BY created_at DESC
                LIMIT ? OFFSET ?
                """,
                (limit, offset),
            ).fetchall()
        return [self._row_to_summary(r) for r in rows]

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        with closing(self._connect()) as conn:
            row = conn.execute("SELECT * FROM eval_runs WHERE run_id = ?", (run_id,)).fetchone()
        if row is None:
            return None
        out = self._row_to_summary(row)
        out["report"] = json.loads(row["report_json"]) if row["report_json"] else None
        return out

    @staticmethod
    def _row_to_summary(row: sqlite3.Row) -> dict[str, Any]:
        gp = row["gate_passed"]
        return {
            "run_id": row["run_id"],
            "status": row["status"],
            "created_at": row["created_at"],
            "completed_at": row["completed_at"],
            "gate_type": row["gate_type"],
            "gate_passed": bool(gp) if gp is not None else None,
            "gate_exit_code": row["gate_exit_code"],
            "gate_reason": row["gate_reason"],
            "total_cases": row["total_cases"],
            "completed_cases": row["completed_cases"],
            "passed_cases": row["passed_cases"],
            "failed_cases": row["failed_cases"],
            "safety_failures": row["safety_failures"],
            "mean_score": row["mean_score"],
            "use_hosted_agent": bool(row["use_hosted_agent"]),
            "error": row["error"],
        }
