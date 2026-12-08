"""@task: a tool with SEL task metadata, retries, timeouts and generated JSON schemas."""

import asyncio
import json
import logging
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any, get_type_hints, overload, override

from pydantic import TypeAdapter

from agentforge.errors import TaskTimeoutError, ToolDefinitionError
from agentforge.models.base import ToolSpec
from agentforge.spec import Task
from agentforge.tools.base import ToolContext
from agentforge.tools.function_tool import FunctionTool, _strip_titles

log = logging.getLogger("agentforge")

RESERVED_NAMES = frozenset(
    {
        "get_task_status",
        "cancel_task",
        "ask_human",
        "load_skill",
        "read_skill_file",
        "save_memory",
        "search_memory",
        "forget_memory",
    }
)
ASYNC_THRESHOLD_SEC = 60  # SEL rule: a task that takes longer than this is asynchronous
_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_MAX_DELAY_SEC = 60.0


class TaskTool(FunctionTool):
    """A function the agent exposes as a SEL task. Build it with the `@task` decorator.

    `is_async` is the SEL meaning ("long-running, > 60 s"): the task runs as a background job and
    the caller immediately gets a job id. It is unrelated to whether the function is `async def`.

    Running a TaskTool through `run()` executes it directly. Human approval and background jobs
    are applied by the agent (or `Agent.run_task`), so go through those for gated tasks.
    """

    def __init__(
        self,
        func: Callable[..., Any],
        *,
        name: str | None = None,
        description: str | None = None,
        estimated_duration_sec: int | None = None,
        is_async: bool | None = None,
        requires_human_approval: bool = False,
        idempotent: bool = False,
        retries: int = 0,
        retry_delay_sec: float = 0.5,
        retry_backoff: float = 2.0,
        retry_on: tuple[type[BaseException], ...] = (Exception,),
        timeout_sec: float | None = None,
    ) -> None:
        super().__init__(
            func, name=name, description=description, requires_human_approval=requires_human_approval
        )
        if not _IDENT.match(self.name):
            raise ToolDefinitionError(
                f"Invalid task name {self.name!r}: use letters, digits and '_' (SEL task identifier)."
            )
        if self.name in RESERVED_NAMES:
            raise ToolDefinitionError(f"{self.name!r} is reserved for a built-in tool.")
        if estimated_duration_sec is not None and estimated_duration_sec <= 0:
            raise ToolDefinitionError("estimated_duration_sec must be > 0")
        if retries < 0 or retry_delay_sec < 0 or retry_backoff < 1:
            raise ToolDefinitionError("retries >= 0, retry_delay_sec >= 0 and retry_backoff >= 1 required")
        if retries > 0 and not idempotent:
            raise ToolDefinitionError(
                f"Task {self.name!r}: retries need idempotent=True (retrying a non-idempotent task "
                "can repeat its side effects)."
            )
        if timeout_sec is not None and timeout_sec <= 0:
            raise ToolDefinitionError("timeout_sec must be > 0")

        self.estimated_duration_sec = estimated_duration_sec
        self.is_async = (
            is_async
            if is_async is not None
            else (estimated_duration_sec is not None and estimated_duration_sec > ASYNC_THRESHOLD_SEC)
        )
        self.idempotent = idempotent
        self.retries = retries
        self.retry_delay_sec = retry_delay_sec
        self.retry_backoff = retry_backoff
        self.retry_on = retry_on
        self.timeout_sec = timeout_sec

    # ---- what the model sees ---------------------------------------------------------------

    @override
    def spec(self) -> ToolSpec:
        base = super().spec()  # already mentions human approval when required
        if self.is_async:
            base = base.model_copy(
                update={
                    "description": f"{base.description} Runs in the background: returns a job_id "
                    "immediately; check it later with get_task_status."
                }
            )
        return base

    # ---- execution ---------------------------------------------------------------------------

    async def run_attempts(
        self,
        arguments: dict[str, Any],
        ctx: ToolContext,
        *,
        default_timeout: float | None = None,
    ) -> Any:
        """Validate once, then run with per-attempt timeout and retries.

        Argument errors are raised immediately and never retried. `ctx.extras["attempts"]`
        records how many attempts were made.
        """
        kwargs = self.bind(arguments, ctx)
        timeout = self.timeout_sec if self.timeout_sec is not None else default_timeout
        total = self.retries + 1
        for attempt in range(1, total + 1):
            ctx.extras["attempts"] = attempt
            try:
                async with asyncio.timeout(timeout):
                    return await self.invoke(kwargs)
            except Exception as exc:
                error: Exception = exc
                if isinstance(exc, TimeoutError) and timeout is not None:
                    error = TaskTimeoutError(f"Task {self.name!r} timed out after {timeout}s")
                if attempt >= total or not isinstance(exc, self.retry_on):
                    if error is exc:
                        raise
                    raise error from exc
                delay = min(self.retry_delay_sec * self.retry_backoff ** (attempt - 1), _MAX_DELAY_SEC)
                log.warning(
                    "task %s attempt %d/%d failed (%s: %s); retrying in %.2fs",
                    self.name,
                    attempt,
                    total,
                    type(error).__name__,
                    error,
                    delay,
                )
                await asyncio.sleep(delay)
        raise AssertionError("unreachable")  # pragma: no cover

    # ---- SEL metadata and schemas ---------------------------------------------------------------

    def input_json_schema(self) -> dict[str, Any]:
        return self.spec().parameters

    def output_json_schema(self) -> dict[str, Any]:
        """JSON Schema of the return value, from the return annotation ({} if unannotated)."""
        try:
            ret = get_type_hints(self.func, include_extras=True).get("return", Any)
            return _strip_titles(TypeAdapter(ret).json_schema())  # type: ignore[no-any-return]
        except Exception:
            return {}

    def write_schemas(self, directory: str | Path) -> tuple[Path, Path]:
        """Write `<name>_input.json` and `<name>_output.json`; return both paths."""
        out = Path(directory)
        out.mkdir(parents=True, exist_ok=True)
        paths = []
        for suffix, schema in (("input", self.input_json_schema()), ("output", self.output_json_schema())):
            doc = {
                "$schema": "https://json-schema.org/draft/2020-12/schema",
                "title": f"{self.name}_{suffix}",
                **schema,
            }
            path = out / f"{self.name}_{suffix}.json"
            path.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
            paths.append(path)
        return paths[0], paths[1]

    def to_spec_task(self, schemas_ref: str = "./schemas") -> Task:
        """The SEL `Task` entry for the agent card. Schema fields point at `schemas_ref/<name>_*.json`."""
        return Task(
            name=self.name,
            description=self.description,
            is_async=self.is_async,
            input_schema=f"{schemas_ref}/{self.name}_input.json",
            output_schema=f"{schemas_ref}/{self.name}_output.json",
            estimated_duration_sec=self.estimated_duration_sec,
            requires_human_approval=self.requires_human_approval,
            idempotent=self.idempotent,
        )


@overload
def task(func: Callable[..., Any], /) -> TaskTool: ...
@overload
def task(
    *,
    name: str | None = None,
    description: str | None = None,
    estimated_duration_sec: int | None = None,
    is_async: bool | None = None,
    requires_human_approval: bool = False,
    idempotent: bool = False,
    retries: int = 0,
    retry_delay_sec: float = 0.5,
    retry_backoff: float = 2.0,
    retry_on: tuple[type[BaseException], ...] = (Exception,),
    timeout_sec: float | None = None,
) -> Callable[[Callable[..., Any]], TaskTool]: ...
def task(
    func: Callable[..., Any] | None = None,
    /,
    **options: Any,
) -> TaskTool | Callable[[Callable[..., Any]], TaskTool]:
    """Decorator: `@task` or `@task(estimated_duration_sec=120, requires_human_approval=True, ...)`.

    Options: name, description, estimated_duration_sec, is_async (default: duration > 60 s),
    requires_human_approval, idempotent, retries (needs idempotent=True), retry_delay_sec,
    retry_backoff, retry_on, timeout_sec (per attempt).
    """

    def wrap(f: Callable[..., Any]) -> TaskTool:
        return TaskTool(f, **options)

    return wrap(func) if func is not None else wrap
