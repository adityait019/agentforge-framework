"""Enterprise Hybrid Human-In-The-Loop Multi-Agent Workflow CLI.

Demonstrates:
  1. Router Workflow        : Intelligent triage between casual chat and complex workflows
  2. Sequential Workflow    : Multi-stage pipeline with linear dependency
  3. Parallel Workflow      : Concurrent research fan-out with unified synthesis
  4. Loop Workflow          : Continuous Human-In-The-Loop content refinement
  5. HITL Checkpoints       : Human approval, modification, and rejection gates
  6. Dynamic Next Selection : Intelligent next-agent recommendation with rationale
  7. Session Namespacing    : Full auditability without context pollution

Run modes:
  python examples/hybrid_hitl_workflow/main.py                     # Interactive assistant
  python examples/hybrid_hitl_workflow/main.py --mode demo          # Automated showcase of all 5 patterns
  python examples/hybrid_hitl_workflow/main.py --mode parallel      # Parallel research fan-out only
  python examples/hybrid_hitl_workflow/main.py --mode loop          # Iterative refinement loop only
  python examples/hybrid_hitl_workflow/main.py --mode sequential    # Sequential pipeline only
"""

from __future__ import annotations

import argparse
import asyncio
from typing import Any

from agentforge import EventKind, Runner
from agentforge.sessions import InMemorySessionService
from examples.hybrid_hitl_workflow.agents.approval import ApprovalAgent
from examples.hybrid_hitl_workflow.configs.settings import HITLMode, WorkflowConfig
from examples.hybrid_hitl_workflow.workflows.hybrid_orchestrator import (
    create_hybrid_hitl_assistant,
)
from examples.hybrid_hitl_workflow.workflows.parallel_research import (
    ParallelResearchHITLWorkflow,
)
from examples.hybrid_hitl_workflow.workflows.refinement_loop import (
    RefinementLoopHITLWorkflow,
)
from examples.hybrid_hitl_workflow.workflows.sequential_pipeline import (
    SequentialHITLPipeline,
)


def print_banner(title: str) -> None:
    sep = "=" * 76
    print(f"\n{sep}")
    print(f"  [*] {title}")
    print(f"{sep}\n")


async def run_scenario(
    agent: Any,
    prompt: str,
    title: str,
    config: WorkflowConfig,
    user_id: str = "enterprise_user",
) -> None:
    """Execute an agent through Runner with audit logging and session isolation."""
    print_banner(title)
    print(f"  [>] User Input : {prompt}\n")

    svc = InMemorySessionService()
    runner = Runner(agent, session_service=svc, validate_config=False)
    result = await runner.run(prompt, user_id=user_id)

    print("\n" + "-" * 76)
    print("  [<] Final Output:")
    print("-" * 76)
    print(result.text.strip())
    print("-" * 76)

    # Inspect audit metrics from parent session
    session = await svc.get_session(app_name="agentforge", user_id=user_id, session_id=result.session_id)
    if session:
        sub_calls = [e for e in session.events if e.kind == EventKind.SUB_AGENT_CALL]
        sub_results = [e for e in session.events if e.kind == EventKind.SUB_AGENT_RESULT]
        print(
            f"\n  [AUDIT] Session Audit : {len(sub_calls)} sub-agent invocation(s), {len(sub_results)} checkpoint result(s)"
        )
        print(f"  [SESSION] ID          : {result.session_id}")


