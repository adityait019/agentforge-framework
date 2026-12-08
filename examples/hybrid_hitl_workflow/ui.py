"""Enterprise Gradio Web UI for the Hybrid Human-In-The-Loop Multi-Agent Workflow."""

from __future__ import annotations

import asyncio
import os
from typing import Any

import gradio as gr

from examples.hybrid_hitl_workflow.server import (
    WorkflowStatus,
    _run_workflow_background,
    execution_manager,
)

CUSTOM_CSS = """
@import url('https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700;800&family=JetBrains+Mono:wght@400;500;600&display=swap');

body, .gradio-container {
    font-family: 'Plus Jakarta Sans', -apple-system, BlinkMacSystemFont, sans-serif !important;
    max-width: 1480px !important;
    margin: auto !important;
}

/* Hero Studio Header */
.studio-hero {
    background: linear-gradient(135deg, rgba(30, 41, 59, 0.9) 0%, rgba(15, 23, 42, 0.95) 100%);
    border: 1px solid rgba(99, 102, 241, 0.3);
    border-radius: 16px;
    padding: 22px 26px;
    margin-bottom: 16px;
    box-shadow: 0 10px 30px rgba(0, 0, 0, 0.2), inset 0 1px 0 rgba(255, 255, 255, 0.08);
}

.studio-title-row {
    display: flex;
    align-items: center;
    gap: 16px;
    margin-bottom: 12px;
}

.studio-logo-icon {
    font-size: 34px;
    line-height: 1;
}

.studio-title {
    font-size: 24px !important;
    font-weight: 800 !important;
    margin: 0 !important;
    background: linear-gradient(120deg, #f8fafc 0%, #cbd5e1 100%);
    -webkit-background-clip: text;
    -webkit-text-fill-color: transparent;
    letter-spacing: -0.5px;
}

.studio-subtitle {
    font-size: 13px !important;
    color: #94a3b8 !important;
    margin: 3px 0 0 0 !important;
    font-weight: 500;
}

/* Telemetry Pills */
.telemetry-row {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    align-items: center;
    margin-top: 4px;
}

.telemetry-badge {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    padding: 4px 11px;
    border-radius: 9999px;
    font-size: 11.5px;
    font-weight: 600;
    background: rgba(30, 41, 59, 0.7);
    border: 1px solid rgba(148, 163, 184, 0.18);
    color: #e2e8f0;
}

.telemetry-live {
    background: rgba(16, 185, 129, 0.12);
    border-color: rgba(16, 185, 129, 0.35);
    color: #34d399;
}

.pulse-dot {
    width: 7px;
    height: 7px;
    border-radius: 50%;
    background-color: #10b981;
    display: inline-block;
    box-shadow: 0 0 0 0 rgba(16, 185, 129, 0.7);
    animation: pulse 1.8s infinite;
}

@keyframes pulse {
    0% { transform: scale(0.95); box-shadow: 0 0 0 0 rgba(16, 185, 129, 0.7); }
    70% { transform: scale(1); box-shadow: 0 0 0 6px rgba(16, 185, 129, 0); }
    100% { transform: scale(0.95); box-shadow: 0 0 0 0 rgba(16, 185, 129, 0); }
}

/* Pipeline Progress Stepper */
.stepper-container {
    background: rgba(15, 23, 42, 0.7);
    border: 1px solid rgba(148, 163, 184, 0.15);
    border-radius: 12px;
    padding: 10px 14px;
    margin-bottom: 16px;
    display: flex;
    align-items: center;
    justify-content: space-between;
    overflow-x: auto;
    gap: 6px;
}

.step-node {
    display: flex;
    align-items: center;
    gap: 6px;
    padding: 6px 12px;
    border-radius: 8px;
    font-size: 12px;
    font-weight: 600;
    color: #64748b;
    background: rgba(30, 41, 59, 0.35);
    border: 1px solid transparent;
    white-space: nowrap;
    transition: all 0.25s ease;
}

.step-node.step-active {
    background: linear-gradient(135deg, rgba(99, 102, 241, 0.22) 0%, rgba(139, 92, 246, 0.28) 100%);
    border-color: #6366f1;
    color: #e0e7ff;
    box-shadow: 0 0 14px rgba(99, 102, 241, 0.35);
}

.step-node.step-completed {
    background: rgba(16, 185, 129, 0.12);
    border-color: rgba(16, 185, 129, 0.35);
    color: #34d399;
}

.step-node.step-checkpoint {
    background: rgba(245, 158, 11, 0.16);
    border-color: #f59e0b;
    color: #fbbf24;
    box-shadow: 0 0 16px rgba(245, 158, 11, 0.4);
}

.step-arrow {
    color: #475569;
    font-size: 11px;
    font-weight: 700;
}

/* Card Styling */
.checkpoint-panel {
    border: 1.5px solid rgba(245, 158, 11, 0.35) !important;
    border-radius: 12px !important;
    padding: 14px !important;
    background: rgba(30, 41, 59, 0.35) !important;
}

.output-panel {
    border: 1.5px solid rgba(99, 102, 241, 0.25) !important;
    border-radius: 12px !important;
    padding: 14px !important;
    background: rgba(30, 41, 59, 0.25) !important;
}

.quick-chip {
    font-size: 11px !important;
    padding: 2px 8px !important;
    margin: 2px !important;
}
"""


