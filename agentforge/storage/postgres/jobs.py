from datetime import datetime, timedelta

from agentforge.storage.postgres.db import PostgresDatabase
from agentforge.tasks.jobs import Job, JobList, JobStore

_COLUMNS = (
    "job_id, app_name, user_id, session_id, task, arguments, status, result_text, error, attempts, "
    "worker_id, lease_until, created_at, started_at, finished_at"
)


class PostgresJobStore(JobStore):
    """Durable background-job records with lease-based ownership (see agentforge.tasks.jobs)."""

    def __init__(self, db: PostgresDatabase) -> None:
        self._pool = db.pool

    async def save(self, job: Job) -> bool:
        r = job.to_record()
        row = await self._pool.fetchrow(
            f"INSERT INTO agentforge_jobs ({_COLUMNS}) VALUES "
            "($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14, $15) "
            "ON CONFLICT (job_id) DO UPDATE SET status = EXCLUDED.status, "
            "result_text = EXCLUDED.result_text, error = EXCLUDED.error, attempts = EXCLUDED.attempts, "
            "lease_until = EXCLUDED.lease_until, started_at = EXCLUDED.started_at, "
            "finished_at = EXCLUDED.finished_at "
            "WHERE agentforge_jobs.worker_id IS NOT DISTINCT FROM EXCLUDED.worker_id RETURNING job_id",
            r["job_id"],
            r["app_name"],
            r["user_id"],
            r["session_id"],
            r["task"],
            r["arguments"],
            r["status"],
            r["result_text"],
            r["error"],
            r["attempts"],
            r["worker_id"],
            r["lease_until"],
            r["created_at"],
            r["started_at"],
            r["finished_at"],
        )
        return row is not None

    async def get(self, job_id: str) -> Job | None:
        row = await self._pool.fetchrow(f"SELECT {_COLUMNS} FROM agentforge_jobs WHERE job_id = $1", job_id)
        return Job.from_record(dict(row)) if row else None

    async def list_jobs(self, *, user_id: str | None = None, limit: int = 100) -> JobList:
        rows = await self._pool.fetch(
            f"SELECT {_COLUMNS} FROM agentforge_jobs WHERE ($1::text IS NULL OR user_id = $1) "
            "ORDER BY created_at DESC LIMIT $2",
            user_id,
            limit,
        )
        return [Job.from_record(dict(r)) for r in rows]

    async def renew_lease(self, job_id: str, *, worker_id: str, lease_until: datetime) -> bool:
        row = await self._pool.fetchrow(
            "UPDATE agentforge_jobs SET lease_until = $3 WHERE job_id = $1 AND worker_id = $2 "
            "AND status IN ('queued', 'running') RETURNING job_id",
            job_id,
            worker_id,
            lease_until,
        )
        return row is not None

    async def claim_orphans(
        self, *, worker_id: str, now: datetime, lease_sec: float, limit: int = 20
    ) -> JobList:
        rows = await self._pool.fetch(
            "WITH orphans AS ("
            "  SELECT job_id FROM agentforge_jobs WHERE status IN ('queued', 'running') "
            "  AND (lease_until IS NULL OR lease_until < $1) ORDER BY created_at LIMIT $2 "
            "  FOR UPDATE SKIP LOCKED) "
            "UPDATE agentforge_jobs j SET worker_id = $3, lease_until = $4 FROM orphans o "
            f"WHERE j.job_id = o.job_id RETURNING {', '.join('j.' + c.strip() for c in _COLUMNS.split(','))}",
            now,
            limit,
            worker_id,
            now + timedelta(seconds=lease_sec),
        )
        return [Job.from_record(dict(r)) for r in rows]
