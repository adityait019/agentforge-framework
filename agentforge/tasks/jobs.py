"""Background jobs for long-running (is_async) tasks.

Without a `JobStore` jobs live in this process only. With one (e.g. PostgresJobStore) every state
change is saved, finished results stay readable after a restart, and a job whose worker died is
found and either re-run (idempotent tasks) or marked failed (everything else).

Ownership works by LEASE: a running job's worker renews `lease_until` every lease_sec/3. A job
whose lease has expired has no live worker, and exactly one process can claim it.
"""

import asyncio
import logging
from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any

from agentforge._ids import new_id
from agentforge.events import Event, EventKind
from agentforge.tasks.task_tool import TaskTool
from agentforge.tools import FunctionTool, ToolContext, tool
from agentforge.tools.function_tool import serialize_result

log = logging.getLogger("agentforge")


def _now() -> datetime:
    return datetime.now(UTC)


_EXPIRED = datetime.fromtimestamp(0, UTC)  # "this lease ended long ago"


class JobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


_ACTIVE = {JobStatus.QUEUED, JobStatus.RUNNING}
_ACTIVE_VALUES = {s.value for s in _ACTIVE}


@dataclass
class Job:
    id: str
    task: str
    user_id: str
    session_id: str
    app_name: str = ""
    arguments: dict[str, Any] = field(default_factory=dict)
    status: JobStatus = JobStatus.QUEUED
    created_at: datetime = field(default_factory=_now)
    started_at: datetime | None = None
    finished_at: datetime | None = None
    result: Any = None  # the Python value (this process only)
    result_text: str | None = None  # what the model sees (persisted)
    error: str | None = None
    attempts: int = 0
    worker_id: str | None = None
    lease_until: datetime | None = None
    _handle: "asyncio.Task[None] | None" = field(default=None, repr=False)
    _lost: bool = field(default=False, repr=False)
    _releasing: bool = field(default=False, repr=False)

    @property
    def active(self) -> bool:
        return self.status in _ACTIVE

    def to_dict(self) -> dict[str, Any]:
        """What the model (or an API) sees. No private fields."""
        out: dict[str, Any] = {"job_id": self.id, "task": self.task, "status": self.status.value}
        if self.status is JobStatus.SUCCEEDED:
            out["result"] = self.result_text
        if self.error:
            out["error"] = self.error
        if self.attempts > 1:
            out["attempts"] = self.attempts
        return out

    def to_record(self) -> dict[str, Any]:
        return {
            "job_id": self.id,
            "task": self.task,
            "user_id": self.user_id,
            "session_id": self.session_id,
            "app_name": self.app_name,
            "arguments": self.arguments,
            "status": self.status.value,
            "created_at": self.created_at,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "result_text": self.result_text,
            "error": self.error,
            "attempts": self.attempts,
            "worker_id": self.worker_id,
            "lease_until": self.lease_until,
        }

    @classmethod
    def from_record(cls, r: Mapping[str, Any]) -> "Job":
        return cls(
            id=r["job_id"],
            task=r["task"],
            user_id=r["user_id"],
            session_id=r["session_id"],
            app_name=r["app_name"],
            arguments=dict(r["arguments"]),
            status=JobStatus(r["status"]),
            created_at=r["created_at"],
            started_at=r["started_at"],
            finished_at=r["finished_at"],
            result_text=r["result_text"],
            error=r["error"],
            attempts=r["attempts"],
            worker_id=r["worker_id"],
            lease_until=r["lease_until"],
        )


type JobList = list[Job]  # (a method named `list` inside a class would shadow the builtin)

# ---- storage -------------------------------------------------------------------------------------


class JobStore(ABC):
    @abstractmethod
    async def save(self, job: Job) -> bool:
        """Insert or update. An update only applies if `job.worker_id` still owns the stored job:
        returns False when ownership was lost (another worker claimed it)."""

    @abstractmethod
    async def get(self, job_id: str) -> Job | None: ...

    @abstractmethod
    async def list_jobs(self, *, user_id: str | None = None, limit: int = 100) -> JobList: ...

    @abstractmethod
    async def renew_lease(self, job_id: str, *, worker_id: str, lease_until: datetime) -> bool:
        """Extend the lease. False if `worker_id` no longer owns the job."""

    @abstractmethod
    async def claim_orphans(
        self, *, worker_id: str, now: datetime, lease_sec: float, limit: int = 20
    ) -> JobList:
        """Atomically take queued/running jobs whose lease expired. Each is returned to one caller."""


