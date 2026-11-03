"""Tests for agentforge structured and contextual logging subsystem."""
from __future__ import annotations

import io
import json
import logging
import pytest

from agentforge.logging import (
    ConsoleFormatter,
    ContextFilter,
    JsonFormatter,
    clear_log_context,
    configure_logging,
    get_log_context,
    log_context,
    set_log_context,
)


def test_log_context_helpers() -> None:
    clear_log_context()
    assert get_log_context()["session_id"] is None

    set_log_context(session_id="ses_123", user_id="usr_abc", agent_name="AgentX")
    ctx = get_log_context()
    assert ctx["session_id"] == "ses_123"
    assert ctx["user_id"] == "usr_abc"
    assert ctx["agent_name"] == "AgentX"

    with log_context(session_id="ses_scoped", agent_name="AgentY"):
        scoped = get_log_context()
        assert scoped["session_id"] == "ses_scoped"
        assert scoped["agent_name"] == "AgentY"
        assert scoped["user_id"] == "usr_abc"

    # Restores after exit
    restored = get_log_context()
    assert restored["session_id"] == "ses_123"
    assert restored["agent_name"] == "AgentX"

    clear_log_context()
    assert get_log_context()["session_id"] is None


def test_context_filter_injects_into_record() -> None:
    clear_log_context()
    set_log_context(session_id="s_999", trace_id="trc_777")

    record = logging.LogRecord(
        name="test_logger",
        level=logging.INFO,
        pathname=__file__,
        lineno=10,
        msg="Test message",
        args=(),
        exc_info=None,
    )

    filt = ContextFilter()
    filt.filter(record)

    assert getattr(record, "session_id") == "s_999"
    assert getattr(record, "trace_id") == "trc_777"
    clear_log_context()


def test_json_formatter_structured_output_and_redaction() -> None:
    clear_log_context()
    set_log_context(session_id="ses_json", agent_name="JsonBot")

    record = logging.LogRecord(
        name="agentforge.test",
        level=logging.WARNING,
        pathname=__file__,
        lineno=20,
        msg="Operation warning",
        args=(),
        exc_info=None,
    )
    record.extra_data = {  # type: ignore[attr-defined]
        "openai_api_key": "sk-secret12345",
        "safe_param": 42,
    }

    formatter = JsonFormatter(redact_secrets=True)
    out = formatter.format(record)
    data = json.loads(out)

    assert data["level"] == "WARNING"
    assert data["message"] == "Operation warning"
    assert data["session_id"] == "ses_json"
    assert data["agent_name"] == "JsonBot"
    assert data["data"]["openai_api_key"] == "[REDACTED]"
    assert data["data"]["safe_param"] == 42
    clear_log_context()


def test_console_formatter_output() -> None:
    clear_log_context()
    set_log_context(session_id="ses_abc12345678", agent_name="ConsoleAgent")

    record = logging.LogRecord(
        name="agentforge.agent",
        level=logging.INFO,
        pathname=__file__,
        lineno=30,
        msg="Agent started turn",
        args=(),
        exc_info=None,
    )
    ContextFilter().filter(record)

    formatter = ConsoleFormatter(use_colors=False)
    out = formatter.format(record)

    assert "[INFO ]" in out
    assert "agentforge.agent:" in out
    assert "[agent:ConsoleAgent sess:ses_abc123]" in out
    assert "Agent started turn" in out
    clear_log_context()


def test_configure_logging_integration() -> None:
    stream = io.StringIO()
    logger = configure_logging(level="INFO", json_format=True, stream=stream, logger_name="agentforge.integration")

    with log_context(session_id="ses_test_stream", agent_name="TestStream"):
        logger.info("Executing integration test message")

    stream.seek(0)
    lines = stream.getvalue().strip().split("\n")
    assert len(lines) == 1
    record_obj = json.loads(lines[0])
    assert record_obj["message"] == "Executing integration test message"
    assert record_obj["session_id"] == "ses_test_stream"
    assert record_obj["agent_name"] == "TestStream"
