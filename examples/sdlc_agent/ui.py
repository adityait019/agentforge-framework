"""Executive Gradio Web UI for the SEL SDLC Autonomous Multi-Agent Platform."""

from __future__ import annotations

import asyncio
import html
import re
import sys
from pathlib import Path
from typing import Any

# Ensure framework root is in sys.path
_repo_root = Path(__file__).resolve().parent.parent.parent
if str(_repo_root) not in sys.path:
    sys.path.insert(0, str(_repo_root))

import gradio as gr

from examples.sdlc_agent.server import (
    _run_sdlc_background,
    execution_manager,
)
from examples.sdlc_agent.tools.mom_parser import MoMParser
from examples.sdlc_agent.workflows.state import (
    OverallWorkflowStatus,
)

SAMPLE_MOM_TEXT = """# Executive Meeting Minutes: Digital Withdrawal Modernization
**Date**: October 26, 2026  
**Participants**: Head of Retail Banking, Chief Risk Officer, Lead Architect, Product Owner  
**Referenced Jira Tickets**: `DW-1024`, `DW-1025`  

## 1. Business Problem & Objectives
Customer churn analysis reveals a 32% drop-off in retail mobile banking withdrawals due to delayed disbursement. The bank needs to introduce **Instant Micro-Withdrawals** (< $2,500 USD equivalent) with sub-second ledger balance reservation while maintaining automated real-time fraud scoring.

## 2. In-Scope Functional Scope
- Real-time balance holds on the core double-entry ledger before external payment rail dispatch.
- Integration with Cortex Real-Time Fraud Engine via `POST /risk/evaluate`.
- Daily velocity threshold checks ($5,000 cumulative limit for Tier 2 KYC accounts).
- Idempotent API execution via mandatory `X-Idempotency-Key` headers.
- Kafka event publication (`withdrawal.initiated`, `withdrawal.reserved`, `withdrawal.completed`).

## 3. Out-of-Scope Demarcations
- Physical ATM cash dispensed via NFC.
- Cryptocurrency or stablecoin settlement (deferred to Phase 3).

## 4. Non-Functional Constraints
- P99 latency must remain strictly under 850ms for instant micro-withdrawals.
- PCI-DSS Level 1 compliance and immutable CDC audit logging.
"""