class InMemoryJobStore(JobStore):
    """For tests and single-process use; has the same ownership rules as the real stores."""

    def __init__(self) -> None:
        self._rows: dict[str, dict[str, Any]] = {}

    async def save(self, job: Job) -> bool:
        cur = self._rows.get(job.id)
        if cur is not None and cur["worker_id"] != job.worker_id:
            return False
        self._rows[job.id] = job.to_record()
        return True

    async def get(self, job_id: str) -> Job | None:
        r = self._rows.get(job_id)
        return Job.from_record(r) if r else None

    async def list_jobs(self, *, user_id: str | None = None, limit: int = 100) -> JobList:
        rows = [r for r in self._rows.values() if user_id is None or r["user_id"] == user_id]
        rows.sort(key=lambda r: r["created_at"], reverse=True)
        return [Job.from_record(r) for r in rows[:limit]]

    async def renew_lease(self, job_id: str, *, worker_id: str, lease_until: datetime) -> bool:
        r = self._rows.get(job_id)
        if r is None or r["worker_id"] != worker_id:
            return False
        r["lease_until"] = lease_until
        return True

    async def claim_orphans(
        self, *, worker_id: str, now: datetime, lease_sec: float, limit: int = 20
    ) -> JobList:
        claimed: JobList = []
        for r in sorted(self._rows.values(), key=lambda r: r["created_at"]):
            if len(claimed) >= limit:
                break
            expired = r["lease_until"] is None or r["lease_until"] < now
            if r["status"] in _ACTIVE_VALUES and expired:
                r["worker_id"], r["lease_until"] = worker_id, now + timedelta(seconds=lease_sec)
                claimed.append(Job.from_record(r))
        return claimed


@dataclass
class RecoveryReport:
    rerun: list[str] = field(default_factory=list)  # idempotent jobs started again
    failed: list[str] = field(default_factory=list)  # jobs marked failed (not safe to re-run)


# ---- the manager ------------------------------------------------------------------------------------


