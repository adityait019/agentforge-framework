"""Run every example as a real script and check what it PRINTS, not just its exit code.

A handler that crashes is caught by the framework (approvals fail closed), so the script still
exits 0. Only the output reveals it. This is the test that would have caught that.
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"

EXPECTED = {
    "quickstart.py": ["Order A-100 has shipped."],
    "agent_with_spec.py": ["Invalid runtime configuration for code_reviewer", "config ok: True"],
    "tasks_demo.py": [
        "lookup_customer      completed attempts=2",
        "[approval requested] drop_old_partitions(",
        "drop_old_partitions  completed",  # the approved task really ran
        "job finished: succeeded",
        "agent card tasks: ['lookup_customer', 'drop_old_partitions', 'build_report']",
    ],
    "hitl_demo.py": [
        "ledger: ['20,000 -> ACME', '500 -> Canteen']",
        "Moved 100 to Savings.",
        "interrupted=True; waiting on:",
        "after approving one: interrupted=True, still waiting on 1",
        "Vendor A paid; Vendor B was declined. | ledger: ['30,000 -> Vendor A']",
        "tool_call > approval_request > approval_decision > tool_result > message",
    ],
    "devui_demo.py": [
        "Order turn:",
        "Refund paused=True pending=1",
        "Refund resumed:",
        "agentforge dev examples/devui_demo.py",
    ],
}


@pytest.mark.parametrize("script", sorted(EXPECTED))
def test_example_runs_and_prints_what_it_should(script):
    done = subprocess.run(
        [sys.executable, str(EXAMPLES / script)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        env={**os.environ, "PYTHONIOENCODING": "utf-8", "OPENAI_API_KEY": ""},
    )
    assert done.returncode == 0, done.stderr
    for needle in EXPECTED[script]:
        assert needle in done.stdout, f"{script}: missing {needle!r} in:\n{done.stdout}"
    # swallowed failures show up in the log, not the exit code
    assert "Traceback" not in done.stderr, done.stderr
    assert "handler failed" not in done.stderr and "handler failed" not in done.stdout
    assert " denied " not in done.stdout.replace("denied by", "")  # no task was unexpectedly refused
