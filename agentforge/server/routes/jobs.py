"""Background job routes.

GET  /v1/jobs           – list user's jobs
GET  /v1/jobs/{id}      – get a single job (404 for other users')
POST /v1/jobs/{id}/cancel – cancel a running job
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from agentforge.runner import Runner
from agentforge.server.auth import Principal
from agentforge.server.models import JobListOut, JobOut
from agentforge.tasks.jobs import Job, TaskManager

log = logging.getLogger("agentforge.server")


def _job_out(job: Job) -> JobOut:
    return JobOut(
        job_id=job.id,
        task=job.task,
        status=str(job.status),
        result=job.result_text,
        error=job.error,
        created_at=job.created_at,
        started_at=job.started_at,
        finished_at=job.finished_at,
        attempts=job.attempts,
    )


def make_jobs_router(runner: Runner, get_principal: Any) -> APIRouter:
    router = APIRouter(prefix="/v1/jobs", tags=["jobs"])

    def _get_task_manager() -> TaskManager | None:
        agent = runner.agent
        return getattr(agent, "_task_manager", None) or getattr(agent, "task_manager", None)

    @router.get("", summary="List background jobs (user's only)")
    async def list_jobs(
        principal: Principal = Depends(get_principal),
        limit: int = 100,
    ) -> JobListOut:
        tm = _get_task_manager()
        if tm is None:
            return JobListOut(jobs=[])
        store = tm.store
        if store is not None:
            jobs = await store.list_jobs(user_id=principal.user_id, limit=limit)
        else:
            # in-memory: filter from the manager
            all_jobs = list(tm._jobs.values())
            jobs = [j for j in all_jobs if j.user_id == principal.user_id]
            jobs = sorted(jobs, key=lambda j: j.created_at, reverse=True)[:limit]
        return JobListOut(jobs=[_job_out(j) for j in jobs])

    @router.get("/{job_id}", summary="Get a background job")
    async def get_job(
        job_id: str,
        principal: Principal = Depends(get_principal),
    ) -> JobOut:
        tm = _get_task_manager()
        if tm is None:
            raise HTTPException(status_code=404, detail="Job not found.")
        store = tm.store
        if store is not None:
            job = await store.get(job_id)
        else:
            job = tm._jobs.get(job_id)
        if job is None or job.user_id != principal.user_id:
            raise HTTPException(status_code=404, detail="Job not found.")
        return _job_out(job)

    @router.post("/{job_id}/cancel", summary="Cancel a background job")
    async def cancel_job(
        job_id: str,
        principal: Principal = Depends(get_principal),
    ) -> Any:
        tm = _get_task_manager()
        if tm is None:
            raise HTTPException(status_code=404, detail="Job not found.")
        store = tm.store
        if store is not None:
            job = await store.get(job_id)
        else:
            job = tm._jobs.get(job_id)
        if job is None or job.user_id != principal.user_id:
            raise HTTPException(status_code=404, detail="Job not found.")
        # Cancel the asyncio task if it's running in this process
        in_mem_job = tm._jobs.get(job_id)
        if in_mem_job is not None and in_mem_job._handle is not None and not in_mem_job._handle.done():
            in_mem_job._handle.cancel()
            return {"status": "cancelled", "job_id": job_id}
        if job.active:
            return {"status": "cancel_requested", "job_id": job_id}
        raise HTTPException(status_code=409, detail=f"Job is already {job.status}.")

    return router
