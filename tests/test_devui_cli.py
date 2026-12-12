"""Tests for Phase 8.3 Playground static serving, session state, and `agentforge dev` CLI."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from agentforge import Agent, MockLlm, console_approval, console_input, pause_for_human
from agentforge.devui.app import STATIC_DIR
from agentforge.devui.cli import (
    build_dev_app,
    is_loopback_host,
    load_env_file,
    load_target,
    main,
    parse_older_than,
    prepare_agent_for_dev,
)
from agentforge.tracing import Span, SpanStore, get_tracer, model_price, reset_content_capture
from agentforge.tracing.pricing import clear_model_prices
from agentforge.tracing.store import StoreSpanExporter


def _cleanup_tracing() -> None:
    reset_content_capture()
    clear_model_prices()
    tr = get_tracer()
    for exp in list(tr.exporters):
        if isinstance(exp, StoreSpanExporter):
            tr.remove_exporter(exp)
            exp.shutdown()


def test_loopback_host_check_rejects_public_and_wildcard() -> None:
    assert is_loopback_host("127.0.0.1") is True
    assert is_loopback_host("localhost") is True
    assert is_loopback_host("::1") is True
    assert is_loopback_host("0.0.0.0") is False
    assert is_loopback_host("192.168.1.10") is False

    assert main(["dev", "nonexistent_mod:agent", "--host", "0.0.0.0", "--no-browser"]) == 2


def test_load_env_file_sets_defaults_without_overwriting(tmp_path: Path, monkeypatch: object) -> None:
    import os

    env_file = tmp_path / ".env"
    env_file.write_text('# comment\nFOO_DEVUI="bar"\nEXISTING_KEY=new\n', encoding="utf-8")
    os.environ["EXISTING_KEY"] = "keep"
    try:
        assert load_env_file(env_file) is True
        assert os.environ["FOO_DEVUI"] == "bar"
        assert os.environ["EXISTING_KEY"] == "keep"
    finally:
        os.environ.pop("FOO_DEVUI", None)
        os.environ.pop("EXISTING_KEY", None)


def test_load_target_file_path_auto_symbol_and_factory(tmp_path: Path) -> None:
    script = tmp_path / "sample_agent.py"
    script.write_text(
        "from agentforge import Agent, MockLlm\n"
        "def make_agent():\n"
        "    return Agent(model=MockLlm(['ok']), name='factory_agent')\n"
        "root_agent = Agent(model=MockLlm(['hi']), name='auto_agent')\n",
        encoding="utf-8",
    )

    auto_ag = load_target(str(script))
    assert isinstance(auto_ag, Agent)
    assert auto_ag.name == "auto_agent"

    fac_ag = load_target(f"{script}:make_agent")
    assert isinstance(fac_ag, Agent)
    assert fac_ag.name == "factory_agent"


def test_prepare_agent_for_dev_swaps_console_handlers() -> None:
    ag_pause = Agent(
        model=MockLlm(["ok"]),
        name="console_agent",
        approval_handler=console_approval,
        input_handler=console_input,
    )
    warnings_pause = prepare_agent_for_dev(ag_pause, hitl_mode="pause")
    assert ag_pause.approval_handler is pause_for_human
    assert ag_pause.input_handler is pause_for_human
    assert len(warnings_pause) == 1
    assert "pause_for_human" in warnings_pause[0]

    ag_keep = Agent(
        model=MockLlm(["ok"]),
        name="keep_agent",
        approval_handler=console_approval,
    )
    warnings_keep = prepare_agent_for_dev(ag_keep, hitl_mode="keep")
    assert ag_keep.approval_handler is console_approval
    assert "stdin may block" in warnings_keep[0]


def test_build_dev_app_serves_static_ui_config_and_session_state(tmp_path: Path) -> None:
    script = tmp_path / "my_dev_agent.py"
    script.write_text(
        "from agentforge import Agent, MockLlm, console_approval\n"
        "root_agent = Agent(model=MockLlm(['Hello from dev']), name='dev_bot', "
        "approval_handler=console_approval)\n",
        encoding="utf-8",
    )
    prices_file = tmp_path / "prices.json"
    prices_file.write_text(json.dumps({"mock": [1.0, 2.0]}), encoding="utf-8")
    traces_db = tmp_path / "traces.db"

    try:
        app, warnings = build_dev_app(
            str(script),
            traces_db=str(traces_db),
            capture_content=True,
            prices_path=str(prices_file),
        )
        assert len(warnings) == 1
        assert model_price("mock") == (1.0, 2.0)

        client = TestClient(app, raise_server_exceptions=False)
        assert client.get("/dev/").status_code == 200
        js_resp = client.get("/dev/static/app.js")
        assert js_resp.status_code == 200
        assert js_resp.headers.get("cache-control") != "no-store"
        assert client.get("/dev/static/traces.js").status_code == 200
        assert client.get("/dev/static/agentforge-icon.png").status_code == 200
        assert client.get("/dev/static/agentforge-horizontal.png").status_code == 200

        h = {"Authorization": "Bearer dev"}
        cfg = client.get("/dev/api/config", headers=h)
        assert cfg.status_code == 200
        assert cfg.json()["content_capture_enabled"] is True
        assert cfg.json()["span_store_enabled"] is True
        assert cfg.json()["agent_name"] == "dev_bot"

        sess = client.post("/v1/sessions", json={"state": {"step": 1}}, headers=h).json()
        sid = sess["session_id"]
        st = client.get(f"/dev/api/sessions/{sid}/state", headers=h)
        assert st.status_code == 200
        assert st.json()["state"] == {"step": 1}
    finally:
        _cleanup_tracing()


def test_traces_prune_and_stats_cli(tmp_path: Path) -> None:
    from datetime import UTC, datetime, timedelta

    db_path = tmp_path / "traces.db"
    store = SpanStore(db_path)

    old_span = Span(name="old_op")
    old_span.end()
    old_dict = old_span.to_dict()
    old_dt = datetime.now(UTC) - timedelta(days=10)
    old_dict["start_time"] = old_dt.isoformat()
    old_dict["end_time"] = (old_dt + timedelta(seconds=1)).isoformat()
    store.add(old_dict)

    new_span = Span(name="new_op")
    new_span.end()
    store.add(new_span)
    assert store.count_spans() == 2

    assert main(["traces", "stats", "--db", str(db_path)]) == 0
    assert main(["traces", "prune", "--older-than", "7d", "--db", str(db_path)]) == 0
    assert store.count_spans() == 1
    assert main(["traces", "prune", "--older-than", "bad-spec", "--db", str(db_path)]) == 2
    assert parse_older_than("24h") < datetime.now(UTC)


def test_static_assets_present_for_wheel_packaging() -> None:
    expected = {
        "index.html",
        "styles.css",
        "api.js",
        "app.js",
        "playground.js",
        "traces.js",
        "evals.js",
        "agentforge-icon.png",
        "agentforge-horizontal.png",
    }
    actual = {p.name for p in STATIC_DIR.iterdir() if p.is_file()}
    assert expected.issubset(actual)