class TaskManager:
    """Runs is_async tasks in the background and tracks them. Jobs are visible only to the user
    who started them. Jobs live in this process's event loop: use `await agent.run(...)` inside a
    long-lived loop (a server). `run_sync()` closes its loop on return and drops running jobs
    (with a `store`, they are recovered by the next process once the lease expires).
    """

    def __init__(
        self,
        *,
        max_concurrent: int = 10,
        max_finished: int = 1000,
        store: JobStore | None = None,
        worker_id: str | None = None,
        lease_sec: float = 30.0,
    ) -> None:
        self._jobs: dict[str, Job] = {}
        self._sem = asyncio.Semaphore(max_concurrent)
        self._max_finished = max_finished
        self.store = store
        self.worker_id = worker_id or new_id("wrk_")
        self.lease_sec = lease_sec
        self._releasing = False

    # ---- starting jobs -----------------------------------------------------------------------------

    def _new_job(self, task: TaskTool, arguments: dict[str, Any], ctx: ToolContext) -> Job:
        job = Job(
            id=new_id("job_"),
            task=task.name,
            user_id=ctx.user_id,
            session_id=ctx.session_id,
            app_name=ctx.app_name,
            arguments=dict(arguments),
            worker_id=self.worker_id,
            lease_until=_now() + timedelta(seconds=self.lease_sec),
        )
        self._jobs[job.id] = job
        return job

    def _start(self, job: Job, task: TaskTool, arguments: dict[str, Any], ctx: ToolContext) -> None:
        job._handle = asyncio.create_task(self._run(job, task, arguments, ctx), name=job.id)
        job._handle.add_done_callback(lambda handle: self._on_done(job, handle))

    def submit(self, task: TaskTool, arguments: dict[str, Any], ctx: ToolContext) -> Job:
        """Start a job now. In-memory only: it is not saved until it runs. Prefer `asubmit`."""
        job = self._new_job(task, arguments, ctx)
        self._start(job, task, arguments, ctx)
        return job

    async def asubmit(self, task: TaskTool, arguments: dict[str, Any], ctx: ToolContext) -> Job:
        """Save the job, THEN start it, so a job id handed to the model always exists in the store."""
        job = self._new_job(task, arguments, ctx)
        await self._persist(job)
        self._start(job, task, arguments, ctx)
        return job

    async def _persist(self, job: Job) -> bool:
        if self.store is None:
            return True
        try:
            return await self.store.save(job)
        except Exception:
            log.exception("could not save job %s", job.id)
            return True  # a storage hiccup must not kill the work itself

    async def _heartbeat(self, job: Job) -> None:
        assert self.store is not None
        while True:
            await asyncio.sleep(max(self.lease_sec / 3, 0.02))
            until = _now() + timedelta(seconds=self.lease_sec)
            try:
                still_ours = await self.store.renew_lease(job.id, worker_id=self.worker_id, lease_until=until)
            except Exception:
                log.exception("could not renew the lease of job %s", job.id)
                continue
            if not still_ours:
                log.error("job %s was claimed by another worker; stopping it here", job.id)
                job._lost = True
                if job._handle is not None:
                    job._handle.cancel()
                return
            job.lease_until = until

    async def _run(self, job: Job, task: TaskTool, arguments: dict[str, Any], ctx: ToolContext) -> None:
        heartbeat: asyncio.Task[None] | None = None
        try:
            async with self._sem:
                job.status, job.started_at = JobStatus.RUNNING, _now()
                await self._persist(job)
                if self.store is not None:
                    heartbeat = asyncio.create_task(self._heartbeat(job))
                job.result = await task.run_attempts(arguments, ctx)
                job.result_text = serialize_result(job.result)
                job.status = JobStatus.SUCCEEDED
        except asyncio.CancelledError:
            if job._lost:
                pass  # someone else owns the job now; leave its record alone
            elif self._releasing or job._releasing:
                job.lease_until = _EXPIRED  # let another worker pick it up
            else:
                job.status = JobStatus.CANCELLED
            raise
        except Exception as exc:
            log.exception("job %s (task %s) failed", job.id, job.task)
            job.status = JobStatus.FAILED
            job.error = f"{type(exc).__name__}: {exc}"
        finally:
            if heartbeat is not None:
                heartbeat.cancel()
            job.attempts = int(ctx.extras.get("attempts", job.attempts))
            if not job.active:
                job.finished_at = _now()
            if not job._lost and not await self._persist(job):
                log.error("job %s: lost ownership before the final save", job.id)
            self._prune()

    def _on_done(self, job: Job, handle: "asyncio.Task[None]") -> None:
        # A task cancelled before its first step never enters _run(), so close it out here.
        if handle.cancelled() and job.active and not (self._releasing or job._releasing or job._lost):
            job.status = JobStatus.CANCELLED
            job.finished_at = _now()
            if self.store is not None:
                asyncio.ensure_future(self._persist(job))
            self._prune()

    # ---- looking at jobs ---------------------------------------------------------------------------------

    def get(self, job_id: str, *, user_id: str | None = None) -> Job | None:
        """Jobs this process knows about (synchronous). Use `find` to also see stored jobs."""
        job = self._jobs.get(job_id)
        if job is None or (user_id is not None and job.user_id != user_id):
            return None
        return job

    def list(self, *, user_id: str | None = None) -> JobList:
        return [j for j in self._jobs.values() if user_id is None or j.user_id == user_id]

    async def find(self, job_id: str, *, user_id: str | None = None) -> Job | None:
        """This process's job, or else the stored one (finished before a restart, or on another worker)."""
        local = self.get(job_id, user_id=user_id)
        if local is not None or self.store is None:
            return local
        stored = await self.store.get(job_id)
        return stored if stored and (user_id is None or stored.user_id == user_id) else None

    async def alist(self, *, user_id: str | None = None) -> JobList:
        merged = {j.id: j for j in self.list(user_id=user_id)}
        if self.store is not None:
            for j in await self.store.list_jobs(user_id=user_id):
                merged.setdefault(j.id, j)
        return sorted(merged.values(), key=lambda j: j.created_at)

    def cancel(self, job_id: str, *, user_id: str | None = None) -> bool:
        """Request cancellation of a job running in THIS process."""
        job = self.get(job_id, user_id=user_id)
        if job is None or not job.active or job._handle is None:
            return False
        job._handle.cancel()
        return True

    async def wait(self, job_id: str, timeout_sec: float | None = None) -> Job | None:
        """Wait until the job finishes (or `timeout_sec` passes) and return it."""
        job = self._jobs.get(job_id)
        if job is not None and job._handle is not None:
            await asyncio.wait({job._handle}, timeout=timeout_sec)
        return job

    # ---- restart handling ---------------------------------------------------------------------------

    async def recover(
        self,
        tasks: Mapping[str, TaskTool],
        *,
        context_for: Callable[[Job], Awaitable[ToolContext]],
        rerun_idempotent: bool = True,
    ) -> RecoveryReport:
        """Take over jobs whose worker died. Idempotent tasks are run again from the start;
        everything else is marked failed (re-running could repeat its side effects)."""
        report = RecoveryReport()
        if self.store is None:
            return report
        claimed = await self.store.claim_orphans(
            worker_id=self.worker_id, now=_now(), lease_sec=self.lease_sec
        )
        for job in claimed:
            task = tasks.get(job.task)
            if rerun_idempotent and task is not None and task.idempotent:
                job.status, job.error, job.worker_id = JobStatus.QUEUED, None, self.worker_id
                self._jobs[job.id] = job
                await self._persist(job)
                self._start(job, task, job.arguments, await context_for(job))
                report.rerun.append(job.id)
            else:
                why = "not safe to re-run" if task is not None else "its task no longer exists"
                job.status, job.worker_id = JobStatus.FAILED, self.worker_id
                job.error = f"interrupted: the worker running this job stopped, and it is {why}"
                job.finished_at = _now()
                await self._persist(job)
                report.failed.append(job.id)
        return report

    async def shutdown(self, *, release: bool = False) -> None:
        """Stop local jobs. By default they are marked cancelled. With `release=True` they are left
        unfinished with an expired lease, so another worker re-runs them (rolling deploys)."""
        self._releasing = release
        handles = [j._handle for j in self._jobs.values() if j.active and j._handle is not None]
        for h in handles:
            h.cancel()
        await asyncio.gather(*handles, return_exceptions=True)
        self._releasing = False

    def _prune(self) -> None:
        finished = [j for j in self._jobs.values() if not j.active]
        for job in sorted(finished, key=lambda j: j.created_at)[: max(0, len(finished) - self._max_finished)]:
            del self._jobs[job.id]


def make_job_tools(manager: TaskManager) -> list[FunctionTool]:
    """Built-in tools the model uses to follow its background jobs."""

    @tool
    async def get_task_status(job_id: str, ctx: ToolContext) -> dict[str, Any]:
        """Check the status and result of a background task started earlier.

        Args:
            job_id: The job_id returned when the task was started.
        """
        job = await manager.find(job_id, user_id=ctx.user_id)
        return job.to_dict() if job else {"job_id": job_id, "status": "not_found"}

    @tool
    async def cancel_task(job_id: str, ctx: ToolContext) -> dict[str, Any]:
        """Cancel a background task that is still queued or running.

        Args:
            job_id: The job_id returned when the task was started.
        """
        return {"job_id": job_id, "cancel_requested": manager.cancel(job_id, user_id=ctx.user_id)}

    return [get_task_status, cancel_task]


__all__ = [
    "Event",
    "EventKind",
    "InMemoryJobStore",
    "Job",
    "JobStatus",
    "JobStore",
    "RecoveryReport",
    "Sequence",
    "TaskManager",
    "make_job_tools",
]
