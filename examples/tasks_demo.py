"""Run:  python examples/tasks_demo.py   (offline: uses a scripted MockLlm)

Three kinds of task:
  * lookup_customer   - flaky dependency, safe to retry
  * drop_old_partitions - destructive, needs a human to approve
  * build_report      - slow (> 60 s), runs as a background job
"""

import asyncio
import json
import tempfile
from pathlib import Path

from agentforge import (
    Agent,
    AgentIdentity,
    AgentSpec,
    ApprovalDecision,
    EventKind,
    MockLlm,
    Specialization,
    task,
    tool_call,
)

attempts = {"n": 0}


@task(idempotent=True, retries=2, retry_delay_sec=0.1)
async def lookup_customer(customer_id: str) -> dict:
    """Look up a customer record.

    Args:
        customer_id: The customer id, e.g. C-42.
    """
    attempts["n"] += 1
    if attempts["n"] < 2:
        raise ConnectionError("upstream hiccup")  # retried automatically
    return {"id": customer_id, "plan": "pro"}


@task(requires_human_approval=True)
def drop_old_partitions(table: str, older_than_days: int) -> str:
    """Drop partitions older than N days from a table (irreversible).

    Args:
        table: Table name.
        older_than_days: Age threshold in days.
    """
    return f"dropped partitions of {table} older than {older_than_days} days"


@task(estimated_duration_sec=300)  # > 60 s, so it becomes a background job
async def build_report(quarter: str) -> dict:
    """Build the quarterly report.

    Args:
        quarter: e.g. 2026-Q3.
    """
    await asyncio.sleep(0.2)
    return {"quarter": quarter, "rows": 1280}


async def human_reviewer(request):
    print(f"   [approval requested] {request.tool}({request.arguments})")
    return ApprovalDecision(approved=True, decided_by="alice", reason="checked the retention policy")


spec = AgentSpec(
    identity=AgentIdentity(
        agent_id="org.acme.ops.data_steward.v1",
        name="Data Steward Agent",
        description="Operates on customer data and reports.",
        agent_type="Operations",
    ),
    specialization=Specialization(primary="etl_pipeline_generation"),
)


async def main() -> None:
    agent = Agent(
        model=MockLlm(
            [
                tool_call("lookup_customer", customer_id="C-42"),
                tool_call("drop_old_partitions", table="events", older_than_days=400),
                tool_call("build_report", quarter="2026-Q3"),
                "All three done.",
            ]
        ),
        name="data_steward",
        tools=[lookup_customer, drop_old_partitions, build_report],
        approval_handler=human_reviewer,
        spec=spec,
    )

    print("model-driven run:")
    async for e in agent.run_stream("do the maintenance"):
        if e.kind is EventKind.TOOL_RESULT:
            print(f" - {e.data['task']:<20} {e.data['status']:<9} attempts={e.data.get('attempts', '-')}")
    # the run returned immediately for the slow task; follow the job
    job = next(iter(agent.task_manager.list()))
    print(f"   job {job.id} is {job.status.value}")
    job = await agent.task_manager.wait(job.id, 5)
    print(f"   job finished: {job.to_dict()['status']} -> {job.result}")

    print("\ndirect call, no model (what a REST endpoint would do):")
    out = await agent.run_task("lookup_customer", {"customer_id": "C-7"})
    print(f" - {out.task}: {out.value}")

    with tempfile.TemporaryDirectory() as tmp:
        card = agent.write_agent_card(Path(tmp) / "agent_card.json")
        names = [t["name"] for t in json.loads(card.read_text())["tasks"]["task"]]
        print("\nagent card tasks:", names)
        print("schema files:", sorted(p.name for p in (Path(tmp) / "schemas").iterdir()))


asyncio.run(main())
