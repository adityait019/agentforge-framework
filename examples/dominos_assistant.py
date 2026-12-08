"""Domino's order assistant: every agentforge feature, on your Azure OpenAI deployment.

    python examples/dominos_assistant.py                 # approvals/questions are asked inline (default)
    python examples/dominos_assistant.py --mode pause    # runs PAUSE, then you answer and they resume
    python examples/dominos_assistant.py --verbose       # print every event in full

Storage (default: in-memory, gone when you exit):
    docker compose up -d                                 # Postgres+pgvector and Redis, see docker-compose.yml
    python examples/dominos_assistant.py --storage postgres --embedder hash
    python examples/dominos_assistant.py --storage postgres --embedder ollama
        (local; first run: ollama pull nomic-embed-text)
    python examples/dominos_assistant.py --storage postgres --embedder huggingface
        (local; pip install sentence-transformers; downloads the model on first use)
    python examples/dominos_assistant.py --storage redis          # sessions only
  Postgres keeps sessions, an audit log, background jobs and long-term memory. Quit the program in
  the middle of a refund approval (--mode pause), start it again, and the question is still waiting.

Needs: pip install -e ".[litellm]" python-dotenv, and a .env (or real environment) with
    DEPLOYMENT_NAME, AZURE_API_KEY, AZURE_API_BASE, AZURE_API_VERSION

In this demo YOU play three roles: the customer, the store manager who approves risky actions,
and the person Eva asks questions. In a real system those would be different people and screens.

Things to try (type these at the prompt):
    where is order A-100?                   plain tool + session state            (/state shows it)
    show me the pizza menu                  retries: the first menu call fails, then succeeds
    refund Rs 100 on order A-100            below the limit: no human involved
    refund Rs 600 on order A-101            over Rs 500: approval policy -> you can approve/deny/EDIT
    the pizza on A-101 arrived cold         Eva loads the refund-policy SKILL, reads its matrix, and
                                            works out the refund from the written rules (/skills)
    I like thin crust and no onions         with --embedder: Eva remembers it (try /memory, restart, ask
                                            "what do I usually order?")
    cancel my order                         Eva asks WHICH order (ask_human), then approval is needed
    run the sales report for 2026-10-15     long task: runs in the background, keep chatting
    /jobs  /skills  /state  /card  /pending  /sessions  /memory  /forget  /audit  /verbose  /help  /quit
"""

import argparse
import asyncio
import json
import os
import sys
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

from agentforge import (
    Agent,
    AgentIdentity,
    AgentSpec,
    ApprovalBroker,
    ApprovalDecision,
    ApprovalRequest,
    AuditLog,
    BaseMemory,
    BaseSessionService,
    Capabilities,
    ConfigurationError,
    EmbeddingConfig,
    EventKind,
    InMemoryMemory,
    InputBroker,
    InputRequest,
    InputResponse,
    JobStore,
    LlmConfig,
    PrimarySpecialization,
    Runner,
    Specialization,
    TaskManager,
    ToolContext,
    agentforgeError,
    check_config,
    pause_for_human,
    task,
    tool,
)
from agentforge.sessions import InMemorySessionService
from agentforge.spec import Config, Ownership, SemanticVersioning
from agentforge.spec.schema import ReleaseStatus

load_dotenv(override=True)
APP_NAME = "dominos"
SKILLS_DIR = Path(__file__).resolve().parent / "skills"  # refund-policy/, reply-style/


# settings=LlmSettings()
# model_config=settings.to_llm_config()
# ----------------------------------------------------------------------------------------------
# Fake store data (stands in for your real order system)
# ----------------------------------------------------------------------------------------------


def fresh_orders() -> dict[str, dict[str, Any]]:
    return {
        "A-100": {
            "status": "shipped",
            "eta_days": 2,
            "total": 649.0,
            "items": ["Margherita (M)", "Garlic Bread"],
        },
        "A-101": {
            "status": "delivered",
            "eta_days": 0,
            "total": 1249.0,
            "items": ["Peppy Paneer (L)", "Choco Lava Cake", "Coke 750ml"],
        },
        "A-102": {
            "status": "preparing",
            "eta_days": 1,
            "total": 899.0,
            "items": ["Farmhouse (L)", "Pepsi 750ml"],
        },
    }


