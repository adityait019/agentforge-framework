"""CLI Runner & Entrypoint for the SEL SDLC Autonomous Multi-Agent Platform.

Usage:
  # 1. Run automated end-to-end showcase with autonomous evaluation and approvals:
  python examples/sdlc_agent/main.py --demo

  # 2. Run with interactive terminal HITL checkpoints on sample MoM:
  python examples/sdlc_agent/main.py --file examples/sdlc_agent/sample_mom.md

  # 3. Run autonomous knowledge base exploration (Mode B: zero upload):
  python examples/sdlc_agent/main.py --prompt "Design instant multi-currency micro-withdrawals" --mode rag_discovery

  # 4. Launch the Executive Gradio Web UI:
  python examples/sdlc_agent/main.py --ui

  # 5. Launch the FastAPI Backend Server:
  python examples/sdlc_agent/main.py --server
"""
from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

# Ensure framework root is in sys.path
_repo_root = Path(__file__).resolve().parent.parent.parent
if str(_repo_root) not in sys.path:
    sys.path.insert(0, str(_repo_root))

from examples.sdlc_agent.agents.hitl_approval_agent import (
    HITLApprovalAgent,
    HITLDecisionAction,
)
from examples.sdlc_agent.configs.settings import HITLMode, IntakeMode, SDLCConfig
from examples.sdlc_agent.tools.artifact_exporter import ArtifactExporter
from examples.sdlc_agent.tools.rag_client import RAGClient
from examples.sdlc_agent.workflows.orchestrator import SDLCOrchestrator
from examples.sdlc_agent.workflows.state import OverallWorkflowStatus, SDLCWorkflowState


def print_banner(title: str) -> None:
    sep = "=" * 78
    print(f"\n{sep}")
    print(f"  [*] {title}")
    print(f"{sep}\n")


async def run_pipeline_cli(
    prompt: str = "",
    file_path: str | Path | None = None,
    intake_mode: str = "mom_upload",
    hitl_mode: str = "console",
) -> None:
    """Run SDLC Pipeline via Command Line Interface."""
    print_banner("SEL SDLC AUTONOMOUS MULTI-AGENT PLATFORM")

    cfg = SDLCConfig.from_env()
    try:
        cfg.hitl_mode = HITLMode(hitl_mode)
    except ValueError:
        cfg.hitl_mode = HITLMode.CONSOLE

    print(f"  Configuration:")
    print(f"  - Intake Mode    : {intake_mode}")
    print(f"  - HITL Mode      : {cfg.hitl_mode.value.upper()}")
    print(f"  - RAG Application: {cfg.rag_application_name} ({'MOCK' if cfg.use_mock_rag else 'LIVE'})")
    print(f"  - Input Source   : {file_path if file_path else (prompt[:60] + '...')}")

    mode_enum = IntakeMode.RAG_DISCOVERY if intake_mode == "rag_discovery" else IntakeMode.MOM_UPLOAD
    orchestrator = SDLCOrchestrator(config=cfg)

    # Initialize state
    state = orchestrator.prepare_state(
        prompt=prompt,
        file_path=file_path,
        intake_mode=mode_enum,
    )

    print(f"\n  [>] Session ID: {state.session_id}")
    print(f"  [>] Launching Sequential Pipeline...\n")

    def log_callback(st: SDLCWorkflowState) -> None:
        if st.logs:
            print(f"  {st.logs[-1]}")

    await orchestrator.execute_sdlc(state, on_state_change=log_callback)

    print_banner(f"SDLC EXECUTION SUMMARY (Status: {state.status.value.upper()})")

    if state.status == OverallWorkflowStatus.COMPLETED and state.export_bundle:
        b = state.export_bundle
        print(f"  Deliverables Saved:")
        print(f"  - CRD Document         : {b.crd_md_path}")
        print(f"  - User Stories (BDD)   : {b.stories_md_path}")
        print(f"  - Solution Architecture: {b.arch_md_path}")
        print(f"  - Audit Manifest       : {b.manifest_path}")
        print(f"  - Packaged Archive     : {b.zip_path}")
        print(f"\n  Quality Gate Rubric Scores:")
        print(f"  - Stage 1 CRD Gate    : {state.crd_evaluation.score}/100 [PASSED]")
        print(f"  - Stage 2 Stories Gate: {state.stories_evaluation.score}/100 [PASSED]")
        print(f"  - Stage 3 Arch Gate   : {state.arch_evaluation.score}/100 [PASSED]")
    elif state.status == OverallWorkflowStatus.STOPPED:
        print("  Workflow was stopped or rejected during human review.")
    elif state.status == OverallWorkflowStatus.ERROR:
        print(f"  Workflow encountered error: {state.error_message}")


async def run_automated_demo() -> None:
    """Run an automated end-to-end showcase with sample MoM and auto-approval."""
    print_banner("AUTOMATED SHOWCASE: DIGITAL WITHDRAWAL MODERNIZATION")
    sample_file = Path(__file__).resolve().parent / "sample_mom.md"
    await run_pipeline_cli(
        file_path=sample_file,
        intake_mode="mom_upload",
        hitl_mode="auto",
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="SEL SDLC Autonomous Multi-Agent Platform CLI")
    parser.add_argument("--demo", action="store_true", help="Run automated end-to-end showcase")
    parser.add_argument("--prompt", type=str, default="", help="Direct requirement prompt")
    parser.add_argument("--file", type=str, default="", help="Path to MoM / spec document")
    parser.add_argument(
        "--mode",
        type=str,
        default="mom_upload",
        choices=["mom_upload", "rag_discovery"],
        help="Intake mode",
    )
    parser.add_argument(
        "--hitl",
        type=str,
        default="console",
        choices=["console", "auto", "scripted"],
        help="HITL governance mode",
    )
    parser.add_argument("--ui", action="store_true", help="Launch Gradio Web Interface")
    parser.add_argument("--server", action="store_true", help="Launch FastAPI server")
    parser.add_argument("--port", type=int, default=7865, help="Port for UI or Server")

    args = parser.parse_args()

    if args.ui:
        from examples.sdlc_agent.ui import CUSTOM_CSS, MERMAID_JS, create_sdlc_ui
        print_banner(f"Launching Executive Gradio Web UI on http://127.0.0.1:{args.port}")
        demo = create_sdlc_ui()
        demo.launch(server_name="127.0.0.1", server_port=args.port, css=CUSTOM_CSS, head=MERMAID_JS)
        return

    if args.server:
        import uvicorn
        from examples.sdlc_agent.server import app
        print_banner(f"Launching FastAPI Server on http://127.0.0.1:{args.port}")
        uvicorn.run(app, host="127.0.0.1", port=args.port)
        return

    if args.demo:
        asyncio.run(run_automated_demo())
        return

    # CLI Run
    file_target = args.file if args.file else None
    if not file_target and not args.prompt:
        # Default to sample MoM if nothing provided
        file_target = Path(__file__).resolve().parent / "sample_mom.md"

    asyncio.run(
        run_pipeline_cli(
            prompt=args.prompt,
            file_path=file_target,
            intake_mode=args.mode,
            hitl_mode=args.hitl,
        )
    )


if __name__ == "__main__":
    main()