CUSTOM_CSS = """
@import url('https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700;800&family=JetBrains+Mono:wght@400;500;600&display=swap');

body, .gradio-container {
    font-family: 'Plus Jakarta Sans', -apple-system, BlinkMacSystemFont, sans-serif !important;
    max-width: 1560px !important;
    margin: auto !important;
}

/* Executive Header */
.executive-hero {
    background: linear-gradient(135deg, rgba(15, 23, 42, 0.98) 0%, rgba(30, 41, 59, 0.92) 100%);
    border: 1px solid rgba(99, 102, 241, 0.35);
    border-radius: 16px;
    padding: 24px 30px;
    margin-bottom: 20px;
    box-shadow: 0 12px 36px rgba(0, 0, 0, 0.35), inset 0 1px 0 rgba(255, 255, 255, 0.1);
}

.hero-title-row {
    display: flex;
    justify-content: space-between;
    align-items: center;
    flex-wrap: wrap;
    gap: 16px;
}

.hero-title {
    font-size: 26px !important;
    font-weight: 800 !important;
    margin: 0 !important;
    background: linear-gradient(120deg, #ffffff 0%, #cbd5e1 100%);
    -webkit-background-clip: text;
    -webkit-text-fill-color: transparent;
    letter-spacing: -0.5px;
}

.hero-subtitle {
    font-size: 13.5px !important;
    color: #94a3b8 !important;
    margin-top: 4px !important;
}

.telemetry-row {
    display: flex;
    gap: 10px;
    align-items: center;
}

.telemetry-pill {
    display: inline-flex;
    align-items: center;
    gap: 7px;
    padding: 5px 13px;
    border-radius: 9999px;
    font-size: 12px;
    font-weight: 600;
    background: rgba(30, 41, 59, 0.85);
    border: 1px solid rgba(148, 163, 184, 0.2);
    color: #f1f5f9;
}

.telemetry-live {
    background: rgba(16, 185, 129, 0.15);
    border-color: rgba(16, 185, 129, 0.4);
    color: #34d399;
}

.pulse-dot {
    width: 8px;
    height: 8px;
    border-radius: 50%;
    background-color: #10b981;
    display: inline-block;
    box-shadow: 0 0 0 0 rgba(16, 185, 129, 0.7);
    animation: pulse 1.8s infinite;
}

@keyframes pulse {
    0% { transform: scale(0.95); box-shadow: 0 0 0 0 rgba(16, 185, 129, 0.7); }
    70% { transform: scale(1); box-shadow: 0 0 0 8px rgba(16, 185, 129, 0); }
    100% { transform: scale(0.95); box-shadow: 0 0 0 0 rgba(16, 185, 129, 0); }
}

/* Rendered Markdown Aesthetics */
.rendered-markdown-container {
    background: rgba(15, 23, 42, 0.75) !important;
    border: 1px solid rgba(99, 102, 241, 0.28) !important;
    border-radius: 12px !important;
    padding: 22px 26px !important;
    min-height: 280px !important;
    max-height: 560px !important;
    overflow-y: auto !important;
    box-shadow: inset 0 2px 12px rgba(0, 0, 0, 0.35) !important;
    line-height: 1.7 !important;
}

.rendered-markdown-container h1 {
    font-size: 21px !important;
    font-weight: 800 !important;
    color: #f8fafc !important;
    border-bottom: 2px solid rgba(99, 102, 241, 0.4) !important;
    padding-bottom: 8px !important;
    margin-top: 14px !important;
    margin-bottom: 12px !important;
}

.rendered-markdown-container h2 {
    font-size: 17px !important;
    font-weight: 700 !important;
    color: #e2e8f0 !important;
    border-bottom: 1px solid rgba(148, 163, 184, 0.2) !important;
    padding-bottom: 6px !important;
    margin-top: 18px !important;
    margin-bottom: 10px !important;
}

.rendered-markdown-container h3 {
    font-size: 15px !important;
    font-weight: 700 !important;
    color: #cbd5e1 !important;
    margin-top: 14px !important;
    margin-bottom: 8px !important;
}

.rendered-markdown-container p, .rendered-markdown-container li {
    font-size: 13.5px !important;
    color: #cbd5e1 !important;
    line-height: 1.7 !important;
}

.rendered-markdown-container blockquote {
    border-left: 4px solid #6366f1 !important;
    background: rgba(99, 102, 241, 0.1) !important;
    padding: 10px 16px !important;
    margin: 12px 0 !important;
    border-radius: 0 8px 8px 0 !important;
    color: #e0e7ff !important;
}

.rendered-markdown-container pre {
    background: #0f172a !important;
    border: 1px solid rgba(148, 163, 184, 0.22) !important;
    border-radius: 8px !important;
    padding: 14px !important;
    overflow-x: auto !important;
    font-family: 'JetBrains Mono', monospace !important;
    font-size: 13px !important;
}

.rendered-markdown-container code {
    font-family: 'JetBrains Mono', monospace !important;
    background: rgba(99, 102, 241, 0.15) !important;
    color: #a5b4fc !important;
    padding: 2px 6px !important;
    border-radius: 4px !important;
    font-size: 12.5px !important;
}

.rendered-markdown-container table {
    width: 100% !important;
    border-collapse: collapse !important;
    margin: 16px 0 !important;
}

.rendered-markdown-container th {
    background: rgba(30, 41, 59, 0.85) !important;
    color: #f8fafc !important;
    padding: 10px 14px !important;
    border: 1px solid rgba(148, 163, 184, 0.25) !important;
    text-align: left !important;
    font-weight: 700 !important;
}

.rendered-markdown-container td {
    padding: 9px 14px !important;
    border: 1px solid rgba(148, 163, 184, 0.18) !important;
    color: #cbd5e1 !important;
}

.rendered-markdown-container tr:nth-child(even) {
    background: rgba(30, 41, 59, 0.35) !important;
}

/* Mermaid SVG Display */
.mermaid {
    text-align: center !important;
    margin: 20px auto !important;
    background: rgba(15, 23, 42, 0.6) !important;
    border-radius: 8px !important;
    padding: 16px !important;
}

/* Stage Stepper Badges */
.stage-badge {
    padding: 3px 10px;
    border-radius: 6px;
    font-size: 11px;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.5px;
}

.badge-approved { background: rgba(16, 185, 129, 0.2); color: #34d399; border: 1px solid rgba(16, 185, 129, 0.4); }
.badge-running { background: rgba(59, 130, 246, 0.2); color: #60a5fa; border: 1px solid rgba(59, 130, 246, 0.4); }
.badge-pending { background: rgba(245, 158, 11, 0.2); color: #fbbf24; border: 1px solid rgba(245, 158, 11, 0.4); }
.badge-queued { background: rgba(148, 163, 184, 0.12); color: #94a3b8; border: 1px solid rgba(148, 163, 184, 0.2); }

/* Event Stream & Traces Aesthetic */
.events-feed-container {
    background: rgba(15, 23, 42, 0.75) !important;
    border: 1px solid rgba(99, 102, 241, 0.28) !important;
    border-radius: 12px !important;
    padding: 16px !important;
    min-height: 280px !important;
    max-height: 560px !important;
    overflow-y: auto !important;
    box-shadow: inset 0 2px 12px rgba(0, 0, 0, 0.35) !important;
}

.event-timeline-container {
    background: rgba(15, 23, 42, 0.8) !important;
    border: 1px solid rgba(99, 102, 241, 0.3) !important;
    border-radius: 14px !important;
    padding: 22px !important;
    max-height: 640px !important;
    overflow-y: auto !important;
    box-shadow: inset 0 2px 14px rgba(0, 0, 0, 0.4) !important;
}

.events-scroll-container {
    max-height: 540px;
    overflow-y: auto;
    padding-right: 6px;
}

.events-scroll-container::-webkit-scrollbar {
    width: 6px;
}

.events-scroll-container::-webkit-scrollbar-thumb {
    background: rgba(99, 102, 241, 0.35);
    border-radius: 4px;
}

.event-metrics-grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
    gap: 12px;
    margin-bottom: 20px;
}

.event-metric-card {
    background: rgba(30, 41, 59, 0.7);
    border: 1px solid rgba(148, 163, 184, 0.2);
    border-radius: 10px;
    padding: 14px 18px;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    box-shadow: 0 4px 12px rgba(0, 0, 0, 0.25);
    transition: transform 0.2s ease;
}

.event-metric-card:hover {
    transform: translateY(-2px);
    border-color: rgba(99, 102, 241, 0.45);
}

.event-metric-num {
    font-size: 26px;
    font-weight: 800;
    line-height: 1.2;
}

.event-metric-label {
    font-size: 11.5px;
    font-weight: 600;
    color: #94a3b8;
    text-transform: uppercase;
    letter-spacing: 0.5px;
    margin-top: 4px;
}

.event-item {
    background: rgba(15, 23, 42, 0.65);
    border: 1px solid rgba(148, 163, 184, 0.16);
    border-left: 4px solid #6366f1;
    border-radius: 8px;
    padding: 12px 16px;
    margin-bottom: 10px;
    transition: all 0.2s ease;
}

.event-item:hover {
    background: rgba(30, 41, 59, 0.85);
    border-color: rgba(99, 102, 241, 0.4);
    box-shadow: 0 4px 14px rgba(0, 0, 0, 0.25);
}

.event-item.kind-agent_call { border-left-color: #818cf8; }
.event-item.kind-tool_call { border-left-color: #38bdf8; }
.event-item.kind-tool_result { border-left-color: #06b6d4; }
.event-item.kind-skill_call { border-left-color: #ec4899; }
.event-item.kind-hitl_gate { border-left-color: #f59e0b; }
.event-item.kind-evaluation { border-left-color: #10b981; }
.event-item.kind-stage { border-left-color: #a855f7; }

.event-header {
    display: flex;
    justify-content: space-between;
    align-items: center;
    margin-bottom: 6px;
}

.event-badge {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    font-size: 11px;
    font-weight: 700;
    padding: 2.5px 9px;
    border-radius: 9999px;
    text-transform: uppercase;
    letter-spacing: 0.5px;
}

.badge-kind-agent_call { background: rgba(129, 140, 248, 0.18); color: #a5b4fc; border: 1px solid rgba(129, 140, 248, 0.35); }
.badge-kind-tool_call { background: rgba(56, 189, 248, 0.18); color: #7dd3fc; border: 1px solid rgba(56, 189, 248, 0.35); }
.badge-kind-tool_result { background: rgba(6, 182, 212, 0.18); color: #67e8f9; border: 1px solid rgba(6, 182, 212, 0.35); }
.badge-kind-skill_call { background: rgba(236, 72, 153, 0.18); color: #f472b6; border: 1px solid rgba(236, 72, 153, 0.35); }
.badge-kind-hitl_gate { background: rgba(245, 158, 11, 0.18); color: #fcd34d; border: 1px solid rgba(245, 158, 11, 0.35); }
.badge-kind-evaluation { background: rgba(16, 185, 129, 0.18); color: #6ee7b7; border: 1px solid rgba(16, 185, 129, 0.35); }
.badge-kind-stage { background: rgba(168, 85, 247, 0.18); color: #d8b4fe; border: 1px solid rgba(168, 85, 247, 0.35); }

.event-time {
    font-family: 'JetBrains Mono', monospace;
    font-size: 11.5px;
    color: #94a3b8;
}

.event-title {
    font-size: 13.5px;
    font-weight: 700;
    color: #f1f5f9;
    margin: 0;
}

.event-author {
    font-size: 12px;
    font-weight: 600;
    color: #cbd5e1;
    margin-right: 6px;
}

.event-details {
    margin-top: 6px;
    font-family: 'JetBrains Mono', monospace;
    font-size: 12px;
    color: #cbd5e1;
    background: rgba(0, 0, 0, 0.3);
    padding: 6px 10px;
    border-radius: 6px;
    border: 1px solid rgba(148, 163, 184, 0.1);
    word-break: break-all;
    white-space: pre-wrap;
}
"""

