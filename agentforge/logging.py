"""Structured, contextual, and secure logging subsystem for agentforge.

Provides:
- Context variable tracking (session_id, user_id, agent_name, trace_id, span_id).
- ContextFilter to automatically inject context variables into log records.
- JsonFormatter and ConsoleFormatter with colorization and structured formatting.
- Automatic credential and secret redaction.
- configure_logging() helper for one-line configuration.
"""

from __future__ import annotations

import contextvars
import json
import logging
import sys
from collections.abc import Generator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any

from agentforge.audit import redact

# Context variables for automatic log correlation
_current_session_id: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "agentforge_session_id", default=None
)
_current_user_id: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "agentforge_user_id", default=None
)
_current_agent_name: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "agentforge_agent_name", default=None
)
_current_trace_id: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "agentforge_trace_id", default=None
)
_current_span_id: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "agentforge_span_id", default=None
)


def set_log_context(
    *,
    session_id: str | None = None,
    user_id: str | None = None,
    agent_name: str | None = None,
    trace_id: str | None = None,
    span_id: str | None = None,
) -> None:
    """Set logging context for the current async task / thread."""
    if session_id is not None:
        _current_session_id.set(session_id)
    if user_id is not None:
        _current_user_id.set(user_id)
    if agent_name is not None:
        _current_agent_name.set(agent_name)
    if trace_id is not None:
        _current_trace_id.set(trace_id)
    if span_id is not None:
        _current_span_id.set(span_id)


def get_log_context() -> dict[str, str | None]:
    """Retrieve active contextual attributes."""
    return {
        "session_id": _current_session_id.get(),
        "user_id": _current_user_id.get(),
        "agent_name": _current_agent_name.get(),
        "trace_id": _current_trace_id.get(),
        "span_id": _current_span_id.get(),
    }


def clear_log_context() -> None:
    """Reset contextual attributes for the current task."""
    _current_session_id.set(None)
    _current_user_id.set(None)
    _current_agent_name.set(None)
    _current_trace_id.set(None)
    _current_span_id.set(None)


@contextmanager
def log_context(
    *,
    session_id: str | None = None,
    user_id: str | None = None,
    agent_name: str | None = None,
    trace_id: str | None = None,
    span_id: str | None = None,
) -> Generator[None, None, None]:
    """Context manager for scoping log context to a specific code block."""
    tokens = []
    if session_id is not None:
        tokens.append((_current_session_id, _current_session_id.set(session_id)))
    if user_id is not None:
        tokens.append((_current_user_id, _current_user_id.set(user_id)))
    if agent_name is not None:
        tokens.append((_current_agent_name, _current_agent_name.set(agent_name)))
    if trace_id is not None:
        tokens.append((_current_trace_id, _current_trace_id.set(trace_id)))
    if span_id is not None:
        tokens.append((_current_span_id, _current_span_id.set(span_id)))

    try:
        yield
    finally:
        for var, token in reversed(tokens):
            var.reset(token)


