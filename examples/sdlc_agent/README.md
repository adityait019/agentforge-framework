# Enterprise SDLC Autonomous Multi-Agent Platform (Modernized for agentforge-framework)

The **SEL SDLC Multi-Agent Platform** is an enterprise software engineering solution built on the [`agentforge-framework`](file:///c:/Users/adity/project/agentforge-framework). It orchestrates specialized AI agents to autonomously transition from raw business inputs (client Meeting Minutes / MoM, Jira tickets, or change requests) to verified, traceable, and production-ready SDLC deliverables:

1. **CRD (Change Request Document)** by the **Source Intake Agent (`SDLC-01`)**
2. **User Stories & Acceptance Criteria (BDD)** by the **User Story & Requirements Agent (`SDLC-02`)**
3. **Solution Architecture & System Design Document (SDD with Mermaid diagrams)** by the **Solution Architecture Agent (`SDLC-03`)** and **Security / Compliance Architect (`SDLC-04`)** executing in parallel

---

## Key Features & Framework Capabilities

- **Native Workflow Primitives (`agentforge.agents.workflow`)**:
  - **`RouterAgent`**: LLM-based intent triage routing between casual conversational guidance and the engineering pipeline.
  - **`SequentialAgent`**: Pipeline orchestrator executing stages in sequence with isolated session namespacing (`{parent}:child:{name}:{step}`).
  - **`ParallelAgent`**: Concurrent fan-out running System Architecture (`SDLC-03`) and Security/Compliance (`SDLC-04`) in parallel, then synthesizing a unified SDD via a custom `merge_fn`.
  - **`LoopAgent`**: Automated Generator-Evaluator refinement loop repeating drafts until quality thresholds are satisfied.
- **On-Demand Skills Catalog (`agentforge.skills`)**:
  - Flat, compliant skill bundles discovered via `load_skills(SKILLS_DIR)`.
  - Injected directly into agents: agents autonomously invoke `load_skill` and `read_skill_file` with SHA-256 audit logging.
  - Includes: `crd-parsing`, `impact-analysis`, `user-story-writing`, `architecture-diagrams`, `security-guardrails`, `sdd-alignment`.
- **Enterprise Tools & Tasks (`@tool`, `@task`)**:
  - `@task` with exponential backoff retries, timeouts, and idempotency guarantees for RAG knowledge retrieval and stage artifact exports.
  - `@tool` for document parsing and structure extraction.
- **Dual Intake Modes**:
  - **Mode A (Document Ingestion)**: Parses uploaded MoM notes, email transcripts, specifications, or Jira tickets.
  - **Mode B (Autonomous RAG Knowledge Exploration)**: Explores baseline architecture and compliance policies directly from the RAG knowledge pack with zero file uploads.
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
│   ├── router_agent.py                 # Intent routing (Native RouterAgent & triage)
│   ├── general_talk_agent.py           # Casual Q&A & conceptual guidance
│   ├── source_intake_agent.py          # SDLC-01: MoM parsing, RAG tasks, CRD skills
│   ├── user_story_agent.py             # SDLC-02: User stories, BDD criteria, story skills
│   ├── solution_architecture_agent.py  # SDLC-03: System design, Mermaid diagram skills
│   ├── security_compliance_agent.py    # SDLC-04: Ledger security, compliance guardrails
│   └── hitl_approval_agent.py          # Interactive review & decision agent
├── evaluators/
│   ├── __init__.py
│   ├── crd_evaluator.py                # Evaluates CRD completeness & grounding
│   ├── user_story_evaluator.py         # Evaluates INVEST compliance & BDD tests
│   └── architecture_evaluator.py       # Evaluates architecture schemas & diagrams
├── workflows/
│   ├── __init__.py
│   ├── state.py                        # SDLCWorkflowState & session models
│   ├── evaluator_loop.py               # Native EvaluatorLoopAgent subclassing LoopAgent
│   ├── sequential_pipeline.py          # Staged pipeline using ParallelAgent & SequentialAgent
│   └── orchestrator.py                 # Master orchestrator combining Router & Pipeline
├── tools/
│   ├── __init__.py
│   ├── rag_tasks.py                    # Native @task tools: query_rag_knowledge, get_rag_envelope
│   ├── sdlc_tools.py                   # Native @tool and @task: parse_mom_document, export_stage_deliverable
│   ├── rag_client.py                   # Client for FastAPI RAG endpoints (/envelope, /query)
│   ├── mom_parser.py                   # Parser for meeting minutes & input docs
│   └── artifact_exporter.py            # Formats and exports .md, .json, and .zip files
├── skills/                             # Standardized on-demand skills catalog
│   ├── architecture-diagrams/          # Architecture & Mermaid diagramming skills
│   ├── crd-parsing/                    # CRD formatting & requirements decomposition
│   ├── impact-analysis/                # Component & API impact assessment
│   ├── sdd-alignment/                  # EA SDD baseline comparison
│   ├── security-guardrails/            # Double-entry ledger & compliance rules
│   └── user-story-writing/             # INVEST user stories & Given-When-Then BDD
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
Runs the complete staged pipeline on `sample_mom.md` with automated evaluation, parallel architecture design, and auto-approvals:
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
| **SDLC-03 & 04** | `ArchitectureEvaluator` | Valid Mermaid syntax (flowcharts, sequence diagrams), component interface completeness, security & audit compliance, ledger feasibility. | **90/100** |

---

## Deliverables Generated Per Session

Outputs are archived in `examples/sdlc_agent/artifacts/{session_id}/`:
- `CRD_{session_id}.md` + `crd_metadata.json`
- `USER_STORIES_{session_id}.md` + `user_stories.json`
- `SOLUTION_ARCHITECTURE_{session_id}.md` + `architecture_spec.json`
- `manifest.json` (Traceability & evaluation audit log)
- `README.md` (Executive package summary)
- `SDLC_DELIVERABLES_{session_id}.zip` (Packaged download archive)