def render_pipeline_stepper(current_stage: str, status: WorkflowStatus, is_waiting: bool, mode: str) -> str:
    """Render a dynamic visual progress stepper tracking active agent colony stages."""
    if mode == "chat":
        chat_active = status == WorkflowStatus.RUNNING
        chat_done = status == WorkflowStatus.COMPLETED
        return f"""
        <div class="stepper-container">
            <span class="step-node {"step-completed" if chat_done else ("step-active" if chat_active else "")}">
                💬 Casual Chat & Knowledge Q&A
            </span>
            <span class="step-arrow">➔</span>
            <span class="step-node {"step-completed" if chat_done else ""}">
                {"✅ Response Delivered" if chat_done else "⏳ Processing"}
            </span>
        </div>
        """

    stages = [
        ("router", "🧭 1. Router"),
        ("planner", "📋 2. Planner"),
        ("parallel", "⚡ 3. Parallel Research"),
        ("writer", "✍️ 4. Writer Loop"),
        ("reviewer", "🧐 5. Editorial Audit"),
        ("delivery", "🚀 6. Delivery"),
    ]

    stage_order = ["router", "planner", "parallel", "writer", "reviewer", "delivery"]

    stage_map = {
        "1_planning": "planner",
        "PlannerAgent": "planner",
        "2_parallel_research": "parallel",
        "ParallelResearchAgent": "parallel",
        "3_content_authoring": "writer",
        "WriterAgent": "writer",
        "4_editorial_audit": "reviewer",
        "ReviewerAgent": "reviewer",
        "completed": "delivery",
    }

    active_key = stage_map.get(current_stage, "router" if status == WorkflowStatus.RUNNING else "")

    if status == WorkflowStatus.COMPLETED:
        active_idx = len(stage_order)
    elif active_key in stage_order:
        active_idx = stage_order.index(active_key)
    elif status == WorkflowStatus.RUNNING:
        active_idx = 0
    else:
        active_idx = -1

    nodes_html = []
    for idx, (_key, label) in enumerate(stages):
        if status == WorkflowStatus.COMPLETED or idx < active_idx:
            cls = "step-node step-completed"
            lbl = f"✓ {label}"
        elif idx == active_idx:
            cls = "step-node step-checkpoint" if is_waiting else "step-node step-active"
            lbl = f"{'🔔 ' if is_waiting else '⏳ '}{label}"
        else:
            cls = "step-node"
            lbl = label

        nodes_html.append(f'<span class="{cls}">{lbl}</span>')

    separator = '<span class="step-arrow">➔</span>'
    return f'<div class="stepper-container">{" " + separator + " ".join(nodes_html)}</div>'


