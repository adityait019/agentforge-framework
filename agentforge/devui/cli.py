"""CLI entry point for ``agentforge dev``."""

from __future__ import annotations

import argparse
import asyncio
import importlib
import importlib.util
import inspect
import json
import os
import re
import sys
import threading
import webbrowser
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from agentforge.agents.base import BaseAgent
from agentforge.agents.llm_agent import Agent
from agentforge.agents.sub import AgentTool
from agentforge.agents.workflow import LoopAgent, ParallelAgent, RouterAgent, SequentialAgent
from agentforge.devui.evalstore import EvalStore
from agentforge.hitl import console_input, pause_for_human
from agentforge.runner import Runner
from agentforge.server.auth import DevAuth
from agentforge.server.config import ServerConfig
from agentforge.sessions import InMemorySessionService
from agentforge.tasks import console_approval
from agentforge.tracing import (
    DEFAULT_STORE_PATH,
    SpanStore,
    configure_content_capture,
    install_span_store,
    load_model_prices,
)

if TYPE_CHECKING:
    from fastapi import FastAPI

LOOPBACK_HOSTS: frozenset[str] = frozenset({"127.0.0.1", "localhost", "::1"})
_AUTO_SYMBOLS: tuple[str, ...] = ("app", "runner", "root_agent", "agent")


def is_loopback_host(host: str) -> bool:
    """Return True only for explicit loopback addresses (excluding ``0.0.0.0``)."""
    return host.strip().lower() in LOOPBACK_HOSTS


def load_env_file(path: str | Path) -> bool:
    """Load simple ``KEY=VALUE`` pairs from ``path`` into ``os.environ`` without overriding."""
    env_path = Path(path)
    if not env_path.is_file():
        return False
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        if "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip()
        if len(val) >= 2 and ((val[0] == val[-1] == '"') or (val[0] == val[-1] == "'")):
            val = val[1:-1]
        if key:
            os.environ.setdefault(key, val)
    return True


def _split_target(target: str) -> tuple[str, str | None]:
    """Split ``module:attr`` or ``path/to/file.py:attr``, preserving Windows drive letters."""
    if ":" not in target:
        return target, None
    # Handle Windows drive paths like C:\foo\bar.py or C:\foo\bar.py:agent
    if len(target) >= 3 and target[1] == ":" and target[2] in ("\\", "/"):
        rest = target[2:]
        if ":" in rest:
            mod_tail, attr = rest.rsplit(":", 1)
            return target[:2] + mod_tail, attr
        return target, None
    mod, attr = target.rsplit(":", 1)
    return mod, attr


def _import_target_module(mod_or_path: str) -> Any:
    cwd = str(Path.cwd())
    if cwd not in sys.path:
        sys.path.insert(0, cwd)

    candidate = Path(mod_or_path)
    if mod_or_path.endswith(".py") or candidate.is_file():
        file_path = candidate.resolve()
        if not file_path.is_file():
            raise FileNotFoundError(f"Target file not found: {file_path}")
        parent = str(file_path.parent)
        if parent not in sys.path:
            sys.path.insert(0, parent)
        mod_name = f"_agentforge_dev_target_{file_path.stem}"
        spec = importlib.util.spec_from_file_location(mod_name, file_path)
        if spec is None or spec.loader is None:
            raise ImportError(f"Cannot load module from {file_path}")
        module = importlib.util.module_from_spec(spec)
        sys.modules[mod_name] = module
        spec.loader.exec_module(module)
        return module

    return importlib.import_module(mod_or_path)


def _require_fastapi() -> type[FastAPI]:
    """Import FastAPI lazily so core CLI commands like ``traces`` work without ``[devui]``."""
    try:
        from fastapi import FastAPI
    except ImportError as exc:
        raise SystemExit(
            "fastapi is required for 'agentforge dev'. Install with: pip install 'agentforge[devui]'"
        ) from exc
    return FastAPI


def load_target(target: str) -> Any:
    """Resolve ``module[:symbol]`` or ``file.py[:symbol]`` into an Agent, Runner, or FastAPI app."""
    fastapi_cls = _require_fastapi()
    mod_or_path, symbol = _split_target(target)
    module = _import_target_module(mod_or_path)

    obj: Any = None
    if symbol is not None:
        if not hasattr(module, symbol):
            raise AttributeError(f"Module {mod_or_path!r} has no attribute {symbol!r}")
        obj = getattr(module, symbol)
    else:
        for name in _AUTO_SYMBOLS:
            if hasattr(module, name):
                obj = getattr(module, name)
                break
        if obj is None:
            raise AttributeError(
                f"Module {mod_or_path!r} does not define any of {_AUTO_SYMBOLS}; "
                "pass an explicit 'module:symbol'."
            )

    if callable(obj) and not isinstance(obj, (BaseAgent, Runner, fastapi_cls)):
        obj = obj()
        if inspect.iscoroutine(obj):
            obj = asyncio.run(obj)
        elif inspect.isawaitable(obj):

            async def _await_target(aw: Any) -> Any:
                return await aw

            obj = asyncio.run(_await_target(obj))

    if not isinstance(obj, (BaseAgent, Runner, fastapi_cls)):
        raise TypeError(
            f"Target {target!r} resolved to {type(obj).__name__!r}; "
            "expected an Agent, Runner, FastAPI app, or factory returning one."
        )
    return obj