MERMAID_JS = """
<script src="https://cdn.jsdelivr.net/npm/mermaid@10/dist/mermaid.min.js"></script>
<script>
    document.addEventListener("DOMContentLoaded", function() {
        try {
            mermaid.initialize({ startOnLoad: true, theme: 'dark', securityLevel: 'loose' });
        } catch(e) {}
    });
    function renderMermaidDiagrams() {
        try {
            var targets = document.querySelectorAll("pre code.language-mermaid, pre code.language-mermaid-svg, pre.language-mermaid code");
            targets.forEach(function(codeEl) {
                var preEl = codeEl.closest("pre");
                if (preEl && !preEl.getAttribute("data-mermaid-done")) {
                    preEl.setAttribute("data-mermaid-done", "true");
                    var diagramText = codeEl.textContent.trim();
                    var container = document.createElement("div");
                    container.className = "mermaid";
                    container.textContent = diagramText;
                    preEl.style.display = "none";
                    preEl.parentNode.insertBefore(container, preEl);
                    try {
                        mermaid.run({ nodes: [container] });
                    } catch(err) {
                        preEl.style.display = "block";
                    }
                }
            });
        } catch(e) {}
    }
    setInterval(renderMermaidDiagrams, 800);
</script>
"""


def clean_markdown_fences(text: str) -> str:
    """Strip wrapping ```markdown or ```md code fences so it renders as HTML in gr.Markdown."""
    if not text:
        return ""
    cleaned = text.strip()
    pattern = re.compile(r"^```(?:markdown|md|text)?\s*\n(.*?)\n```$", re.DOTALL | re.IGNORECASE)
    match = pattern.match(cleaned)
    if match:
        cleaned = match.group(1).strip()
    elif cleaned.startswith("```markdown\n"):
        cleaned = cleaned[len("```markdown\n") :].strip()
    elif cleaned.startswith("```md\n"):
        cleaned = cleaned[len("```md\n") :].strip()
    elif cleaned.startswith("```\n") and not cleaned.startswith("```mermaid"):
        cleaned = cleaned[len("```\n") :].strip()
    return cleaned


def render_event_metrics_html(events: list[dict[str, Any]]) -> str:
    """Render executive KPI counters for execution events."""
    total = len(events)
    agent_calls = sum(1 for e in events if e.get("kind") == "agent_call")
    tool_calls = sum(1 for e in events if e.get("kind") in ("tool_call", "tool_result"))
    skill_calls = sum(1 for e in events if e.get("kind") == "skill_call")
    eval_calls = sum(1 for e in events if e.get("kind") == "evaluation")
    hitl_calls = sum(1 for e in events if e.get("kind") == "hitl_gate")

    return f"""
    <div class="event-metrics-grid">
        <div class="event-metric-card">
            <span class="event-metric-num" style="color: #60a5fa;">{total}</span>
            <span class="event-metric-label">⚡ Total Events</span>
        </div>
        <div class="event-metric-card">
            <span class="event-metric-num" style="color: #818cf8;">{agent_calls}</span>
            <span class="event-metric-label">🤖 Agent Dispatches</span>
        </div>
        <div class="event-metric-card">
            <span class="event-metric-num" style="color: #38bdf8;">{tool_calls}</span>
            <span class="event-metric-label">🛠️ Tool Invocations</span>
        </div>
        <div class="event-metric-card">
            <span class="event-metric-num" style="color: #ec4899;">{skill_calls}</span>
            <span class="event-metric-label">📚 Skills Activated</span>
        </div>
        <div class="event-metric-card">
            <span class="event-metric-num" style="color: #34d399;">{eval_calls}</span>
            <span class="event-metric-label">📊 Quality Rubrics</span>
        </div>
        <div class="event-metric-card">
            <span class="event-metric-num" style="color: #f59e0b;">{hitl_calls}</span>
            <span class="event-metric-label">⚖️ Governance Gates</span>
        </div>
    </div>
    """