async def run_automated_showcase(config: WorkflowConfig) -> None:
    """Run an end-to-end automated showcase of all workflow patterns."""
    config.hitl_mode = HITLMode.SCRIPTED

    print_banner("agentforge ENTERPRISE HYBRID HITL MULTI-AGENT WORKFLOW DEMO")
    print(
        "This automated showcase executes each core workflow primitive in sequence:\n"
        "  1. Router Workflow (Small Talk vs Task Triage)\n"
        "  2. Parallel Workflow (Concurrent Research Fan-out & Synthesis)\n"
        "  3. Loop Workflow (Iterative Human Feedback Refinement)\n"
        "  4. Sequential Workflow (Linear Gated Pipeline)\n"
        "  5. Hybrid Master Workflow (Router + Planner + Parallel + Loop + Reviewer)\n"
    )

    # 1. Router: Casual Chat
    approver = ApprovalAgent(config=config)
    assistant = create_hybrid_hitl_assistant(config, approval_agent=approver)
    await run_scenario(
        assistant,
        prompt="Hi there! Tell me a quick joke and what you can do.",
        title="1. Router Agent -- Casual Conversation Triage",
        config=config,
    )

    # 2. Parallel Research
    parallel_wf = ParallelResearchHITLWorkflow(config=config, approval_agent=approver)
    await run_scenario(
        parallel_wf,
        prompt="Research enterprise trends in autonomous multi-agent systems.",
        title="2. Parallel Agent -- Concurrent Market & Technical Research Fan-Out",
        config=config,
    )

    # 3. Refinement Loop with Feedback
    approver.set_scripted_decisions(
        [
            {"action": "modify", "feedback": "Make it more concise and emphasize enterprise compliance."},
            {"action": "approve", "feedback": "Looks great now!"},
        ]
    )
    loop_wf = RefinementLoopHITLWorkflow(config=config, approval_agent=approver)
    await run_scenario(
        loop_wf,
        prompt="Draft an executive summary on modern multi-agent architecture.",
        title="3. Loop Agent -- Iterative Human Feedback Refinement Loop",
        config=config,
    )

    # 4. Sequential Pipeline
    approver.set_scripted_decisions(
        [
            {"action": "approve"},  # Planner
            {"action": "approve"},  # Research
            {"action": "approve"},  # Writer
            {"action": "approve"},  # Reviewer
        ]
    )
    seq_wf = SequentialHITLPipeline(config=config, approval_agent=approver)
    await run_scenario(
        seq_wf,
        prompt="Decompose and execute end-to-end publishing pipeline for AI agent governance.",
        title="4. Sequential Agent -- 4-Stage Gated Pipeline",
        config=config,
    )

    # 5. Hybrid Master Workflow
    approver.set_scripted_decisions(
        [
            {"action": "approve"},  # Planner checkpoint
            {"action": "approve"},  # Parallel research checkpoint
            {
                "action": "modify",
                "feedback": "Highlight session isolation and token efficiency.",
            },  # Writer round 1
            {"action": "approve"},  # Writer round 2
            {"action": "approve"},  # Reviewer audit checkpoint
        ]
    )
    master_assistant = create_hybrid_hitl_assistant(config, approval_agent=approver)
    await run_scenario(
        master_assistant,
        prompt="Research AI multi-agent trends and generate a certified publication article.",
        title="5. Hybrid Master Workflow -- End-to-End Orchestrator with Dynamic Routing",
        config=config,
    )

    print_banner("[OK] ALL WORKFLOW DEMOS COMPLETED SUCCESSFULLY")


async def run_interactive(config: WorkflowConfig) -> None:
    """Run an interactive assistant loop in the terminal."""
    print_banner("ENTERPRISE AI ASSISTANT — INTERACTIVE HITL WORKFLOW")
    print("Commands:")
    print("  Type any message or task to begin.")
    print("  Type 'exit' or 'quit' to terminate.\n")
    print("Examples to try:")
    print("  - 'Hello! Who are you and how do you work?' (routes to GeneralTalkAgent)")
    print(
        "  - 'Research multi-agent architectures and write an executive brief' (routes to Hybrid Workflow)\n"
    )

    approver = ApprovalAgent(config=config)
    assistant = create_hybrid_hitl_assistant(config, approval_agent=approver)
    svc = InMemorySessionService()
    runner = Runner(assistant, session_service=svc, validate_config=False)

    while True:
        try:
            user_input = (await asyncio.to_thread(input, "\n[You] > ")).strip()
        except (EOFError, KeyboardInterrupt):
            print("\nExiting. Goodbye!")
            break

        if not user_input:
            continue
        if user_input.lower() in ("exit", "quit", "q"):
            print("Exiting assistant. Goodbye!")
            break

        print("\n[...] Processing request through RouterAgent...")
        result = await runner.run(user_input, user_id="operator")
        print("\n[Assistant]:\n")
        print(result.text.strip())


