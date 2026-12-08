"""Task routes.

GET  /v1/tasks          – list available tasks
POST /v1/tasks/{name}   – run a task directly (no model); 202+Location for background jobs
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse

from agentforge._ids import new_id
from agentforge.agents.llm_agent import Agent
from agentforge.errors import UnknownTaskError
from agentforge.runner import Runner
from agentforge.server.auth import Principal
from agentforge.server.models import RunTaskRequest, RunTaskResult, TaskListOut

log = logging.getLogger("agentforge.server")


def make_tasks_router(runner: Runner, get_principal: Any, expose_error_details: bool) -> APIRouter:
    router = APIRouter(prefix="/v1/tasks", tags=["tasks"])

    @router.get("", summary="List available tasks")
    async def list_tasks(
        principal: Principal = Depends(get_principal),
    ) -> TaskListOut:
        agent = runner.agent
        tasks = agent._task_tools() if hasattr(agent, "_task_tools") else []
        return TaskListOut(tasks=[t.name for t in tasks])

    @router.post("/{task_name}", summary="Run a task directly (without the model)")
    async def run_task(
        task_name: str,
        body: RunTaskRequest,
        principal: Principal = Depends(get_principal),
    ) -> Any:
        agent = runner.agent
        if not isinstance(agent, Agent):
            raise HTTPException(status_code=400, detail="Agent does not support direct task execution.")

        # Find the task tool
        task_tools = {t.name: t for t in agent._task_tools()}
        task_tool = task_tools.get(task_name)
        if task_tool is None:
            raise HTTPException(status_code=404, detail=f"Task {task_name!r} not found.")

        session_id = body.session_id or new_id("ses_")
        try:
            result = await agent.run_task(
                task_name,
                body.arguments,
                user_id=principal.user_id,
                session_id=session_id,
            )
            # Check if result is a job dict (async task)
            if isinstance(result, dict) and "job_id" in result:
                response = JSONResponse(
                    content=RunTaskResult(job_id=result["job_id"]).model_dump(),
                    status_code=202,
                    headers={"Location": f"/v1/jobs/{result['job_id']}"},
                )
                return response
            return RunTaskResult(result=result).model_dump()
        except UnknownTaskError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except Exception as exc:
            log.exception("run_task error")
            raise HTTPException(
                status_code=500,
                detail=str(exc) if expose_error_details else "Task execution failed.",
            ) from exc

    return router