def prepare_agent_for_dev(
    agent: BaseAgent,
    *,
    hitl_mode: Literal["pause", "keep"] = "pause",
) -> list[str]:
    """Guard against blocking console HITL handlers when running in the web console."""
    warnings: list[str] = []
    seen: set[int] = set()

    def _visit(node: BaseAgent) -> None:
        if id(node) in seen:
            return
        seen.add(id(node))

        if isinstance(node, Agent):
            replaced: list[str] = []
            blocking: list[str] = []
            if node.approval_handler is console_approval:
                if hitl_mode == "pause":
                    node.approval_handler = pause_for_human
                    replaced.append("console_approval")
                else:
                    blocking.append("console_approval")
            if node.input_handler is console_input:
                if hitl_mode == "pause":
                    node.input_handler = pause_for_human
                    replaced.append("console_input")
                else:
                    blocking.append("console_input")
            if replaced:
                warnings.append(
                    f"Agent {node.name!r} used {', '.join(replaced)}; "
                    "switched to pause_for_human for web UI HITL."
                )
            if blocking:
                warnings.append(
                    f"Agent {node.name!r} uses {', '.join(blocking)}; terminal stdin may block requests."
                )
            for t in node.tools:
                if isinstance(t, AgentTool):
                    _visit(t.agent)
        elif isinstance(node, (SequentialAgent, ParallelAgent)):
            for child in node._agents:
                _visit(child)
        elif isinstance(node, LoopAgent):
            _visit(node._agent)
        elif isinstance(node, RouterAgent):
            for child in node._agents.values():
                _visit(child)

    _visit(agent)
    return warnings


def build_dev_app(
    target: str,
    *,
    traces_db: str = DEFAULT_STORE_PATH,
    capture_content: bool = True,
    prices_path: str | None = None,
    hitl_mode: Literal["pause", "keep"] = "pause",
) -> tuple[FastAPI, list[str]]:
    """Load ``target``, configure tracing/content/prices, and build the dev FastAPI app."""
    fastapi_cls = _require_fastapi()
    from agentforge.devui.app import create_dev_app

    exporter = install_span_store(traces_db)
    configure_content_capture(enabled=capture_content)
    if prices_path:
        load_model_prices(prices_path)

    resolved = load_target(target)
    if isinstance(resolved, fastapi_cls):
        return resolved, ["Target is a pre-built FastAPI app; using its existing routes."]

    runner = (
        resolved
        if isinstance(resolved, Runner)
        else Runner(resolved, session_service=InMemorySessionService())
    )
    hitl_warnings = prepare_agent_for_dev(runner.agent, hitl_mode=hitl_mode)
    eval_store = EvalStore(Path(traces_db).with_name("evals.db"))
    app = create_dev_app(
        runner,
        auth=DevAuth(),
        config=ServerConfig(expose_error_details=True),
        span_store=exporter.store,
        eval_store=eval_store,
        runtime_meta={
            "traces_db": str(exporter.store.path),
            "hitl_warnings": hitl_warnings,
            "hitl_mode": hitl_mode,
        },
    )
    return app, hitl_warnings


def build_app_from_env() -> FastAPI:
    """Uvicorn reload factory configured via ``AGENTFORGE_DEV_CONFIG`` JSON."""
    raw = os.environ.get("AGENTFORGE_DEV_CONFIG")
    if not raw:
        raise RuntimeError("AGENTFORGE_DEV_CONFIG is not set.")
    cfg = json.loads(raw)
    if cfg.get("env_file"):
        load_env_file(cfg["env_file"])
    app, _ = build_dev_app(
        cfg["target"],
        traces_db=cfg.get("traces_db", DEFAULT_STORE_PATH),
        capture_content=cfg.get("capture_content", True),
        prices_path=cfg.get("prices"),
        hitl_mode=cfg.get("hitl_mode", "pause"),
    )
    return app