def build_gradio_ui() -> gr.Blocks:
    """Build and return the enterprise Gradio Blocks application."""

    theme = gr.themes.Soft(
        primary_hue="indigo",
        secondary_hue="cyan",
        neutral_hue="slate",
        font=[gr.themes.GoogleFont("Plus Jakarta Sans"), "sans-serif"],
        font_mono=[gr.themes.GoogleFont("JetBrains Mono"), "monospace"],
    )

    deployment_name = os.getenv("DEPLOYMENT_NAME") or os.getenv("AZURE_OPENAI_DEPLOYMENT", "Azure OpenAI")
    provider_name = os.getenv("agentforge_PROVIDER", "custom_azure")

    demo = gr.Blocks(title="agentforge Hybrid HITL Multi-Agent Studio", theme=theme, css=CUSTOM_CSS)

    with demo:
        # Hero Header Banner
        gr.HTML(
            f"""
            <div class="studio-hero">
                <div class="studio-title-row">
                    <span class="studio-logo-icon">🤖</span>
                    <div>
                        <h1 class="studio-title">agentforge Enterprise Multi-Agent Studio</h1>
                        <p class="studio-subtitle">Autonomous Multi-Agent Orchestration with Human-In-The-Loop Governance</p>
                    </div>
                </div>
                <div class="telemetry-row">
                    <span class="telemetry-badge telemetry-live"><span class="pulse-dot"></span> Live Model: {deployment_name}</span>
                    <span class="telemetry-badge">⚡ Provider: {provider_name}</span>
                    <span class="telemetry-badge">🛡️ HITL Broker: Active</span>
                    <span class="telemetry-badge">🧬 Topologies: Router · Sequential · Parallel · Refinement Loop</span>
                    <span class="telemetry-badge">🔒 Namespaced Sessions: Isolated</span>
                </div>
            </div>
            """
        )

        active_session_id = gr.State("")

        with gr.Tabs():
            # =========================================================================
            # Tab 1: Interactive Multi-Agent Studio
            # =========================================================================
            with gr.TabItem("🚀 Multi-Agent Workflow & HITL Studio"):
                # Pipeline Progress Stepper
                stepper_display = gr.HTML(
                    render_pipeline_stepper("ready", WorkflowStatus.IDLE, False, "hybrid")
                )

                with gr.Row():
                    # Left Column: Workflow Configuration & Output
                    with gr.Column(scale=5):
                        gr.Markdown("#### 🎯 1. Workflow Objective & Architecture")
                        mode_selector = gr.Dropdown(
                            label="Orchestration Architecture",
                            choices=[
                                (
                                    "Hybrid Orchestrator (Router -> Planner -> Parallel Research -> Writer -> Reviewer)",
                                    "hybrid",
                                ),
                                ("Parallel Research Fan-Out (Market & Tech Specialists Merged)", "parallel"),
                                ("Iterative Writer Refinement Loop (Authoring with Human Feedback)", "loop"),
                                ("Sequential Pipeline (4-Stage Linear Gated)", "sequential"),
                                ("Casual Chat & Q&A (Direct GeneralTalkAgent)", "chat"),
                            ],
                            value="hybrid",
                        )

                        prompt_input = gr.Textbox(
                            label="Target Objective / Goal",
                            placeholder="Enter task objective (e.g. 'Research enterprise AI trends and author an executive report')",
                            lines=3,
                        )

                        gr.Markdown("💡 **Quick Preset Scenarios:**")
                        with gr.Row():
                            tpl_task = gr.Button("📑 Executive Article", size="sm", variant="secondary")
                            tpl_par = gr.Button("📊 Parallel Research", size="sm", variant="secondary")
                            tpl_loop = gr.Button("🔄 Refinement Loop", size="sm", variant="secondary")
                            tpl_chat = gr.Button("💬 Casual Chat", size="sm", variant="secondary")

                        launch_btn = gr.Button("⚡ Start Autonomous Workflow", variant="primary", size="lg")

                        gr.Markdown("#### 📑 3. Final Execution Output")
                        status_tracker = gr.Markdown("Status: **IDLE — Ready to launch.**")
                        output_display = gr.Markdown(
                            value="*Certified workflow output will be rendered here upon completion...*",
                            label="Verified Output (Rendered Markdown)",
                            container=True,
                            show_label=True,
                            buttons=["copy"],
                            max_height=520,
                        )

                    # Right Column: Human-In-The-Loop Checkpoint Gate
                    with gr.Column(scale=6):
                        gr.Markdown("#### 🛡️ 2. Human-In-The-Loop Checkpoint Gate")
                        checkpoint_status = gr.Markdown("No active checkpoint. Launch a workflow to begin.")

                        with gr.Group():
                            with gr.Row():
                                active_agent_display = gr.Textbox(
                                    label="Active Agent at Checkpoint",
                                    value="None",
                                    interactive=False,
                                    scale=2,
                                )
                                session_badge = gr.Textbox(
                                    label="Active Session ID",
                                    value="None",
                                    interactive=False,
                                    scale=2,
                                )

                            recommendation_display = gr.Markdown(
                                "💡 **Dynamic Recommendation**: Awaiting checkpoint sign-off..."
                            )
                            candidate_preview = gr.Markdown(
                                value="*No candidate output to inspect yet. Launch a workflow to begin.*",
                                label="Candidate Output for Operator Inspection (Markdown)",
                                container=True,
                                show_label=True,
                                buttons=["copy"],
                                max_height=420,
                            )
                            feedback_input = gr.Textbox(
                                label="Operator Revision Instructions (Used when requesting modifications)",
                                placeholder="e.g. 'Make it more concise, emphasize enterprise compliance and add market CAGR numbers.'",
                                lines=2,
                            )

                            gr.Markdown("**Quick Revision Suggestions:**")
                            with gr.Row():
                                chip_concise = gr.Button("✂️ More Concise", size="sm")
                                chip_metrics = gr.Button("📊 Add CAGR & Metrics", size="sm")
                                chip_security = gr.Button("🛡️ Security & Compliance", size="sm")
                                chip_executive = gr.Button("👔 Executive Takeaways", size="sm")

                            with gr.Row():
                                approve_btn = gr.Button("✅ Approve & Proceed", variant="primary", size="lg")
                                modify_btn = gr.Button(
                                    "🔄 Request Modifications (Loop)", variant="secondary", size="lg"
                                )
                                reject_btn = gr.Button("❌ Reject & Regenerate", variant="stop", size="lg")

                            poll_btn = gr.Button("🔄 Manual Refresh / Checkpoint Check", size="sm")

            # =========================================================================
            # Tab 2: Architecture & Topology Visualizer
            # =========================================================================
            with gr.TabItem("🧬 Colony Topology & Architecture"):
                gr.Markdown(
                    """
                    ### Enterprise Multi-Agent Coordination Topology
                    
                    The system combines **5 core orchestration patterns** with **Human-In-The-Loop Governance**:
                    
                    ```mermaid
                    graph TD
                        User([👤 User Request]) --> Router{🧭 RouterAgent}
                        Router -->|Casual Small Talk / Q&A| Chat[💬 GeneralTalkAgent]
                        Router -->|Complex Enterprise Objective| Hybrid[⚙️ HybridTaskWorkflow]
                        
                        subgraph HybridTaskWorkflow [Enterprise Hybrid Orchestrator Pipeline]
                            Hybrid --> Planner[📋 Strategic PlannerAgent]
                            Planner --> Gate1{🛡️ Checkpoint 1: Plan}
                            Gate1 -->|Approved| Fanout[⚡ Parallel Research Fan-out]
                            Gate1 -->|Modify/Reject| Planner
                            
                            subgraph Parallel Streams [Concurrent Domain Specialists]
                                Fanout --> AgentA[📊 Market Research Specialist]
                                Fanout --> AgentB[🔧 Technical Architect Specialist]
                                AgentA --> Merge[📑 Synthesis Dossier Merger]
                                AgentB --> Merge
                            end
                            
                            Merge --> Gate2{🛡️ Checkpoint 2: Research}
                            Gate2 -->|Approved| Writer[✍️ Executive WriterAgent]
                            Gate2 -->|Modify/Reject| Fanout
                            
                            Writer --> Gate3{🛡️ Checkpoint 3: Authoring Loop}
                            Gate3 -->|Modify Loop| Writer
                            Gate3 -->|Approved| Reviewer[🧐 Editorial & Compliance Auditor]
                            
                            Reviewer --> Gate4{🛡️ Checkpoint 4: Final Release Gate}
                            Gate4 -->|Approved| Delivery([🚀 Certified Publication Delivery])
                            Gate4 -->|Reject| Reviewer
                        end
                    ```
                    """
                )

            # =========================================================================
            # Tab 3: Audit Trail & Session Event Stream
            # =========================================================================
            with gr.TabItem("🔍 Audit Trail & Observability"):
                gr.Markdown("### Real-Time Session Inspection & Governance Trace")
                inspect_session_input = gr.Textbox(label="Session ID to Inspect", placeholder="ses_...")
                fetch_events_btn = gr.Button("Fetch Session Events & Audit Logs", variant="primary")
                timeline_summary = gr.Markdown(
                    "Enter a session ID above and click Fetch to inspect live audit trace."
                )
                events_json_display = gr.JSON(label="Structured Event Log (Raw)")

            # =========================================================================
            # Tab 4: REST API Documentation
            # =========================================================================
            with gr.TabItem("📖 REST API Endpoints"):
                gr.Markdown(
                    """
                    ### Enterprise REST API Endpoints
                    
                    The FastAPI backend exposes programmatic endpoints to start workflows, poll checkpoints, and submit decisions:
                    
                    #### 1. Start Workflow
                    ```bash
                    curl -X POST http://localhost:8000/api/workflow/start \\
                      -H "Content-Type: application/json" \\
                      -d '{"prompt": "Research enterprise AI trends", "mode": "hybrid"}'
                    ```
                    
                    #### 2. Poll Status & Checkpoints
                    ```bash
                    curl http://localhost:8000/api/workflow/status/{session_id}
                    ```
                    
                    #### 3. Submit HITL Decision (Approve / Modify / Reject)
                    ```bash
                    curl -X POST http://localhost:8000/api/workflow/decision/{session_id} \\
                      -H "Content-Type: application/json" \\
                      -d '{"action": "modify", "feedback": "Make it shorter"}'
                    ```
                    
                    #### 4. Audit & Event Trail
                    ```bash
                    curl http://localhost:8000/api/workflow/events/{session_id}
                    ```
                    
                    Interactive OpenAPI Swagger UI is available at: [http://localhost:8000/docs](http://localhost:8000/docs)
                    """
                )

        # Quick template button event handlers
        tpl_task.click(
            lambda: (
                "Research enterprise AI multi-agent trends and draft an executive publication report.",
                "hybrid",
            ),
            outputs=[prompt_input, mode_selector],
        )
        tpl_par.click(
            lambda: (
                "Research state-of-the-art multi-agent coordination architectures and market adoption numbers.",
                "parallel",
            ),
            outputs=[prompt_input, mode_selector],
        )
        tpl_loop.click(
            lambda: (
                "Draft an executive brief on autonomous agent governance and safety guardrails.",
                "loop",
            ),
            outputs=[prompt_input, mode_selector],
        )
        tpl_chat.click(
            lambda: ("Hello! Who are you and how do your multi-agent workflows operate?", "chat"),
            outputs=[prompt_input, mode_selector],
        )

        # Quick feedback chip click handlers
        chip_concise.click(
            lambda fb: (
                fb + " Please make the output more concise and focused on high-level executive takeaways."
            ).strip(),
            inputs=[feedback_input],
            outputs=[feedback_input],
        )
        chip_metrics.click(
            lambda fb: (
                fb + " Please include concrete financial metrics, growth projections, and CAGR estimates."
            ).strip(),
            inputs=[feedback_input],
            outputs=[feedback_input],
        )
        chip_security.click(
            lambda fb: (
                fb + " Please emphasize enterprise governance, session isolation, and audit trail compliance."
            ).strip(),
            inputs=[feedback_input],
            outputs=[feedback_input],
        )
        chip_executive.click(
            lambda fb: (
                fb + " Please add clear executive bullet points and an architectural blueprint callout."
            ).strip(),
            inputs=[feedback_input],
            outputs=[feedback_input],
        )

        async def on_launch(prompt: str, mode: str) -> tuple[str, str, str, str, str, str, str, str, str]:
            if not prompt.strip():
                return (
                    "",
                    "⚠️ Please enter a prompt or select a template.",
                    "",
                    "Idle",
                    "None",
                    "None",
                    "",
                    "*No active checkpoint.*",
                    render_pipeline_stepper("ready", WorkflowStatus.IDLE, False, mode),
                )

            state = execution_manager.create_session(prompt=prompt, mode=mode, user_id="web_operator")
            state.task = asyncio.create_task(_run_workflow_background(state))

            stepper_html = render_pipeline_stepper("router", WorkflowStatus.RUNNING, False, mode)
            return (
                state.session_id,
                "Status: 🔵 **WORKFLOW STARTED — AGENT EXECUTING...**",
                "Working on intermediate reasoning with real model...",
                "⏳ Real API call in progress...",
                "Executing",
                state.session_id,
                "Processing with configured provider...",
                f"*Agent colony activated. Working on: {prompt[:80]}...*",
                stepper_html,
            )

        async def on_poll(session_id: str, mode: str) -> tuple[str, str, str, str, str, str, str, str, str]:
            if not session_id:
                return (
                    session_id,
                    gr.update(),
                    gr.update(),
                    gr.update(),
                    gr.update(),
                    gr.update(),
                    gr.update(),
                    gr.update(),
                    gr.update(),
                )

            state = execution_manager.get_session(session_id)
            if not state:
                return (
                    session_id,
                    "Status: **SESSION NOT FOUND**",
                    "Session expired or invalid.",
                    "No active checkpoint.",
                    "None",
                    session_id,
                    "",
                    "*Session not found.*",
                    render_pipeline_stepper("ready", WorkflowStatus.IDLE, False, mode),
                )

            pending_list = state.broker.pending()
            is_waiting = len(pending_list) > 0

            if is_waiting:
                state._rendered_done = False
                req = pending_list[0]
                args = req.arguments or {}
                step_name = args.get("step_name", req.tool)
                out = args.get("output", "")
                iter_num = args.get("iteration", 1)
                sugg = args.get("suggested_next_agent", "Next Specialist")
                rsn = args.get("reason", req.reason)

                chk_msg = f"🔔 **WAITING FOR HUMAN SIGN-OFF**: `{step_name}` (Round {iter_num})"
                recom_msg = f"💡 **Suggested Next Agent**: `{sugg}`\n\n📋 **Rationale**: {rsn}"
                status_txt = f"Status: 🟡 **WAITING FOR HUMAN REVIEW ({step_name})**"
                stepper_html = render_pipeline_stepper(step_name, WorkflowStatus.RUNNING, True, mode)
                return (
                    session_id,
                    status_txt,
                    "Workflow paused at a checkpoint. Review candidate in checkpoint panel on right 👉",
                    chk_msg,
                    step_name,
                    session_id,
                    recom_msg,
                    out,
                    stepper_html,
                )

            if state.status == WorkflowStatus.COMPLETED:
                if getattr(state, "_rendered_done", False):
                    return (
                        session_id,
                        gr.update(),
                        gr.update(),
                        gr.update(),
                        gr.update(),
                        gr.update(),
                        gr.update(),
                        gr.update(),
                        gr.update(),
                    )
                state._rendered_done = True
                stepper_html = render_pipeline_stepper("completed", WorkflowStatus.COMPLETED, False, mode)
                return (
                    session_id,
                    "Status: 🟢 **WORKFLOW COMPLETED SUCCESSFULLY**",
                    state.final_output,
                    "✅ **Workflow finished! All checkpoints certified.**",
                    "Completed",
                    session_id,
                    "🎉 All multi-agent stages certified for production release.",
                    "*Workflow completed. Final output is available in the Execution Output panel on the left.*",
                    stepper_html,
                )

            if state.status == WorkflowStatus.ERROR:
                if getattr(state, "_rendered_done", False):
                    return (
                        session_id,
                        gr.update(),
                        gr.update(),
                        gr.update(),
                        gr.update(),
                        gr.update(),
                        gr.update(),
                        gr.update(),
                        gr.update(),
                    )
                state._rendered_done = True
                return (
                    session_id,
                    f"Status: 🔴 **ERROR**: {state.error_message}",
                    f"Execution failed:\n{state.error_message}",
                    "Error during execution.",
                    "Failed",
                    session_id,
                    "",
                    "*Execution halted with an error.*",
                    render_pipeline_stepper("ready", WorkflowStatus.ERROR, False, mode),
                )

            stepper_html = render_pipeline_stepper(state.current_stage, WorkflowStatus.RUNNING, False, mode)
            return (
                session_id,
                f"Status: 🔵 **AGENT EXECUTING ({state.current_stage})...**",
                "Working on intermediate reasoning with real model...",
                "⏳ Real API call in progress...",
                "Executing",
                session_id,
                "Processing with configured provider...",
                "*Agent is generating candidate output via Azure OpenAI / Gemini...*",
                stepper_html,
            )

        async def on_decision(
            session_id: str, action: str, feedback: str, mode: str
        ) -> tuple[str, str, str, str, str, str, str, str, str]:
            if not session_id:
                return await on_poll(session_id, mode)

            state = execution_manager.get_session(session_id)
            if not state:
                return await on_poll(session_id, mode)

            pending = state.broker.pending()
            if not pending:
                return await on_poll(session_id, mode)

            approval_req = pending[0]

            if action == "approve":
                state.broker.resolve(
                    approval_req.id,
                    approved=True,
                    reason="Approved via Web UI",
                    decided_by="web_operator",
                )
            elif action == "modify":
                state.broker.resolve(
                    approval_req.id,
                    approved=True,
                    reason="Modified via Web UI",
                    decided_by="web_operator",
                    edited_arguments={"action": "modify", "feedback": feedback},
                )
            elif action == "reject":
                state.broker.resolve(
                    approval_req.id,
                    approved=False,
                    reason=feedback or "Rejected via Web UI",
                    decided_by="web_operator",
                )

            stepper_html = render_pipeline_stepper(state.current_stage, WorkflowStatus.RUNNING, False, mode)
            return (
                session_id,
                f"Status: 🔵 **DECISION APPLIED ({action.upper()}) — ADVANCING NEXT STAGE...**",
                "Working on intermediate reasoning with real model...",
                "⏳ Processing next workflow stage...",
                "Executing",
                session_id,
                "Processing...",
                "*Generating next stage output via Azure OpenAI / Gemini...*",
                stepper_html,
            )

        async def on_fetch_events(session_id: str) -> tuple[str, dict[str, Any]]:
            if not session_id:
                return "⚠️ Please provide a valid session ID.", {"error": "Missing session ID"}
            state = execution_manager.get_session(session_id)
            if not state:
                return f"❌ Session `{session_id}` not found.", {"error": "Not found"}

            session = await state.session_service.get_session(
                app_name="agentforge", user_id=state.user_id, session_id=session_id
            )
            if not session:
                return f"ℹ️ No events logged yet for session `{session_id}`.", {
                    "session_id": session_id,
                    "events": [],
                }

            event_logs = []
            call_count = 0
            res_count = 0
            for evt in session.events:
                k = evt.kind.value
                if "call" in k.lower():
                    call_count += 1
                elif "result" in k.lower():
                    res_count += 1
                event_logs.append(
                    {
                        "author": evt.author,
                        "kind": evt.kind.value,
                        "data": evt.data,
                        "text_preview": evt.text[:200] if evt.text else None,
                    }
                )

            summary_md = (
                f"### Session Observability Summary: `{session_id}`\n\n"
                f"- **Total Events**: `{len(event_logs)}`\n"
                f"- **Sub-Agent Invocations**: `{call_count}`\n"
                f"- **Completed Sub-Agent Results**: `{res_count}`\n"
                f"- **Current State**: `{state.status.value}`"
            )

            return summary_md, {
                "session_id": session_id,
                "event_count": len(event_logs),
                "events": event_logs,
            }

        ui_outputs = [
            active_session_id,
            status_tracker,
            output_display,
            checkpoint_status,
            active_agent_display,
            session_badge,
            recommendation_display,
            candidate_preview,
            stepper_display,
        ]

        # Auto-polling timer: checks session status every 1.5 seconds automatically
        poll_timer = gr.Timer(value=1.5, active=True)
        poll_timer.tick(
            fn=on_poll,
            inputs=[active_session_id, mode_selector],
            outputs=ui_outputs,
        )

        # Wire click actions
        launch_btn.click(
            fn=on_launch,
            inputs=[prompt_input, mode_selector],
            outputs=ui_outputs,
        )

        poll_btn.click(
            fn=on_poll,
            inputs=[active_session_id, mode_selector],
            outputs=ui_outputs,
        )

        async def on_approve(
            session_id: str, mode: str
        ) -> tuple[str, str, str, str, str, str, str, str, str]:
            return await on_decision(session_id, "approve", "", mode)

        async def on_modify(
            session_id: str, feedback: str, mode: str
        ) -> tuple[str, str, str, str, str, str, str, str, str]:
            return await on_decision(session_id, "modify", feedback, mode)

        async def on_reject(
            session_id: str, feedback: str, mode: str
        ) -> tuple[str, str, str, str, str, str, str, str, str]:
            return await on_decision(session_id, "reject", feedback, mode)

        approve_btn.click(
            fn=on_approve,
            inputs=[active_session_id, mode_selector],
            outputs=ui_outputs,
        )

        modify_btn.click(
            fn=on_modify,
            inputs=[active_session_id, feedback_input, mode_selector],
            outputs=ui_outputs,
        )

        reject_btn.click(
            fn=on_reject,
            inputs=[active_session_id, feedback_input, mode_selector],
            outputs=ui_outputs,
        )

        fetch_events_btn.click(
            fn=on_fetch_events,
            inputs=[inspect_session_input],
            outputs=[timeline_summary, events_json_display],
        )

    return demo


if __name__ == "__main__":
    ui = build_gradio_ui()
    ui.launch(server_name="localhost", server_port=7860, share=False)
