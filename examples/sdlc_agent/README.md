# Enterprise SDLC Autonomous Multi-Agent Platform

The **SEL SDLC Multi-Agent Platform** is an enterprise software engineering solution built on the [`selagent-framework`](file:///c:/Users/adity/project/selagent-framework). It orchestrates specialized AI agents to autonomously transition from raw business inputs (client Meeting Minutes / MoM, Jira tickets, or change requests) to verified, traceable, and production-ready SDLC deliverables:

1. **CRD (Change Request Document)** by the **Source Intake Agent (`SDLC-01`)**
2. **User Stories & Acceptance Criteria (BDD)** by the **User Story & Requirements Agent (`SDLC-02`)**
3. **Solution Architecture & System Design Document (SDD with Mermaid diagrams)** by the **Solution Architecture Agent (`SDLC-03`)**

---

## Key Features

- **Dual Intake Modes**:
  - **Mode A (Document Ingestion)**: Parses uploaded MoM notes, email transcripts, specifications, or Jira tickets.
  - **Mode B (Autonomous RAG Knowledge Exploration)**: Explores baseline architecture and compliance policies directly from the RAG knowledge pack with zero file uploads.
- **RAG Integration**: Direct integration with the SEL SDLC RAG Agent Runtime API (`API_REFERENCE.md`) supporting `/envelope`, `/retrieve`, and `/query`. Includes automatic mock fallback when offline.
- **Autonomous Evaluator Quality Gates**: Independent evaluator agents benchmark artifacts against strict rubrics (85–90/100) using a Generator-Evaluator refinement loop before human review.
- **Human-In-The-Loop (HITL) Governance**: Non-blocking `ApprovalBroker` gates supporting `Approve`, `Approve with Edits`, `Request Regeneration with Feedback`, and `Reject`.
- **Senior-Executive Gradio Web UI**: Features live telemetry, stage progression steppers, inline deliverable editors, real-time Mermaid diagram rendering, and single-click artifact downloads (`.md`, `.json`, and `.zip`).

---

## Directory Structure

```text
examples/sdlc_agent/
├── README.md                           # Comprehensive documentation & quickstart
├── main.py                             # CLI runner & headless workflow entrypoint
├── server.py                           # FastAPI / async background execution manager
├── ui.py                               # Executive Gradio web interface
├── sample_mom.md                       # Sample meeting minutes for testing
├── configs/
│   ├── __init__.py
│   └── settings.py                     # Workflow, LLM, and RAG configuration
├── agents/
│   ├── __init__.py
│   ├── router_agent.py                 # Intent routing (Chat vs SDLC)
│   ├── general_talk_agent.py           # Casual Q&A & conceptual guidance
│   ├── source_intake_agent.py          # SDLC-01: MoM parsing & CRD creation
│   ├── user_story_agent.py             # SDLC-02: User stories & BDD criteria
│   ├── solution_architecture_agent.py  # SDLC-03: System design & Mermaid diagrams
│   └── hitl_approval_agent.py          # Interactive review & decision agent
├── evaluators/
│   ├── __init__.py
│   ├── crd_evaluator.py                # Evaluates CRD completeness & grounding
│   ├── user_story_evaluator.py         # Evaluates INVEST compliance & BDD tests
│   └── architecture_evaluator.py       # Evaluates architecture schemas & diagrams
├── workflows/
│   ├── __init__.py
│   ├── state.py                        # SDLCWorkflowState & session models
│   ├── evaluator_loop.py               # Reusable generator-evaluator loop
│   ├── sequential_pipeline.py          # Staged SDLC pipeline with HITL checkpoints
│   └── orchestrator.py                 # Master orchestrator combining Router & Pipeline
├── tools/
│   ├── __init__.py
│   ├── rag_client.py                   # Client for FastAPI RAG endpoints (/envelope, /query)
│   ├── mom_parser.py                   # Parser for meeting minutes & input docs
│   └── artifact_exporter.py            # Formats and exports .md, .json, and .zip files
├── skills/                             # Reusable agent skills
│   ├── architecture-diagrams/          # Architecture & diagramming skills
│   ├── source_intake_skills/           # CRD parsing, impact & alignment skills
│   └── user-story-writing/             # Story writing & BDD refinement skills
└── artifacts/                          # Stored outputs generated during runs
```

---

## Quickstart & Run Modes

### 1. Launch the Executive Web UI (Gradio)
```bash
python examples/sdlc_agent/main.py --ui
```
Open your browser to `http://127.0.0.1:7865`.

### 2. Run the Automated End-to-End Showcase (CLI)
Runs the complete 3-stage pipeline on `sample_mom.md` with automated evaluation and auto-approvals:
```bash
python examples/sdlc_agent/main.py --demo
```

### 3. Interactive CLI Run with Terminal Checkpoints
```bash
python examples/sdlc_agent/main.py --file examples/sdlc_agent/sample_mom.md --hitl console
```

### 4. Autonomous Knowledge Exploration (Mode B: Zero Upload)
```bash
python examples/sdlc_agent/main.py --prompt "Design instant multi-currency micro-withdrawals" --mode rag_discovery --hitl auto
```

### 5. Launch the FastAPI Backend Server
```bash
python examples/sdlc_agent/main.py --server --port 8000
```
Interactive OpenAPI documentation will be available at `http://127.0.0.1:8000/docs`.

---

## Quality Gate Rubrics & Passing Thresholds

| Stage | Evaluator | Core Evaluation Criteria | Passing Threshold |
|---|---|---|:---:|
| **SDLC-01** | `CRDEvaluator` | Traceability to input & RAG baseline, zero hallucinated facts/Jira IDs, explicit in-scope and out-of-scope boundaries, template conformance. | **85/100** |
| **SDLC-02** | `UserStoryEvaluator` | INVEST criteria compliance, Given/When/Then BDD acceptance criteria formatting, edge case coverage, CRD traceability. | **90/100** |
| **SDLC-03** | `ArchitectureEvaluator` | Valid Mermaid syntax (flowcharts, sequence diagrams), component interface completeness, security & audit compliance, ledger feasibility. | **90/100** |

---

## Deliverables Generated Per Session

Outputs are archived in `examples/sdlc_agent/artifacts/{session_id}/`:
- `CRD_{session_id}.md` + `crd_metadata.json`
- `USER_STORIES_{session_id}.md` + `user_stories.json`
- `SOLUTION_ARCHITECTURE_{session_id}.md` + `architecture_spec.json`
- `manifest.json` (Traceability & evaluation audit log)
- `README.md` (Executive package summary)
- `SDLC_DELIVERABLES_{session_id}.zip` (Packaged download archive)