def _cmd_dev(args: argparse.Namespace) -> int:
    if not is_loopback_host(args.host) and not args.unsafe_public:
        print(
            f"Refusing to bind dev console to non-loopback host {args.host!r} "
            "(DevAuth accepts any token). Pass --unsafe-public to override.",
            file=sys.stderr,
        )
        return 2

    if args.env_file:
        load_env_file(args.env_file)
    elif Path(".env").is_file():
        load_env_file(".env")

    capture = not args.no_capture
    url = f"http://{args.host}:{args.port}/dev/"

    app: FastAPI | None = None
    if args.reload:
        os.environ["AGENTFORGE_DEV_CONFIG"] = json.dumps(
            {
                "target": args.target,
                "traces_db": args.traces_db,
                "capture_content": capture,
                "prices": args.prices,
                "hitl_mode": args.hitl_mode,
                "env_file": args.env_file or (".env" if Path(".env").is_file() else None),
            }
        )
        warnings_list: list[str] = []
    else:
        app, warnings_list = build_dev_app(
            args.target,
            traces_db=args.traces_db,
            capture_content=capture,
            prices_path=args.prices,
            hitl_mode=args.hitl_mode,
        )

    print("\n  agentforge dev console")
    print(f"  URL             : {url}")
    print(f"  Target          : {args.target}")
    print(f"  Traces DB       : {args.traces_db}")
    print(f"  Content capture : {'ON (prompts & tool results stored)' if capture else 'OFF'}")
    if args.prices:
        print(f"  Prices file     : {args.prices}")
    for w in warnings_list:
        print(f"  [warning] {w}")
    print("")

    try:
        import uvicorn
    except ImportError:
        print(
            "uvicorn is required for 'agentforge dev'. Install with: pip install 'agentforge[devui]'",
            file=sys.stderr,
        )
        return 1

    if not args.no_browser:
        timer = threading.Timer(0.8, webbrowser.open, args=(url,))
        timer.daemon = True
        timer.start()

    if args.reload:
        uvicorn.run(
            "agentforge.devui.cli:build_app_from_env",
            host=args.host,
            port=args.port,
            factory=True,
            reload=True,
        )
    else:
        assert app is not None
        uvicorn.run(app, host=args.host, port=args.port)
    return 0


def parse_older_than(spec: str) -> datetime:
    """Parse a relative age (``30m``, ``12h``, ``7d``, ``2w``) or ISO-8601 timestamp into UTC datetime."""
    raw = spec.strip()
    m = re.fullmatch(r"(\d+)\s*([smhdw])", raw.lower())
    if m:
        qty = int(m.group(1))
        unit = m.group(2)
        deltas = {
            "s": timedelta(seconds=qty),
            "m": timedelta(minutes=qty),
            "h": timedelta(hours=qty),
            "d": timedelta(days=qty),
            "w": timedelta(weeks=qty),
        }
        return datetime.now(UTC) - deltas[unit]
    dt = datetime.fromisoformat(raw)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt


def _cmd_traces_prune(args: argparse.Namespace) -> int:
    try:
        cutoff = parse_older_than(args.older_than)
    except ValueError as exc:
        print(f"Invalid --older-than value {args.older_than!r}: {exc}", file=sys.stderr)
        return 2
    store = SpanStore(args.db)
    removed = store.prune(cutoff)
    remaining = store.count_spans()
    print(
        f"Pruned {removed} span(s) older than {cutoff.isoformat()} from {store.path} ({remaining} remaining)."
    )
    return 0


def _cmd_traces_stats(args: argparse.Namespace) -> int:
    store = SpanStore(args.db)
    print(f"SpanStore: {store.path} ({store.count_spans()} span(s))")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="agentforge", description="agentforge developer CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    dev = sub.add_parser("dev", help="Launch the local developer web console")
    dev.add_argument("target", help="Target module[:symbol] or file.py[:symbol]")
    dev.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    dev.add_argument("--port", type=int, default=8787, help="Bind port (default: 8787)")
    dev.add_argument("--reload", action="store_true", help="Auto-reload on Python file changes")
    dev.add_argument("--env-file", default=None, help="Path to .env file (auto-loads .env if present)")
    dev.add_argument("--prices", default=None, help="Path to model prices JSON file")
    dev.add_argument(
        "--traces-db",
        default=DEFAULT_STORE_PATH,
        help=f"SQLite SpanStore path (default: {DEFAULT_STORE_PATH})",
    )
    dev.add_argument(
        "--hitl-mode",
        choices=["pause", "keep"],
        default="pause",
        help="Switch console_approval/console_input to pause_for_human (default: pause)",
    )
    dev.add_argument("--no-capture", action="store_true", help="Disable prompt/tool-result capture")
    dev.add_argument("--no-browser", action="store_true", help="Do not open the browser automatically")
    dev.add_argument(
        "--unsafe-public",
        action="store_true",
        help="Allow binding DevAuth server to non-loopback hosts",
    )
    dev.set_defaults(fn=_cmd_dev)

    traces = sub.add_parser("traces", help="Manage local SpanStore traces")
    traces_sub = traces.add_subparsers(dest="traces_cmd", required=True)

    prune = traces_sub.add_parser("prune", help="Delete spans older than a cutoff age")
    prune.add_argument("--older-than", default="7d", help="Relative age (e.g. 7d, 24h) or ISO timestamp")
    prune.add_argument(
        "--db", default=DEFAULT_STORE_PATH, help=f"SpanStore path (default: {DEFAULT_STORE_PATH})"
    )
    prune.set_defaults(fn=_cmd_traces_prune)

    stats = traces_sub.add_parser("stats", help="Show SpanStore span count")
    stats.add_argument(
        "--db", default=DEFAULT_STORE_PATH, help=f"SpanStore path (default: {DEFAULT_STORE_PATH})"
    )
    stats.set_defaults(fn=_cmd_traces_stats)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.fn(args))


if __name__ == "__main__":
    sys.exit(main())
