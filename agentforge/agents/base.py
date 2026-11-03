"""BaseAgent: identity plus the run/stream/run_sync conveniences every agent shares."""
import asyncio
import os
import re
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any

from agentforge.agents.context import InvocationContext
from agentforge.errors import ConfigurationError
from agentforge.events import Event
from agentforge.spec import (
    AgentSpec,
    ConfigCheck,
    SkillRef,
    TaskConfig,
    build_card,
    check_config,
    write_card,
)

if TYPE_CHECKING:
    from agentforge.hitl import PendingRequest
    from agentforge.runner import HumanAnswer, Runner, RunResult
    from agentforge.tasks import TaskTool

_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class BaseAgent(ABC):
    def __init__(
        self, *, name: str, description: str = "", spec: AgentSpec | None = None
    ) -> None:
        if not _NAME.match(name):
            raise ConfigurationError(
                f"Invalid agent name {name!r}: use letters, digits and '_', not starting with a digit."
            )
        self.name = name
        self.spec = spec
        # An agent without its own description falls back to the one declared in its spec.
        self.description = description or (spec.identity.description if spec else "")
        self._runner: Runner | None = None

    @abstractmethod
    def run_async(self, ctx: InvocationContext) -> AsyncIterator[Event]:
        """Yield events for one user turn. The last event must have `is_final=True`."""

    async def startup(self, *, session_service: Any) -> None:
        """Called once by the Runner before the first run (e.g. to recover jobs after a restart)."""
        return None

    # ---- SEL metadata -------------------------------------------------------------------------

    def _require_spec(self) -> AgentSpec:
        if self.spec is None:
            raise ConfigurationError(f"Agent {self.name!r} has no spec; pass spec=AgentSpec(...).")
        return self.spec

    def validate_config(
        self,
        *,
        environ: Mapping[str, str] | None = None,
        base_dir: Path | str | None = None,
        secrets_dir: Path | str | None = None,
        raise_on_error: bool = True,
    ) -> ConfigCheck:
        """Check that the env vars, secrets and files declared in `spec.config` are present.

        Call it at startup to fail fast. Reports every problem at once, names only, never values.
        Agents without a spec pass trivially.
        """
        if self.spec is None:
            return ConfigCheck()
        check = check_config(
            self.spec.config, environ=environ, base_dir=base_dir, secrets_dir=secrets_dir
        )
        if raise_on_error:
            check.raise_if_failed(self.name)
        return check

    def _task_tools(self) -> "list[TaskTool]":
        """Implemented @task functions. Subclasses with tasks override this."""
        return []

    def _skill_refs(self) -> list[SkillRef]:
        """Skills this agent carries. Subclasses with skills override this."""
        return []

    def _card_spec(self, schemas_ref: str) -> AgentSpec:
        """The spec to publish. The `tasks` and `skills` sections are generated from the code
        (the code is the source of truth). Declaring a task or skill in the spec that the agent
        does not actually have is an error."""
        spec = self._require_spec()
        update: dict[str, Any] = {}

        tasks = self._task_tools()
        if tasks:
            declared = {t.name for t in spec.tasks.task} if spec.tasks else set()
            missing = sorted(declared - {t.name for t in tasks})
            if missing:
                raise ConfigurationError(
                    f"spec.tasks declares {missing} but agent {self.name!r} has no such @task."
                )
            update["tasks"] = TaskConfig(task=[t.to_spec_task(schemas_ref) for t in tasks])

        refs = self._skill_refs()
        if refs:
            missing_skills = sorted({k.name for k in spec.skills or []} - {k.name for k in refs})
            if missing_skills:
                raise ConfigurationError(
                    f"spec.skills declares {missing_skills} but agent {self.name!r} has no such skill."
                )
            update["skills"] = refs
        return spec.model_copy(update=update) if update else spec

    def agent_card(self, *, minimal: bool = False, schemas_ref: str = "./schemas") -> dict[str, Any]:
        """The JSON-ready agent card. `schemas_ref` is the directory the task input/output
        schema paths in the card point to (see `write_agent_card`)."""
        return build_card(self._card_spec(schemas_ref), minimal=minimal)

    def write_agent_card(
        self,
        path: str | Path,
        *,
        minimal: bool = False,
        schemas_dir: str | Path | None = None,
    ) -> Path:
        """Write the card, plus one input/output JSON Schema file per @task into `schemas_dir`
        (default: `schemas/` next to the card). Card paths to them are relative to the card."""
        card_path = Path(path)
        tasks = self._task_tools()
        ref = "./schemas"
        if tasks:
            directory = Path(schemas_dir) if schemas_dir is not None else card_path.parent / "schemas"
            for t in tasks:
                t.write_schemas(directory)
            rel = os.path.relpath(directory, card_path.parent).replace(os.sep, "/")
            ref = "." if rel == "." else (rel if rel.startswith("..") else f"./{rel}")
        return write_card(self._card_spec(ref), card_path, minimal=minimal)

    # ---- conveniences: a lazily created Runner with an in-memory session store ----------------

    def _default_runner(self) -> "Runner":
        from agentforge.runner import Runner

        if self._runner is None:
            self._runner = Runner(self)
        return self._runner

    async def run(
        self, message: str, *, user_id: str = "default", session_id: str | None = None
    ) -> "RunResult":
        """Run one turn and return the final result. Pass the same `session_id` to continue a
        conversation. Raises AgentRunError if the run fails."""
        return await self._default_runner().run(message, user_id=user_id, session_id=session_id)

    def run_stream(
        self, message: str, *, user_id: str = "default", session_id: str | None = None
    ) -> AsyncIterator[Event]:
        """Like run(), but yield events as they happen."""
        return self._default_runner().run_stream(message, user_id=user_id, session_id=session_id)

    async def resume(
        self,
        responses: "Mapping[str, HumanAnswer]",
        *,
        session_id: str,
        user_id: str = "default",
    ) -> "RunResult":
        """Answer the humans' pending requests (by id) and continue a paused run."""
        return await self._default_runner().resume(
            responses, session_id=session_id, user_id=user_id
        )

    async def pending(
        self, *, session_id: str, user_id: str = "default"
    ) -> "list[PendingRequest]":
        """Requests in this session that are still waiting for a human."""
        return await self._default_runner().pending(session_id=session_id, user_id=user_id)

    def run_sync(
        self, message: str, *, user_id: str = "default", session_id: str | None = None
    ) -> "RunResult":
        """Blocking wrapper around run() for scripts. Not usable inside a running event loop."""
        return asyncio.run(self.run(message, user_id=user_id, session_id=session_id))

    def __repr__(self) -> str:
        return f"{type(self).__name__}(name={self.name!r})"