class ContextFilter(logging.Filter):
    """Logging filter that injects active context variables into every LogRecord."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.session_id = _current_session_id.get() or "-"
        record.user_id = _current_user_id.get() or "-"
        record.agent_name = _current_agent_name.get() or "-"
        record.trace_id = _current_trace_id.get() or "-"
        record.span_id = _current_span_id.get() or "-"
        return True


class JsonFormatter(logging.Formatter):
    """Structured JSON log formatter for machine consumption, cloud loggers, and ELK/Datadog."""

    def __init__(self, redact_secrets: bool = True) -> None:
        super().__init__()
        self.redact_secrets = redact_secrets

    def format(self, record: logging.LogRecord) -> str:
        ctx = get_log_context()
        log_obj: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "process": record.process,
            "thread": record.threadName,
        }

        # Include non-empty context attributes
        for k, v in ctx.items():
            if v is not None:
                log_obj[k] = v

        if record.exc_info:
            log_obj["exception"] = self.formatException(record.exc_info)

        if hasattr(record, "extra_data") and isinstance(record.extra_data, dict):
            extra = record.extra_data
            if self.redact_secrets:
                extra = redact(extra)
            log_obj["data"] = extra

        return json.dumps(log_obj, ensure_ascii=False)


class ConsoleFormatter(logging.Formatter):
    """Clean, human-readable terminal log formatter with contextual tags and colors."""

    # ANSI Colors
    RESET = "\033[0m"
    DIM = "\033[2m"
    BLUE = "\033[34m"
    CYAN = "\033[36m"
    GREEN = "\033[32m"
    YELLOW = "\033[33m"
    RED = "\033[31m"
    BOLD_RED = "\033[1;31m"

    LEVEL_COLORS = {
        logging.DEBUG: DIM,
        logging.INFO: CYAN,
        logging.WARNING: YELLOW,
        logging.ERROR: RED,
        logging.CRITICAL: BOLD_RED,
    }

    def __init__(self, use_colors: bool = True) -> None:
        super().__init__()
        self.use_colors = use_colors and sys.stderr.isatty()

    def format(self, record: logging.LogRecord) -> str:
        asctime = datetime.fromtimestamp(record.created, tz=UTC).strftime("%H:%M:%S.%f")[:-3]
        level = record.levelname

        # Extract context
        session_id = getattr(record, "session_id", "-")
        agent_name = getattr(record, "agent_name", "-")
        trace_id = getattr(record, "trace_id", "-")

        tags = []
        if agent_name != "-":
            tags.append(f"agent:{agent_name}")
        if session_id != "-":
            # Shorten session id for readability
            short_session = session_id[:10] if len(session_id) > 10 else session_id
            tags.append(f"sess:{short_session}")
        if trace_id != "-":
            short_trace = trace_id[:8] if len(trace_id) > 8 else trace_id
            tags.append(f"trc:{short_trace}")

        tag_str = f"[{' '.join(tags)}] " if tags else ""
        msg = record.getMessage()

        if self.use_colors:
            color = self.LEVEL_COLORS.get(record.levelno, self.RESET)
            formatted = (
                f"{self.DIM}{asctime}{self.RESET} {color}[{level:<5}]{self.RESET} "
                f"{self.BLUE}{record.name}{self.RESET}: {self.DIM}{tag_str}{self.RESET}{msg}"
            )
        else:
            formatted = f"{asctime} [{level:<5}] {record.name}: {tag_str}{msg}"

        if record.exc_info:
            formatted += f"\n{self.formatException(record.exc_info)}"

        return formatted


def configure_logging(
    level: str | int = "INFO",
    *,
    json_format: bool = False,
    stream: Any = None,
    redact_secrets: bool = True,
    logger_name: str = "agentforge",
) -> logging.Logger:
    """Configure structured logging for agentforge applications.

    Args:
        level: Minimum log level ('DEBUG', 'INFO', 'WARNING', 'ERROR').
        json_format: If True, outputs JSON Lines for structured aggregators.
        stream: Output stream (defaults to sys.stderr).
        redact_secrets: If True, redacts known credential patterns from extra_data.
        logger_name: Target logger to configure (defaults to "agentforge").

    Returns:
        The configured Logger instance.
    """
    if isinstance(level, str):
        level = getattr(logging, level.upper(), logging.INFO)

    target_logger = logging.getLogger(logger_name)
    target_logger.setLevel(level)

    # Remove existing handlers to avoid duplicates
    for h in list(target_logger.handlers):
        target_logger.removeHandler(h)

    handler = logging.StreamHandler(stream or sys.stderr)
    handler.setLevel(level)
    handler.addFilter(ContextFilter())

    if json_format:
        handler.setFormatter(JsonFormatter(redact_secrets=redact_secrets))
    else:
        handler.setFormatter(ConsoleFormatter(use_colors=True))

    target_logger.addHandler(handler)
    target_logger.propagate = False
    return target_logger


# Pre-configured sub-loggers for framework subsystems
def get_logger(subsystem: str | None = None) -> logging.Logger:
    """Get a scoped agentforge logger (e.g. 'agentforge.agent', 'agentforge.tools')."""
    if not subsystem:
        return logging.getLogger("agentforge")
    if subsystem.startswith("agentforge."):
        return logging.getLogger(subsystem)
    return logging.getLogger(f"agentforge.{subsystem}")