ORDERS = fresh_orders()
REFUNDS: list[dict[str, Any]] = []
_menu_service = {"calls": 0}
REPORT_SECONDS = 8.0  # how long the fake sales report takes (it runs in the background)
REFUND_APPROVAL_LIMIT = 500.0


def reset_store() -> None:
    ORDERS.clear()
    ORDERS.update(fresh_orders())
    REFUNDS.clear()
    _menu_service["calls"] = 0


# ----------------------------------------------------------------------------------------------
# Tools and tasks
# ----------------------------------------------------------------------------------------------


@tool
def get_order_status(order_id: str, ctx: ToolContext) -> dict[str, Any]:
    """Look up the status of an order.

    Args:
        order_id: The order id, for example A-100.
    """
    ctx.state["last_order"] = order_id.upper()  # session state survives across turns
    order = ORDERS.get(order_id.upper())
    if order is None:
        return {"order_id": order_id, "status": "not_found"}
    return {"order_id": order_id.upper(), **order}


@task(idempotent=True, retries=2, retry_delay_sec=0.3)  # safe to retry, so it is retried
async def get_menu(category: str = "all") -> dict[str, Any]:
    """Get today's menu, optionally for one category: pizza, sides, desserts or drinks.

    Args:
        category: One of pizza, sides, desserts, drinks, or all.
    """
    _menu_service["calls"] += 1
    if _menu_service["calls"] == 1:
        raise ConnectionError("menu service timed out")  # first call fails on purpose
    menu = {
        "pizza": {"Margherita": 249, "Farmhouse": 399, "Peppy Paneer": 449},
        "sides": {"Garlic Bread": 149, "Stuffed Garlic Bread": 189},
        "desserts": {"Choco Lava Cake": 109},
        "drinks": {"Coke 750ml": 99, "Pepsi 750ml": 99},
    }
    return menu if category == "all" else {category: menu.get(category, {})}


@tool
def refund_order(order_id: str, amount: float) -> dict[str, Any]:
    """Refund part or all of an order to the customer's original payment method.

    Args:
        order_id: The order id, for example A-101.
        amount: Refund amount in rupees. Cannot exceed the order total.
    """
    order = ORDERS.get(order_id.upper())
    if order is None:
        raise ValueError(f"order {order_id} does not exist")
    if not 0 < amount <= order["total"]:
        raise ValueError(f"amount must be between 0 and {order['total']} for {order_id}")
    REFUNDS.append({"order_id": order_id.upper(), "amount": amount})
    return {"order_id": order_id.upper(), "refunded": amount, "status": "refund_initiated"}


def approval_policy(tool_name: str, arguments: dict[str, Any], ctx: ToolContext) -> bool | str:
    """Decide per call whether a human must approve. Return False, True, or a reason string."""
    if tool_name == "refund_order" and float(arguments.get("amount", 0)) > REFUND_APPROVAL_LIMIT:
        return f"refunds above Rs {REFUND_APPROVAL_LIMIT:,.0f} need manager approval"
    return False


@task(requires_human_approval=True)  # always needs a human, whatever the arguments
def cancel_order(order_id: str, reason: str) -> dict[str, Any]:
    """Cancel an order that has not been dispatched yet.

    Args:
        order_id: The order id, for example A-102.
        reason: Why the customer wants to cancel.
    """
    order = ORDERS.get(order_id.upper())
    if order is None:
        raise ValueError(f"order {order_id} does not exist")
    if order["status"] != "preparing":
        raise ValueError(f"order is {order['status']}; only orders being prepared can be cancelled")
    order["status"] = "cancelled"
    return {"order_id": order_id.upper(), "status": "cancelled", "reason": reason}


@task(estimated_duration_sec=120, idempotent=True)  # > 60 s, so it runs as a background job
async def generate_sales_report(day: str) -> dict[str, Any]:
    """Build the store's sales report for one day. Slow: runs in the background.

    Args:
        day: The date, formatted YYYY-MM-DD.
    """
    await asyncio.sleep(REPORT_SECONDS)
    return {"day": day, "orders": 184, "revenue": 151_320.0, "top_item": "Peppy Paneer (L)"}


# ----------------------------------------------------------------------------------------------
# Agent metadata (the SEL spec). Names only: values come from the environment.
# ----------------------------------------------------------------------------------------------