def render_events_html(events: list[dict[str, Any]], max_items: int = 80) -> str:
    """Render real-time execution events feed into interactive styled HTML cards."""
    if not events:
        return (
            '<div style="text-align: center; padding: 40px 20px; color: #94a3b8; font-style: italic;">'
            "⚡ No execution events captured yet. Launch the pipeline to track Agent Calls, Tool Invocations, "
            "Dynamic Skill Loads, and Governance Gates in real time."
            "</div>"
        )

    # Show newest events first
    display_events = list(reversed(events))[:max_items]
    items_html = []

    for evt in display_events:
        kind = evt.get("kind", "event")
        author = evt.get("author", "Framework")
        title = evt.get("title", "")
        details = evt.get("details", "")
        badge = evt.get("badge", kind.upper())
        icon = evt.get("icon", "⚡")
        timestamp = evt.get("timestamp", "")

        safe_title = html.escape(str(title))
        safe_author = html.escape(str(author))
        safe_details = html.escape(str(details))

        details_block = ""
        if safe_details:
            details_block = f'<div class="event-details">{safe_details}</div>'

        items_html.append(
            f'<div class="event-item kind-{kind}">'
            f'  <div class="event-header">'
            f'    <div style="display: flex; align-items: center; gap: 8px;">'
            f'      <span class="event-badge badge-kind-{kind}">{icon} {badge}</span>'
            f'      <span class="event-author">{safe_author}</span>'
            f"    </div>"
            f'    <span class="event-time">{timestamp}</span>'
            f"  </div>"
            f'  <div class="event-title">{safe_title}</div>'
            f"  {details_block}"
            f"</div>"
        )

    return f'<div class="events-scroll-container">{"".join(items_html)}</div>'