def main() -> None:
    parser = argparse.ArgumentParser(description="Enterprise Hybrid Human-In-The-Loop Multi-Agent Workflow")
    parser.add_argument(
        "--mode",
        choices=["interactive", "demo", "sequential", "parallel", "loop", "hybrid", "ui", "server"],
        default="interactive",
        help="Workflow execution mode (default: interactive). Use 'ui' for Gradio or 'server' for FastAPI.",
    )
    parser.add_argument(
        "--hitl",
        choices=["console", "scripted", "broker"],
        default=None,
        help="HITL checkpoint mode (defaults to scripted for demo, console for interactive)",
    )
    parser.add_argument(
        "--provider",
        default="framework",
        help="LLM provider: 'framework' (default, uses agentforge model configuration), 'mock' (offline), 'azure', etc.",
    )
    parser.add_argument(
        "--model",
        default="",
        help="Model identifier (optional, defaults to framework settings)",
    )
    parser.add_argument(
        "--prompt",
        default="",
        help="Custom input prompt for specific modes",
    )

    args = parser.parse_args()

    if args.mode == "ui":
        from examples.hybrid_hitl_workflow.ui import build_gradio_ui

        print("\n[*] Starting Gradio Multi-Agent HITL Studio at http://localhost:7860\n")
        app_ui = build_gradio_ui()
        app_ui.launch(server_name="0.0.0.0", server_port=7860, share=False)
        return

    if args.mode == "server":
        import uvicorn

        from examples.hybrid_hitl_workflow.server import app, setup_gradio_ui

        setup_gradio_ui()
        print("\n[*] Starting FastAPI Backend & Gradio Studio at http://localhost:8000")
        print("[*] OpenAPI Swagger Docs available at http://localhost:8000/docs\n")
        uvicorn.run(app, host="0.0.0.0", port=8000)
        return

    hitl_mode = (
        HITLMode(args.hitl) if args.hitl else (HITLMode.SCRIPTED if args.mode == "demo" else HITLMode.CONSOLE)
    )

    config = WorkflowConfig.from_env()
    config.provider = args.provider
    if args.model:
        config.model_name = args.model
    config.hitl_mode = hitl_mode

    if args.mode == "demo":
        asyncio.run(run_automated_showcase(config))
    elif args.mode == "interactive":
        asyncio.run(run_interactive(config))
    elif args.mode == "sequential":
        prompt = args.prompt or "Create an enterprise analysis of autonomous agent swarms."
        seq_wf = SequentialHITLPipeline(config=config)
        asyncio.run(run_scenario(seq_wf, prompt, "Sequential Workflow Pipeline", config))
    elif args.mode == "parallel":
        prompt = args.prompt or "Research state-of-the-art agent architectures."
        par_wf = ParallelResearchHITLWorkflow(config=config)
        asyncio.run(run_scenario(par_wf, prompt, "Parallel Research Workflow", config))
    elif args.mode == "loop":
        prompt = args.prompt or "Draft an executive brief on AI safety and governance."
        loop_wf = RefinementLoopHITLWorkflow(config=config)
        asyncio.run(run_scenario(loop_wf, prompt, "Refinement Loop Workflow", config))
    elif args.mode == "hybrid":
        prompt = args.prompt or "Research AI trends, author an executive report, and audit it."
        master = create_hybrid_hitl_assistant(config)
        asyncio.run(run_scenario(master, prompt, "Hybrid Master Orchestrator", config))


if __name__ == "__main__":
    main()