SPEC = AgentSpec(
    identity=AgentIdentity(
        agent_id="org.dominos_demo.support.eva_order_assistant.v1",
        name="Eva Order Assistant",
        short_name="Eva",
        description="Answers pizza order questions, handles refunds and cancellations with approval.",
        agent_type="Support",
    ),
    # The taxonomy is SDLC-oriented; this is the closest fit for "interpret what the user wants".
    specialization=Specialization(primary=PrimarySpecialization.REQUIREMENT_INTERPRETATION),
    capabilities=Capabilities(languages=["English"], frameworks=["agentforge"], platforms=["CLI"]),
    ownership=Ownership(org="Example Org", creator="Your Name"),  # <- edit me
    versioning=SemanticVersioning(version="0.1.0", status=ReleaseStatus.ALPHA),
    config=Config(
        env_vars=["DEPLOYMENT_NAME", "AZURE_API_BASE", "AZURE_API_VERSION"],
        secrets=["AZURE_API_KEY"],
    ),
)

INSTRUCTION = """
You are Eva, a concise, friendly assistant for Domino's pizza orders.

Rules:
- Use your tools for facts. Never invent order details, prices or statuses.
- If you need something from the customer (which order, a reason, a choice), call ask_human
  instead of guessing.
- Company policy lives in your skills, not in this prompt. Load the relevant skill before acting.
- Slow jobs return a job_id and keep running in the background. Tell the user, and use
  get_task_status when they ask how it is going.
"""


def startup_problems(environ: dict[str, str] | None = None) -> list[str]:
    """What the spec says we need but the environment lacks (names only, never values)."""
    return check_config(SPEC.config, environ=environ).problems()


def azure_llm_config() -> LlmConfig:
    return LlmConfig(
        provider="custom_azure",
        model=f"azure/{os.environ['DEPLOYMENT_NAME']}",
        api_key_env="AZURE_API_KEY",  # the NAME of the variable; the key itself is never stored
        api_base=os.environ["AZURE_API_BASE"],
        temperature=0.2,
        extra={"api_version": os.environ["AZURE_API_VERSION"]},
    )


# ----------------------------------------------------------------------------------------------
# Wiring
# ----------------------------------------------------------------------------------------------


@dataclass
class Storage:
    """Where sessions, the audit trail, jobs and memories live."""

    sessions: BaseSessionService
    description: str = "in-memory (lost when the program exits)"
    audit: AuditLog | None = None
    job_store: JobStore | None = None
    memory: BaseMemory | None = None
    min_score: float = 0.35  # how similar a memory must be to be recalled (depends on the embedder)
    closers: list[Callable[[], Awaitable[None]]] = field(default_factory=list)

    async def close(self) -> None:
        for closer in reversed(self.closers):
            await closer()


EMBEDDERS: dict[str, dict[str, Any]] = {
    # local, no account: needs `ollama pull nomic-embed-text`. These models want prefixes.
    "ollama": {
        "provider": "ollama",
        "model": "mxbai-embed-large:latest",
        "query_prefix": "search_query: ",
        "document_prefix": "search_document: ",
    },
    # local, no account: downloads the model from Hugging Face on first use
    "huggingface": {"provider": "sentence-transformers", "model": "BAAI/bge-small-en-v1.5"},
    # cloud: any LiteLLM embedding model; the key is read from the env var NAMED by EMBEDDING_API_KEY_ENV
    "litellm": {
        "provider": "litellm",
        "model": "openai/text-embedding-3-small",
        "api_key_env": "OPENAI_API_KEY",
    },
    # offline and NOT semantic (word overlap only): for trying things out without any model
    "hash": {"provider": "hash", "model": "hash", "dimensions": 256},
}


def embedding_config(kind: str, model: str | None = None, environ: Any = None) -> EmbeddingConfig:
    env = os.environ if environ is None else environ
    cfg = dict(EMBEDDERS[kind])
    if model:
        cfg["model"] = model
        if kind == "ollama" and not model.startswith("nomic"):
            cfg.pop("query_prefix")  # only nomic models use these prefixes
            cfg.pop("document_prefix")
    if kind == "ollama" and env.get("OLLAMA_BASE_URL"):
        cfg["api_base"] = env["OLLAMA_BASE_URL"]
    if kind == "litellm" and env.get("EMBEDDING_API_KEY_ENV"):
        cfg["api_key_env"] = env["EMBEDDING_API_KEY_ENV"]
    return EmbeddingConfig(**cfg)