def create_sdlc_ui() -> gr.Blocks:
    with gr.Blocks(title="SEL SDLC Autonomous Multi-Agent Studio") as demo:
        # State variables
        current_session_id = gr.State("")

        # 1. Executive Studio Header
        gr.HTML(
            """
            <div class="executive-hero">
                <div class="hero-title-row">
                    <div>
                        <h1 class="hero-title">🚀 SEL SDLC Autonomous Multi-Agent Studio</h1>
                        <p class="hero-subtitle">
                            Grounding business requirements into verified CRD, INVEST User Stories with BDD, and System Design with Mermaid Diagrams
                        </p>
                    </div>
                    <div class="telemetry-row">
                        <div class="telemetry-pill telemetry-live">
                            <span class="pulse-dot"></span>
                            <span>RAG API: Connected (digital_withdrawal)</span>
                        </div>
                        <div class="telemetry-pill">
                            <span>Governance: HITL Active</span>
                        </div>
                        <div class="telemetry-pill">
                            <span>Evaluator Quality Gates: 85 - 90/100</span>
                        </div>
                    </div>
                </div>
            </div>
            """
        )

        with gr.Tabs():
            # -------------------------------------------------------------
            # TAB 1: Studio Console
            # -------------------------------------------------------------
            with gr.Tab("Studio Console", id="tab_console"):
                with gr.Row():
                    # Left Column: Input and Setup
                    with gr.Column(scale=5):
                        gr.Markdown("### 📋 Intake & Initiation Configuration")
                        gr.Dropdown(
                            label="Target RAG Application Profile",
                            choices=["digital_withdrawal"],
                            value="digital_withdrawal",
                            interactive=True,
                        )
                        intake_mode_radio = gr.Radio(
                            label="SDLC Intake Mode",
                            choices=[
                                ("Mode A: MoM Document / Specification Ingestion", "mom_upload"),
                                (
                                    "Mode B: Autonomous RAG Knowledge Exploration (Zero Upload)",
                                    "rag_discovery",
                                ),
                            ],
                            value="mom_upload",
                            interactive=True,
                        )

                        with gr.Group():
                            mom_file_input = gr.File(
                                label="Upload Meeting Minutes / Spec (.md, .txt, .json)",
                                file_types=[".md", ".txt", ".json", ".docx"],
                            )
                            with gr.Tabs():
                                with gr.Tab("👁️ Rendered MoM View"):
                                    prompt_preview = gr.Markdown(
                                        value=SAMPLE_MOM_TEXT,
                                        sanitize_html=False,
                                        elem_classes=["rendered-markdown-container"],
                                    )
                                with gr.Tab("✎ Raw Text / Edit"):
                                    prompt_input = gr.Textbox(
                                        label="Business Initiative / Direct Instructions",
                                        placeholder="Enter requirements or edit ingested MoM text...",
                                        value=SAMPLE_MOM_TEXT,
                                        lines=12,
                                    )
                            with gr.Row():
                                load_sample_btn = gr.Button(
                                    "📄 Load Sample MoM", size="sm", variant="secondary"
                                )
                                clear_input_btn = gr.Button("🗑️ Clear", size="sm", variant="secondary")

                        with gr.Row():
                            launch_btn = gr.Button("▶ Launch SDLC Pipeline", variant="primary", size="lg")
                            stop_btn = gr.Button("⏹ Stop Session", variant="stop", size="lg")

                    # Right Column: Live Deliverable Stream & Telemetry
                    with gr.Column(scale=7):
                        gr.Markdown("### 📡 Live Execution & Deliverable Stream")
                        active_stage_display = gr.Textbox(
                            label="Current Stage & Activity",
                            value="System Ready. Configure inputs and click 'Launch SDLC Pipeline'.",
                            interactive=False,
                        )

                        with gr.Row():
                            stage_1_badge = gr.Markdown("**Stage 1 (CRD)**: `QUEUED`")
                            stage_2_badge = gr.Markdown("**Stage 2 (Stories)**: `QUEUED`")
                            stage_3_badge = gr.Markdown("**Stage 3 (Arch)**: `QUEUED`")

                        with gr.Tabs():
                            with gr.Tab("👁️ Rendered Artifact Stream"):
                                live_artifact_stream = gr.Markdown(
                                    "*Artifact content will render here in real-time as the agents progress through CRD, User Stories with BDD, and Architecture diagrams...*",
                                    sanitize_html=False,
                                    elem_classes=["rendered-markdown-container"],
                                )
                            with gr.Tab("⚡ Live Events (Agent, Tool, Skill)"):
                                live_events_feed = gr.HTML(
                                    value=render_events_html([]),
                                    elem_classes=["events-feed-container"],
                                )
                            with gr.Tab("📋 Stage Telemetry Logs"):
                                live_logs = gr.Textbox(
                                    label="Real-Time Stage Telemetry & Quality Gate Events",
                                    value="[00:00:00] Studio initialized. Waiting for task dispatch...",
                                    lines=14,
                                    interactive=False,
                                    autoscroll=True,
                                )

                # Bottom Panel: Active HITL Review & Decision Console
                with gr.Group():
                    gr.Markdown("---")
                    with gr.Row(visible=True):
                        with gr.Column():
                            gr.Markdown(
                                "### ⚖️ Active Human-In-The-Loop Governance Gate\n"
                                "*The automated Evaluator loop benchmarks the deliverable against strict quality rubrics before pausing here for your explicit sign-off.*"
                            )
                            hitl_status_text = gr.Markdown(
                                "**Status**: *No checkpoint currently awaiting review.*"
                            )

                            with gr.Tabs():
                                with gr.Tab("👁️ Rendered Deliverable Preview"):
                                    hitl_preview = gr.Markdown(
                                        "*Pending checkpoint deliverable will render here with full formatting, tables, and diagrams.*",
                                        sanitize_html=False,
                                        elem_classes=["rendered-markdown-container"],
                                    )
                                with gr.Tab("✎ In-line Editor (Approve with Edits)"):
                                    hitl_editor = gr.Textbox(
                                        label="Edit deliverable text directly prior to clicking 'Approve with Edits'",
                                        lines=14,
                                        interactive=True,
                                    )

                            hitl_feedback = gr.Textbox(
                                label="Reviewer Feedback / Guidance for Regeneration",
                                placeholder="Enter instructions if requesting revision...",
                                lines=2,
                                interactive=True,
                            )

                            with gr.Row():
                                approve_btn = gr.Button("✓ Approve Deliverable", variant="primary", size="lg")
                                approve_edit_btn = gr.Button(
                                    "✎ Approve with Edits", variant="secondary", size="lg"
                                )
                                regen_btn = gr.Button(
                                    "↻ Request Regeneration", variant="secondary", size="lg"
                                )
                                reject_btn = gr.Button("✕ Reject Stage", variant="stop", size="lg")

            # -------------------------------------------------------------
            # TAB 2: Live Pipeline Stepper & Evaluation Breakdown
            # -------------------------------------------------------------
            with gr.Tab("Pipeline Stepper & Gates", id="tab_stepper"):
                gr.Markdown("### 📊 Autonomous Quality Gates & Evaluator Rubrics")
                with gr.Row():
                    with gr.Column():
                        gr.Markdown(
                            "#### Stage 1: SDLC-01 Source Intake (CRD)\n"
                            "- **Quality Rubric**: Traceability (25%), Zero Hallucination (25%), Scope Boundaries (25%), Template Conformance (25%)\n"
                            "- **Passing Threshold**: **85/100**\n"
                            "- **Deliverable**: `CRD_{session_id}.md`"
                        )
                        crd_eval_display = gr.JSON(label="Stage 1 Evaluation Result", value={})

                    with gr.Column():
                        gr.Markdown(
                            "#### Stage 2: SDLC-02 User Stories & BDD\n"
                            "- **Quality Rubric**: INVEST Criteria (25%), Given-When-Then BDD (25%), Edge Cases (25%), CRD Traceability (25%)\n"
                            "- **Passing Threshold**: **90/100**\n"
                            "- **Deliverable**: `USER_STORIES_{session_id}.md`"
                        )
                        stories_eval_display = gr.JSON(label="Stage 2 Evaluation Result", value={})

                    with gr.Column():
                        gr.Markdown(
                            "#### Stage 3: SDLC-03 Solution Architecture\n"
                            "- **Quality Rubric**: Mermaid Syntax (25%), REST Contracts (25%), Security & Audit (25%), Feasibility (25%)\n"
                            "- **Passing Threshold**: **90/100**\n"
                            "- **Deliverable**: `SOLUTION_ARCHITECTURE_{session_id}.md`"
                        )
                        arch_eval_display = gr.JSON(label="Stage 3 Evaluation Result", value={})

            # -------------------------------------------------------------
            # TAB 3: Event Stream & Framework Traces
            # -------------------------------------------------------------
            with gr.Tab("⚡ Event Stream & Traces", id="tab_events"):
                gr.Markdown("### ⚡ SEL Framework Event Bus & Multi-Agent Telemetry Traces")
                gr.Markdown(
                    "*Real-time observable stream of Sub-Agent Dispatches, Tool Invocations (`query_rag_knowledge`, `get_rag_envelope`), Dynamic Skill Activations (`crd-parsing`, `architecture-diagrams`), Evaluator Rubric Evaluations, and HITL Governance Checkpoints.*"
                )
                events_metrics_bar = gr.HTML(value=render_event_metrics_html([]))
                full_events_feed = gr.HTML(
                    value=render_events_html([]),
                    elem_classes=["event-timeline-container"],
                )

            # -------------------------------------------------------------
            # TAB 4: Artifact Vault & Visual Diagrams
            # -------------------------------------------------------------
            with gr.Tab("Artifact Vault & Diagrams", id="tab_artifacts"):
                gr.Markdown("### 📦 Deliverable Package & System Architecture Visualizer")
                with gr.Row():
                    refresh_artifacts_btn = gr.Button("🔄 Refresh Deliverables Vault", size="sm")
                    download_zip_btn = gr.File(label="Download Complete Package (.zip)", interactive=False)

                with gr.Tabs():
                    with gr.Tab("CRD (Change Request Document)"):
                        crd_preview = gr.Markdown(
                            "*No CRD generated yet.*",
                            sanitize_html=False,
                            elem_classes=["rendered-markdown-container"],
                        )
                    with gr.Tab("User Stories & Acceptance Criteria"):
                        stories_preview = gr.Markdown(
                            "*No User Stories generated yet.*",
                            sanitize_html=False,
                            elem_classes=["rendered-markdown-container"],
                        )
                    with gr.Tab("Solution Architecture & Mermaid Diagrams"):
                        arch_preview = gr.Markdown(
                            "*No Solution Architecture generated yet.*",
                            sanitize_html=False,
                            elem_classes=["rendered-markdown-container"],
                        )
                    with gr.Tab("Manifest & Audit Trail (JSON)"):
                        manifest_preview = gr.JSON(label="Audit Trail Manifest", value={})

            # -------------------------------------------------------------
            # TAB 4: Conversational SDLC Advisory
            # -------------------------------------------------------------
            with gr.Tab("Conversational Advisory", id="tab_advisory"):
                gr.Markdown("### 💬 Cortex SDLC Solutions Consultant (GeneralTalkAgent)")
                chatbot = gr.Chatbot(label="SDLC Expert Chat", height=450)
                chat_msg = gr.Textbox(
                    placeholder="Ask a question about BDD, C4 models, agentforge, or Digital Withdrawal architecture..."
                )
                chat_send_btn = gr.Button("Send", variant="primary")

        # -------------------------------------------------------------
        # Event Handlers & Callbacks
        # -------------------------------------------------------------

        def on_load_sample() -> tuple[str, str, Any, Any]:
            gr.Info("📄 Sample MoM Specification Loaded!")
            return (
                SAMPLE_MOM_TEXT,
                SAMPLE_MOM_TEXT,
                gr.update(value="✓ Sample Loaded!"),
                gr.update(value="🗑️ Clear"),
            )

        load_sample_btn.click(
            fn=on_load_sample,
            outputs=[prompt_input, prompt_preview, load_sample_btn, clear_input_btn],
        )

        def on_clear_input() -> tuple[str, str, Any, Any]:
            gr.Info("🗑️ Ingestion text cleared.")
            return (
                "",
                "*No input content.*",
                gr.update(value="📄 Load Sample MoM"),
                gr.update(value="✓ Cleared!"),
            )

        clear_input_btn.click(
            fn=on_clear_input,
            outputs=[prompt_input, prompt_preview, load_sample_btn, clear_input_btn],
        )

        def on_file_upload(file: Any) -> tuple[str, str, Any]:
            if not file:
                return "", "*No input content.*", gr.update(value="📄 Load Sample MoM")
            filename = Path(file.name).name
            gr.Info(f"📁 Ingesting {filename}...")
            parsed = MoMParser.parse_file(file.name)
            md = parsed.to_markdown()
            gr.Info(f"✓ {filename} parsed and converted to markdown specification!")
            return md, md, gr.update(value="📄 Load Sample MoM")

        mom_file_input.change(
            fn=on_file_upload,
            inputs=[mom_file_input],
            outputs=[prompt_input, prompt_preview, load_sample_btn],
        )

        def on_prompt_change(text: str) -> tuple[str, Any, Any]:
            cleaned = clean_markdown_fences(text)
            return cleaned, gr.update(value="📄 Load Sample MoM"), gr.update(value="🗑️ Clear")

        prompt_input.change(
            fn=on_prompt_change,
            inputs=[prompt_input],
            outputs=[prompt_preview, load_sample_btn, clear_input_btn],
        )

        async def on_launch(
            prompt: str, mode: str
        ) -> tuple[str, str, str, str, str, str, str, str, str, Any, Any]:
            if not prompt or not prompt.strip():
                gr.Warning("Please enter or load requirements before launching.")
                return (
                    "",
                    "Error: Requirements input is empty.",
                    "Input is required to launch pipeline.",
                    "*No content.*",
                    "**Stage 1 (CRD)**: `QUEUED`",
                    "**Stage 2 (Stories)**: `QUEUED`",
                    render_events_html([]),
                    render_events_html([]),
                    render_event_metrics_html([]),
                    gr.update(value="▶ Launch SDLC Pipeline"),
                    gr.update(value="⏹ Stop Session"),
                )

            gr.Info("🚀 Launching SDLC autonomous pipeline...")
            handle = execution_manager.create_session(
                prompt=prompt,
                intake_mode=mode,
                file_content=prompt,
            )
            # Spawn background pipeline execution
            task = asyncio.create_task(_run_sdlc_background(handle))
            handle.task = task
            init_log = f"[{handle.session_id}] Launched pipeline in {mode} mode.\nWaiting for Stage 1..."
            init_events = [
                {
                    "id": "evt_0",
                    "timestamp": "Now",
                    "kind": "stage",
                    "author": "PipelineOrchestrator",
                    "title": f"SDLC Pipeline Dispatched ({mode})",
                    "details": f"Session ID: {handle.session_id}",
                    "badge": "LAUNCH",
                    "icon": "🚀",
                }
            ]
            init_events_html = render_events_html(init_events)
            init_metrics_html = render_event_metrics_html(init_events)
            return (
                handle.session_id,
                f"🚀 Running Stage 1: Source Intake (SDLC-01) [Session: {handle.session_id}]",
                init_log,
                "*Pipeline started. Stage 1 CRD is generating...*",
                "**Stage 1 (CRD)**: `RUNNING`",
                "**Stage 2 (Stories)**: `QUEUED`",
                init_events_html,
                init_events_html,
                init_metrics_html,
                gr.update(value="🚀 Pipeline Running..."),
                gr.update(value="⏹ Stop Session"),
            )

        launch_btn.click(
            fn=on_launch,
            inputs=[prompt_input, intake_mode_radio],
            outputs=[
                current_session_id,
                active_stage_display,
                live_logs,
                live_artifact_stream,
                stage_1_badge,
                stage_2_badge,
                live_events_feed,
                full_events_feed,
                events_metrics_bar,
                launch_btn,
                stop_btn,
            ],
        )

        def on_stop(session_id: str) -> tuple[str, Any, Any]:
            if not session_id:
                gr.Warning("No active pipeline session to stop.")
                return (
                    "No active session.",
                    gr.update(value="▶ Launch SDLC Pipeline"),
                    gr.update(value="⏹ Stop Session"),
                )
            handle = execution_manager.get_session(session_id)
            if handle:
                if handle.task and not handle.task.done():
                    handle.task.cancel()
                handle.state.status = OverallWorkflowStatus.STOPPED
                handle.state.active_stage = "Pipeline Stopped by User"
                handle.state.log("Pipeline stopped by operator via UI Stop button.")
                handle.state.record_event(
                    kind="stage",
                    author="HumanOperator",
                    title="Session Halted",
                    details="User clicked 'Stop Session' in Studio Console",
                    badge="STOPPED",
                    icon="⏹",
                )
            gr.Info("⏹ Pipeline execution halted.")
            return (
                "⏹ Pipeline Stopped by Operator.",
                gr.update(value="▶ Launch SDLC Pipeline"),
                gr.update(value="✓ Stopped"),
            )

        stop_btn.click(
            fn=on_stop,
            inputs=[current_session_id],
            outputs=[active_stage_display, launch_btn, stop_btn],
        )

        # Sync editor input to rendered preview
        hitl_editor.change(
            fn=lambda text: clean_markdown_fences(text) or "*No deliverable content to render.*",
            inputs=[hitl_editor],
            outputs=[hitl_preview],
        )

        async def poll_session_state(
            session_id: str,
        ) -> tuple[
            str,
            str,
            str,
            str,
            str,
            str,
            str,
            str,
            str,
            dict,
            dict,
            dict,
            str,
            str,
            str,
            dict,
            Any,
            str,
            str,
            str,
        ]:
            if not session_id:
                return (
                    "System Idle",
                    "No active session",
                    "*No active pipeline running.*",
                    "**Stage 1**: `NOT STARTED`",
                    "**Stage 2**: `NOT STARTED`",
                    "**Stage 3**: `NOT STARTED`",
                    "*No checkpoint deliverable.*",
                    "",
                    "No pending review",
                    {},
                    {},
                    {},
                    "*No CRD generated yet.*",
                    "*No User Stories generated yet.*",
                    "*No Solution Architecture generated yet.*",
                    {},
                    None,
                    render_events_html([]),
                    render_events_html([]),
                    render_event_metrics_html([]),
                )

            handle = execution_manager.get_session(session_id)
            if not handle:
                return (
                    "Session not found",
                    "",
                    "*Session expired or not found.*",
                    "**Stage 1**: `ERROR`",
                    "**Stage 2**: `ERROR`",
                    "**Stage 3**: `ERROR`",
                    "*Error*",
                    "",
                    "Session expired or not found",
                    {},
                    {},
                    {},
                    "",
                    "",
                    "",
                    {},
                    None,
                    render_events_html([]),
                    render_events_html([]),
                    render_event_metrics_html([]),
                )

            st = handle.state
            log_text = "\n".join(st.logs)

            # Stage badges
            b1 = f"**Stage 1 (CRD)**: `{st.stage_1_status.value.upper()}`"
            b2 = f"**Stage 2 (Stories)**: `{st.stage_2_status.value.upper()}`"
            b3 = f"**Stage 3 (Arch)**: `{st.stage_3_status.value.upper()}`"

            # Check pending HITL
            pending_desc = "No pending review."
            editor_content = ""
            for _req_id, (req, _fut) in handle.broker._pending.items():
                title = req.arguments.get("stage_title", "SDLC Stage")
                eval_info = req.arguments.get("evaluation", {})
                score = eval_info.get("score", "N/A")
                passed = eval_info.get("passed", False)
                pending_desc = f"**Pending Human Sign-Off**: {title} — Evaluator Score: **{score}/100** ({'PASSED' if passed else 'DEFECTS NOTED'})"
                editor_content = req.arguments.get("draft_content", "")
                break

            # Live artifact stream: show the most recently advanced artifact
            if st.arch_final or st.arch_draft:
                raw_stream = st.arch_final or st.arch_draft
            elif st.stories_final or st.stories_draft:
                raw_stream = st.stories_final or st.stories_draft
            elif st.crd_final or st.crd_draft:
                raw_stream = st.crd_final or st.crd_draft
            else:
                raw_stream = "*Awaiting first deliverable from Stage 1 (SDLC-01)...*"
            live_stream = clean_markdown_fences(raw_stream)

            # Evaluator summaries
            e1 = st.crd_evaluation.to_dict() if st.crd_evaluation else {}
            e2 = st.stories_evaluation.to_dict() if st.stories_evaluation else {}
            e3 = st.arch_evaluation.to_dict() if st.arch_evaluation else {}

            # Artifact previews (fences cleaned)
            crd_p = clean_markdown_fences(st.crd_final or st.crd_draft) or "*Awaiting Stage 1 generation...*"
            sto_p = (
                clean_markdown_fences(st.stories_final or st.stories_draft)
                or "*Awaiting Stage 2 generation...*"
            )
            arc_p = (
                clean_markdown_fences(st.arch_final or st.arch_draft) or "*Awaiting Stage 3 generation...*"
            )

            manifest_p = {}
            zip_file = None
            if st.export_bundle:
                zip_file = str(st.export_bundle.zip_path)
                manifest_p = {
                    "session_id": st.session_id,
                    "status": st.status.value,
                    "completed_at": str(st.completed_at),
                    "crd_score": e1.get("score"),
                    "stories_score": e2.get("score"),
                    "architecture_score": e3.get("score"),
                    "zip_package": st.export_bundle.zip_path.name,
                }

            preview_content = (
                clean_markdown_fences(editor_content) or "*No pending checkpoint deliverable to preview.*"
            )

            # Execution events & KPI metrics
            events = st.events or []
            live_events_html = render_events_html(events, max_items=40)
            full_events_html = render_events_html(events, max_items=150)
            metrics_html = render_event_metrics_html(events)

            return (
                f"Status: {st.status.value.upper()} | Active: {st.active_stage}",
                log_text,
                live_stream,
                b1,
                b2,
                b3,
                preview_content,
                editor_content,
                pending_desc,
                e1,
                e2,
                e3,
                crd_p,
                sto_p,
                arc_p,
                manifest_p,
                zip_file,
                live_events_html,
                full_events_html,
                metrics_html,
            )

        # Polling Timer (every 2 seconds)
        poll_timer = gr.Timer(value=2.0)
        poll_timer.tick(
            fn=poll_session_state,
            inputs=[current_session_id],
            outputs=[
                active_stage_display,
                live_logs,
                live_artifact_stream,
                stage_1_badge,
                stage_2_badge,
                stage_3_badge,
                hitl_preview,
                hitl_editor,
                hitl_status_text,
                crd_eval_display,
                stories_eval_display,
                arch_eval_display,
                crd_preview,
                stories_preview,
                arch_preview,
                manifest_preview,
                download_zip_btn,
                live_events_feed,
                full_events_feed,
                events_metrics_bar,
            ],
        )

        async def on_refresh_vault(session_id: str):
            gr.Info("🔄 Refreshing deliverables vault and trace telemetry...")
            res = await poll_session_state(session_id)
            gr.Info("✓ Deliverables and event traces up to date!")
            return res

        refresh_artifacts_btn.click(
            fn=on_refresh_vault,
            inputs=[current_session_id],
            outputs=[
                active_stage_display,
                live_logs,
                live_artifact_stream,
                stage_1_badge,
                stage_2_badge,
                stage_3_badge,
                hitl_preview,
                hitl_editor,
                hitl_status_text,
                crd_eval_display,
                stories_eval_display,
                arch_eval_display,
                crd_preview,
                stories_preview,
                arch_preview,
                manifest_preview,
                download_zip_btn,
                live_events_feed,
                full_events_feed,
                events_metrics_bar,
            ],
        )

        # HITL Decision Submission Helpers
        def submit_decision(session_id: str, action: str, feedback: str, edited_text: str) -> str:
            if not session_id:
                gr.Warning("No active session found.")
                return "No active session."
            handle = execution_manager.get_session(session_id)
            if not handle or not handle.broker._pending:
                gr.Warning("No pending checkpoint found to submit decision.")
                return "No pending checkpoint found to submit decision."

            req_id, (req, _fut) = next(iter(handle.broker._pending.items()))
            is_approved = action in ("approve", "approve_with_edits")
            handle.broker.resolve(
                approval_id=req_id,
                approved=is_approved,
                reason=feedback,
                edited_arguments={
                    "action": action,
                    "feedback": feedback,
                    "final_content": edited_text or req.arguments.get("draft_content", ""),
                },
            )
            feedback_messages = {
                "approve": "✓ Deliverable Approved! Advancing to the next SDLC stage...",
                "approve_with_edits": "✎ Deliverable Approved with Human Edits! Advancing pipeline...",
                "request_regeneration": "↻ Regeneration Requested! Restarting Generator-Evaluator loop...",
                "reject": "✕ Stage Rejected. Pipeline halted.",
            }
            if action == "reject":
                gr.Warning(feedback_messages["reject"])
            else:
                gr.Info(feedback_messages.get(action, f"Decision '{action.upper()}' recorded!"))
            return f"Decision '{action.upper()}' submitted successfully."

        def on_approve(sid: str, fb: str, ed: str) -> str:
            return submit_decision(sid, "approve", fb, ed)

        def on_approve_edit(sid: str, fb: str, ed: str) -> str:
            return submit_decision(sid, "approve_with_edits", fb, ed)

        def on_regenerate(sid: str, fb: str, ed: str) -> str:
            return submit_decision(sid, "request_regeneration", fb, ed)

        def on_reject(sid: str, fb: str, ed: str) -> str:
            return submit_decision(sid, "reject", fb, ed)

        approve_btn.click(
            fn=on_approve,
            inputs=[current_session_id, hitl_feedback, hitl_editor],
            outputs=[hitl_status_text],
        )
        approve_edit_btn.click(
            fn=on_approve_edit,
            inputs=[current_session_id, hitl_feedback, hitl_editor],
            outputs=[hitl_status_text],
        )
        regen_btn.click(
            fn=on_regenerate,
            inputs=[current_session_id, hitl_feedback, hitl_editor],
            outputs=[hitl_status_text],
        )
        reject_btn.click(
            fn=on_reject,
            inputs=[current_session_id, hitl_feedback, hitl_editor],
            outputs=[hitl_status_text],
        )

        # Chatbot event handlers
        async def on_chat(msg: str, history: list[dict[str, str]]) -> tuple[str, list[dict[str, str]]]:
            if not msg.strip():
                return "", history
            history = list(history or [])
            history.append({"role": "user", "content": msg})
            from examples.sdlc_agent.workflows.orchestrator import SDLCOrchestrator

            orch = SDLCOrchestrator()
            reply = await orch.chat(msg)
            history.append({"role": "assistant", "content": reply})
            return "", history

        chat_send_btn.click(fn=on_chat, inputs=[chat_msg, chatbot], outputs=[chat_msg, chatbot])
        chat_msg.submit(fn=on_chat, inputs=[chat_msg, chatbot], outputs=[chat_msg, chatbot])

    return demo


if __name__ == "__main__":
    demo = create_sdlc_ui()
    demo.launch(server_name="127.0.0.1", server_port=7865, css=CUSTOM_CSS, head=MERMAID_JS)