async def open_storage(
    kind: str = "memory",
    *,
    embedder: str | None = None,
    embedding_model: str | None = None,
    environ: Any = None,
) -> Storage:
    """Connect to the chosen storage. Drivers are imported only when used, so the default mode
    needs nothing installed."""
    env = os.environ if environ is None else environ
    embed = embedding_config(embedder, embedding_model, env).build() if embedder else None
    min_score = 0.2 if embedder == "hash" else 0.35

    if kind == "memory":
        return Storage(
            InMemorySessionService(), memory=InMemoryMemory(embed) if embed else None, min_score=min_score
        )

    if kind == "redis":
        from agentforge.storage.redis_sessions import RedisSessionService

        url = env.get("REDIS_URL", "redis://localhost:6379/0")
        svc = RedisSessionService.from_url(
            url, prefix=env.get("REDIS_PREFIX", "agentforge"), ttl_sec=7 * 86400
        )
        note = " + in-process memory (NOT persistent: memory needs --storage postgres)" if embed else ""
        storage = Storage(
            svc,
            description=f"Redis sessions at {url}, 7-day expiry{note}",
            memory=InMemoryMemory(embed) if embed else None,
            min_score=min_score,
        )
        storage.closers.append(svc.close)
        return storage

    if kind == "postgres":
        from agentforge.storage.postgres import (
            PgVectorMemory,
            PostgresAuditLog,
            PostgresDatabase,
            PostgresJobStore,
            PostgresSessionService,
        )

        dsn = env.get("DATABASE_URL")
        if not dsn:
            raise ConfigurationError(
                "set DATABASE_URL, e.g. postgresql://agentforge:agentforge@localhost:5432/agentforge"
            )
        db = await PostgresDatabase.connect(dsn)
        try:
            await db.migrate(embedding_dimensions=await embed.dimensions() if embed else None)
            memory = await PgVectorMemory.create(db, embed) if embed else None
        except BaseException:
            await db.close()
            raise
        storage = Storage(
            PostgresSessionService(db),
            audit=PostgresAuditLog(db),
            job_store=PostgresJobStore(db),
            memory=memory,
            min_score=min_score,
            description="Postgres: sessions, audit log, background jobs"
            + (" and pgvector memory" if memory else ""),
        )
        storage.closers.append(db.close)
        return storage

    raise ConfigurationError(f"unknown storage {kind!r}; choose memory, redis or postgres")


@dataclass
class Bot:
    agent: Agent
    runner: Runner
    sessions: BaseSessionService
    mode: str
    approvals: ApprovalBroker | None  # "wait" mode: the run waits here for your answer
    questions: InputBroker | None
    storage: Storage


def build_bot(mode: str = "wait", llm: Any = None, *, storage: Storage | None = None) -> Bot:
    """`mode="wait"`: the run stays alive while you answer. `mode="pause"`: the run STOPS and
    is resumed later. `llm` lets tests inject a scripted model instead of Azure."""
    storage = storage or Storage(InMemorySessionService())
    approvals = questions = None
    if mode == "wait":
        approvals, questions = ApprovalBroker(), InputBroker()
        approval_handler: Any = approvals
        input_handler: Any = questions
    else:
        approval_handler = input_handler = pause_for_human

    agent = Agent(
        model=llm or azure_llm_config(),
        name="Eva",
        description="A helpful assistant for Domino's orders.",
        instruction=INSTRUCTION,
        tools=[get_order_status, get_menu, refund_order, cancel_order, generate_sales_report],
        approval_handler=approval_handler,
        approval_policy=approval_policy,
        input_handler=input_handler,  # gives the model an `ask_human` tool
        skills=SKILLS_DIR,  # gives it load_skill / read_skill_file and a catalog of skills
        memory=storage.memory,  # save_memory / search_memory / forget_memory, per customer
        auto_recall=3 if storage.memory else 0,  # the 3 most relevant memories go in front of every turn
        memory_min_score=storage.min_score,
        task_manager=TaskManager(store=storage.job_store),  # with a store, jobs survive a restart
        spec=SPEC,
        max_steps=8,
        tool_timeout_sec=30,
    )
    runner = Runner(
        agent,
        app_name=APP_NAME,
        session_service=storage.sessions,
        audit_log=storage.audit,
        validate_config=True,
    )
    return Bot(agent, runner, storage.sessions, mode, approvals, questions, storage)


def build_agent(mode: str = "pause", llm: Any = None, *, storage: Storage | None = None) -> Agent:
    """Build and return Eva as a standalone Agent instance.

    Default mode is 'pause' which pauses for human approval or questions,
    making it suitable for REST and WebSocket servers.
    """
    return build_bot(mode=mode, llm=llm, storage=storage).agent


# ----------------------------------------------------------------------------------------------
# Printing
# ----------------------------------------------------------------------------------------------


def _short(text: str, n: int = 160) -> str:
    text = " ".join(text.split())
    return text if len(text) <= n else text[: n - 3] + "..."


def print_event(event: Any, verbose: bool = False) -> None:
    if verbose:
        return print_event_verbose(event)
    data = event.data or {}
    match event.kind:
        case EventKind.MESSAGE:
            print(f"\nEva: {event.text}\n")
        case EventKind.TOOL_CALL:
            for call in event.message.tool_calls:
                print(f"  [tool]     {call.name}({json.dumps(call.arguments)})")
        case EventKind.TOOL_RESULT:
            if event.error:
                print(f"  [failed]   {_short(event.error)}")
            elif event.message.name in ("load_skill", "read_skill_file"):
                pass  # the [skill] line below already says what was read
            else:
                tries = f"  (after {data['attempts']} attempts)" if data.get("attempts", 1) > 1 else ""
                print(f"  [result]   {_short(event.text)}{tries}")
        case EventKind.APPROVAL_REQUEST:
            print(f"  [approval] needed for {data['tool']}: {data['reason']}")
        case EventKind.APPROVAL_DECISION:
            edited = "  (arguments edited)" if data.get("edited_arguments") else ""
            verdict = "approved" if data["approved"] else f"denied ({data.get('reason') or 'no reason'})"
            print(f"  [decision] {verdict}{edited}")
        case EventKind.MEMORY_SAVED:
            print(f"  [memory]   {'already knew that' if data['duplicate'] else 'saved a note about you'}")
        case EventKind.MEMORY_RECALLED:
            print(f"  [memory]   recalled {len(data['memory_ids'])} note(s) ({data['source']})")
        case EventKind.SKILL_LOADED:
            print(f"  [skill]    loaded {data['skill']} (sha256 {data['sha256'][:10]}...)")
        case EventKind.SKILL_FILE_READ:
            print(f"  [skill]    read {data['skill']}/{data['path']}")
        case EventKind.INPUT_RESPONSE:
            print(f"  [answer]   {'(declined)' if data.get('declined') else data.get('answer')}")
        case EventKind.INTERRUPT:
            print(f"  [paused]   waiting for a human on {len(data.get('pending', []))} request(s)")
        case EventKind.ERROR:
            print(f"\n  [error]    {event.error}\n")
        case _:
            pass


def print_event_verbose(event: Any) -> None:
    print("\n" + "=" * 65)
    print(f"EVENT TYPE : {event.kind.value}")
    print(f"AUTHOR     : {event.author}")
    print(f"EVENT ID   : {event.id}")
    print(f"FINAL      : {event.is_final}")

    if event.kind == EventKind.MESSAGE:
        print(f"AGENT MESSAGE:\n{event.text}")
    elif event.kind == EventKind.TOOL_CALL:
        print("AGENT REQUESTED TOOL CALL(S):")
        for call in event.message.tool_calls:
            print(f"  Tool name : {call.name}")
            print(f"  Arguments : {json.dumps(call.arguments, indent=2)}")
            print(f"  Call ID   : {call.id}")
    elif event.kind == EventKind.TOOL_RESULT:
        print(f"TOOL RESULT:\n{event.text}")
        if event.error:
            print(f"TOOL ERROR: {event.error}")
    elif event.kind == EventKind.ERROR:
        print(f"AGENT ERROR: {event.error}")

    if event.data:
        print(f"DATA       : {json.dumps(event.data, indent=2, default=str)}")
    if event.usage:
        print(f"TOKEN USAGE: {event.usage}")


# ----------------------------------------------------------------------------------------------
# Talking to the human. Input runs in a thread so the event loop (and background jobs) keep going.
# ----------------------------------------------------------------------------------------------


async def ask(prompt: str) -> str:
    return await asyncio.to_thread(input, prompt)


async def prompt_approval(req: ApprovalRequest) -> ApprovalDecision:
    print("\n  +-- APPROVAL NEEDED " + "-" * 42)
    print(f"  | action   : {req.tool}")
    print(f"  | why      : {req.reason}")
    print(f"  | arguments: {json.dumps(req.arguments)}")
    while True:
        answer = (await ask("  | approve? [y]es / [n]o / [e]dit arguments  (Enter = no): ")).strip().lower()
        if answer in ("y", "yes"):
            return ApprovalDecision(approved=True, decided_by="console")
        if answer in ("", "n", "no"):
            reason = (await ask("  | reason for declining (optional): ")).strip() or None
            return ApprovalDecision(approved=False, reason=reason, decided_by="console")
        if answer in ("e", "edit"):
            raw = (await ask('  | JSON with only the fields to change, e.g. {"amount": 300}: ')).strip()
            try:
                changes = json.loads(raw)
                if not isinstance(changes, dict):
                    raise ValueError
            except ValueError:
                print("  | that is not a JSON object; try again")
                continue
            return ApprovalDecision(
                approved=True, decided_by="console", edited_arguments={**req.arguments, **changes}
            )


async def prompt_input(req: InputRequest) -> InputResponse:
    print(f"\n  Eva asks: {req.question}")
    if req.options:
        print("  options : " + " / ".join(req.options))
    answer = (await ask("  you> ")).strip()
    if not answer:
        return InputResponse(declined=True, reason="no answer given", answered_by="console")
    return InputResponse(answer=answer, answered_by="console")


# ----------------------------------------------------------------------------------------------
# One conversation turn
# ----------------------------------------------------------------------------------------------


async def consume(stream: Any, bot: Bot, *, verbose: bool) -> bool:
    """Print events as they arrive. In "wait" mode, answer approval/question requests right
    here (the run is waiting for us). Returns True if the run PAUSED."""
    last = None
    async for event in stream:
        print_event(event, verbose)
        last = event
        if bot.mode != "wait":
            continue
        if event.kind is EventKind.APPROVAL_REQUEST and bot.approvals is not None:
            req = ApprovalRequest.model_validate(event.data)
            d = await prompt_approval(req)
            bot.approvals.resolve(
                req.id,
                d.approved,
                reason=d.reason,
                decided_by=d.decided_by,
                edited_arguments=d.edited_arguments,
            )
        elif event.kind is EventKind.INPUT_REQUEST and bot.questions is not None:
            ireq = InputRequest.model_validate(event.data)
            r = await prompt_input(ireq)
            bot.questions.resolve(
                ireq.id, r.answer, answered_by=r.answered_by, declined=r.declined, reason=r.reason
            )
    return last is not None and last.kind is EventKind.INTERRUPT


async def settle(bot: Bot, user: str, session: str, *, verbose: bool) -> None:
    """Finish whatever an earlier run left open: close a turn that was cut off by a crash, and ask
    the humans for any approval or answer that is still waiting, then resume."""
    if await bot.runner.needs_recovery(user_id=user, session_id=session):
        print("  [recover]  the last turn was cut off by a restart; closing it first")
        await consume(bot.runner.resume_stream({}, session_id=session, user_id=user), bot, verbose=verbose)
    while pending := await bot.runner.pending(user_id=user, session_id=session):
        answers: dict[str, Any] = {}
        for p in pending:
            if p.kind == "approval":
                answers[p.id] = await prompt_approval(ApprovalRequest.model_validate(p.data))
            else:
                answers[p.id] = await prompt_input(InputRequest.model_validate(p.data))
        stream = bot.runner.resume_stream(answers, session_id=session, user_id=user)
        await consume(stream, bot, verbose=verbose)


async def chat_turn(bot: Bot, message: str, user: str, session: str, *, verbose: bool) -> None:
    await settle(bot, user, session, verbose=verbose)  # e.g. left over from an interrupted turn
    stream = bot.runner.run_stream(message, user_id=user, session_id=session)
    await consume(stream, bot, verbose=verbose)
    await settle(bot, user, session, verbose=verbose)  # "pause" mode: answer, then resume


# ----------------------------------------------------------------------------------------------
# Slash commands and the chat loop
# ----------------------------------------------------------------------------------------------

HELP = """  /jobs      background jobs and their status
  /skills    the skills Eva can load (name, version, digest)
  /state     what Eva remembers in this session (tool state)
  /sessions  your conversations in the store
  /memory    what Eva remembers about you across conversations
  /forget    erase everything Eva remembers about you
  /audit     the audit trail of this session (who decided what)
  /pending   requests waiting for a human
  /card      write agent_card.json (+ schemas/) to the current folder and show the tasks
  /verbose   toggle full event printing
  /quit      leave"""


def announce_finished_jobs(bot: Bot, user: str, announced: set[str]) -> None:
    manager = bot.agent.task_manager
    if manager is None:
        return
    for job in manager.list(user_id=user):
        if not job.active and job.id not in announced:
            announced.add(job.id)
            note = f": {job.error}" if job.error else ""
            print(f"\n  [background job {job.id}] {job.task} {job.status.value}{note}")


async def run_command(command: str, bot: Bot, user: str, session: str, verbose: bool) -> bool:
    """Handle a /command. Returns the (possibly toggled) verbose flag."""
    match command:
        case "/help":
            print(HELP)
        case "/verbose":
            verbose = not verbose
            print(f"  verbose printing {'on' if verbose else 'off'}")
        case "/jobs":
            manager = bot.agent.task_manager
            jobs = manager.list(user_id=user) if manager else []
            if not jobs:
                print("  no background jobs yet")
            for j in jobs:
                print(f"  {j.id}  {j.task:<22} {j.status.value}")
        case "/skills":
            if bot.agent.skills is None:
                print("  no skills configured")
            for k in bot.agent.skills or []:
                version = f"v{k.version}" if k.version else "-"
                print(f"  {k.name:<16} {version:<8} digest {k.digest[:12]}...")
                print(f"      {_short(k.description, 100)}")
        case "/sessions":
            listed = await bot.sessions.list_sessions(app_name=APP_NAME, user_id=user)
            for x in listed:
                mark = "  <- this one" if x.session_id == session else ""
                when = f"{x.updated_at:%Y-%m-%d %H:%M}"
                print(f"  {x.session_id:<24} {x.events:>4} events, updated {when}{mark}")
            if not listed:
                print("  no sessions yet")
        case "/memory" | "/forget":
            memory = bot.storage.memory
            if memory is None:
                print("  memory is off: start with --embedder (hash, ollama, huggingface or litellm)")
            elif command == "/forget":
                print(f"  erased {await memory.forget_user(app_name=APP_NAME, user_id=user)} note(s)")
            else:
                notes = await memory.list(app_name=APP_NAME, user_id=user)
                for n in notes:
                    print(f"  [{n.id[:8]}] {n.content}")
                if not notes:
                    print("  nothing remembered yet")
        case "/audit":
            if bot.runner.audit_log is None:
                print("  no audit log: it needs --storage postgres")
            else:
                records = await bot.runner.audit_log.query(session_id=session, limit=500)
                for r in records[-14:]:
                    detail = r.summary.get("tool") or r.summary.get("skill") or ""
                    if r.kind == "approval_decision":
                        verdict = "approved" if r.summary["approved"] else "denied"
                        detail = f"{verdict} by {r.summary.get('decided_by')}"
                    print(f"  #{r.id:<5} {r.ts:%H:%M:%S}  {r.kind:<18} {detail}")
                if not records:
                    print("  nothing recorded yet")
        case "/state":
            s = await bot.sessions.get_session(app_name=APP_NAME, user_id=user, session_id=session)
            print(f"  {json.dumps(s.state) if s and s.state else '(nothing remembered yet)'}")
        case "/pending":
            waiting = await bot.runner.pending(user_id=user, session_id=session)
            print("\n".join(f"  {p.id[:10]}...  {p.summary}" for p in waiting) or "  nothing waiting")
        case "/card":
            path = Path.cwd() / "agent_card.json"
            bot.agent.write_agent_card(path)
            print(f"  wrote {path} and {path.parent / 'schemas'}")
            for t in bot.agent.agent_card()["tasks"]["task"]:
                flags = [
                    f
                    for f, on in (
                        ("background", t["is_async"]),
                        ("needs approval", t.get("requires_human_approval")),
                        ("retry-safe", t.get("idempotent")),
                    )
                    if on
                ]
                print(f"    - {t['name']:<22} {', '.join(flags) or 'plain'}")
            for k in bot.agent.agent_card().get("skills", []):
                print(f"    - skill {k['name']:<15} digest {k['digest'][:12]}...")
        case _:
            print(f"  unknown command {command!r}; try /help")
    return verbose


async def chat_loop(bot: Bot, *, user: str, session: str, verbose: bool = False) -> None:
    print("Welcome to the Domino's Pizza Order Assistant!")
    print(f"Mode: {bot.mode}. Storage: {bot.storage.description}.")
    print("Type /help for commands, 'exit' to leave.\n")
    earlier = await bot.sessions.get_session(app_name=APP_NAME, user_id=user, session_id=session)
    if earlier and earlier.events:
        waiting = await bot.runner.pending(user_id=user, session_id=session)
        print(f"  Continuing session {session!r} ({len(earlier.events)} earlier events).")
        if waiting:
            print(f"  [waiting] {len(waiting)} request(s) from before the restart still need an answer:")
            for p in waiting:
                print(f"            - {p.summary}")
            print("            You will be asked right after your next message.\n")
    announced: set[str] = set()
    while True:
        announce_finished_jobs(bot, user, announced)
        try:
            text = (await ask("User: ")).strip()  # in a thread, so background jobs keep running
        except EOFError:
            return
        if not text:
            continue
        if text.lower() in ("exit", "quit", "/quit", "/exit"):
            return
        if text.startswith("/"):
            verbose = await run_command(text.lower(), bot, user, session, verbose)
            continue
        try:
            await chat_turn(bot, text, user, session, verbose=verbose)
        except agentforgeError as exc:  # config problems, a paused session, ...
            print(f"\n  [problem]  {exc}\n")
        except EOFError:  # Ctrl-D / Ctrl-Z at an approval prompt: leave cleanly
            print("\n  input closed. A paused request stays pending in the session.")
            return


async def chat(args: argparse.Namespace) -> int:
    problems = startup_problems()
    if problems:
        print("Cannot start: the environment is missing:")
        for p in problems:
            print(f"  - {p}")
        print("Put them in a .env file or set them in your shell.")
        return 1
    try:
        storage = await open_storage(
            getattr(args, "storage", "memory"),
            embedder=getattr(args, "embedder", None),
            embedding_model=getattr(args, "embedding_model", None),
        )
    except (agentforgeError, OSError) as exc:
        print(f"Cannot start: {type(exc).__name__}: {exc}")
        print("Is the service running? Try: docker compose up -d")
        return 1
    bot = build_bot(args.mode, storage=storage)
    try:
        await chat_loop(bot, user=args.user, session=args.session, verbose=args.verbose)
    finally:
        if bot.agent.task_manager:
            # keep unfinished background jobs for the next start when there is a store to hold them
            await bot.agent.task_manager.shutdown(release=storage.job_store is not None)
        await storage.close()
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__ or "".split("\n")[0])
    parser.add_argument("--mode", choices=["wait", "pause"], default="wait")
    parser.add_argument("--verbose", action="store_true", help="print every event in full")
    parser.add_argument(
        "--storage",
        choices=["memory", "redis", "postgres"],
        default=os.environ.get("agentforge_STORAGE", "memory"),
    )
    parser.add_argument(
        "--embedder",
        choices=sorted(EMBEDDERS),
        default=os.environ.get("agentforge_EMBEDDER"),
        help="turns on long-term memory with this embedding model",
    )
    parser.add_argument("--embedding-model", help="override the embedder's default model")
    parser.add_argument("--user", default="customer-1")
    parser.add_argument("--session", default="abc_12345")
    args = parser.parse_args()

    reconfigure_stdout = getattr(sys.stdout, "reconfigure", None)
    if callable(reconfigure_stdout):  # Windows consoles: never crash on a non-ASCII character
        reconfigure_stdout(encoding="utf-8", errors="replace")
    try:
        from dotenv import load_dotenv

        load_dotenv(override=True)  # load .env if present (python-dotenv is optional)
    except ImportError:
        pass
    try:
        sys.exit(asyncio.run(chat(args)))
    except KeyboardInterrupt:
        print("\nBye!")


if __name__ == "__main__":
    main()
