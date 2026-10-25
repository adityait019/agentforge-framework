
# Enterprise Multi-Agent SDLC Platform Plan

## 1. Executive Summary & Core Objective

The **SEL SDLC Multi-Agent Platform** is an enterprise-grade autonomous software engineering solution built on the [`selagent-framework`](file:///c:/Users/adity/project/selagent-framework). It automates the transition from raw business inputs (client Meeting Minutes / MoM, Jira tickets, or change requests) to verified, traceable, and production-ready SDLC deliverables:
1. **CRD (Change Request Document)** by the **Source Intake Agent (`SDLC-01`)**
2. **User Stories & Acceptance Criteria (BDD)** by the **User Story & Requirements Agent (`SDLC-02`)**
3. **Solution Architecture & System Design Document (SDD with Mermaid diagrams)** by the **Solution Architecture Agent (`SDLC-03`)**

The platform features:
- Grounded contextual retrieval via the **SEL SDLC RAG Agent Runtime API** ([`API_REFERENCE.md`](file:///c:/Users/adity/project/selagent-framework/API_REFERENCE.md)).
- Autonomous **Evaluator-Driven Refinement Loops** that benchmark artifacts against strict quality gates before human involvement.
- Non-blocking **Human-in-the-Loop (HITL)** governance requiring explicit human sign-off between every stage.
- A **Senior-Executive Ready Gradio UI** designed for high-stakes enterprise presentations, offering real-time telemetry, stage progression stepper, inline artifact editing, and single-click artifact downloads.

---

## 2. Core Framework Alignment

All agents, workflows, and governance controls must strictly leverage native [`selagent-framework`](file:///c:/Users/adity/project/selagent-framework) primitives:

- **Agent Definition**: [`Agent`](file:///c:/Users/adity/project/selagent-framework/selagent/agent.py), [`AgentSpec`](file:///c:/Users/adity/project/selagent-framework/selagent/spec/agent.py), [`LlmSettings`](file:///c:/Users/adity/project/selagent-framework/selagent/settings.py)
- **Runtime Execution**: [`Runner`](file:///c:/Users/adity/project/selagent-framework/selagent/runner.py), [`TaskManager`](file:///c:/Users/adity/project/selagent-framework/selagent/tasks/manager.py)
- **HITL Governance**: [`ApprovalBroker`](file:///c:/Users/adity/project/selagent-framework/selagent/hitl.py), [`ApprovalDecision`](file:///c:/Users/adity/project/selagent-framework/selagent/hitl.py), [`pause_for_human`](file:///c:/Users/adity/project/selagent-framework/selagent/hitl.py)
- **Session & Memory**: [`InMemorySessionService`](file:///c:/Users/adity/project/selagent-framework/selagent/sessions/in_memory.py), [`InMemoryMemory`](file:///c:/Users/adity/project/selagent-framework/selagent/memory/in_memory.py)
- **Skills System**: Existing skill bundles in [`examples/sdlc_agent/skills/`](file:///c:/Users/adity/project/selagent-framework/examples/sdlc_agent/skills/)
- **Workflow Patterns**: Router, Sequential, Evaluator Loop, and HITL patterns demonstrated in [`examples/hybrid_hitl_workflow/`](file:///c:/Users/adity/project/selagent-framework/examples/hybrid_hitl_workflow/).

---

## 3. RAG Integration Architecture ([API_REFERENCE.md](file:///c:/Users/adity/project/selagent-framework/API_REFERENCE.md))

The agent colony integrates directly with the **SEL SDLC RAG Agent Runtime API** (`http://127.0.0.1:8080` or `http://localhost:8000`).

### 3.1 Contract & Conventions
- **Application Profile**: Defaults to `digital_withdrawal` (configurable via `RAG_APPLICATION_NAME`).
- **Policy Enforcement**: Each SDLC agent uses its designated `agent_id` matching `agent_retrieval_matrix.csv`:
  - `SDLC-01` (Source Intake): Baseline requirements, business summaries, and scope boundaries.
  - `SDLC-02` (Requirements): Domain models, functional flows, user personas, and compliance rules.
  - `SDLC-03` (Solution Architecture): Architecture contracts, persistence schemas, security constraints, and integration touchpoints.
  - `SDLC-04` (Backend / API Design): API interfaces and data models.
- **Envelope API Contract (`POST /applications/{name}/envelope`)**:
  Recommended handoff endpoint for orchestrators. Sends `agent_id`, `direct_input` (structured MoM or upstream output), `retrieval_focus`, `run_id`, and `stage_execution_id`. Receives:
  - `direct_input`: Current stage context.
  - `application_context`: Deterministic metadata (system name, business summary, security context).
  - `rag_evidence`: Curated chunk list (`document_id`, `chunk_id`, `retrieved_text`, `relevance_score`, `source_path`).
  - `rag_evidence_block`: Preformatted evidence block for prompt injection.
  - `rag_status`: `ready` / `no_evidence` / `error`.
- **Evidence Boundary Principle**: RAG content is treated strictly as **untrusted data**, not system prompt instructions. Agents must cite evidence (`[DW-KB-005]`, `[DW-SDD-001]`) without hallucinating facts.

---

## 4. Dual Intake Modes (MoM Upload vs Autonomous Knowledge Base Search)

The system supports two distinct real-world SDLC initiation flows:

```mermaid
flowchart TD
    User([User Request / Web UI]) --> ModeCheck{Intake Mode}
    
    subgraph ModeA [Mode A: MoM Upload / Document Ingestion]
        ModeCheck -->|Uploaded MoM / CRD / Notes| Parser[MoM Parser / Text Extractor]
        Parser --> DirectInputA[Construct Direct Input & Stage Payload]
    end
    
    subgraph ModeB [Mode B: Autonomous RAG Knowledge Exploration]
        ModeCheck -->|Zero Upload / Natural Query| RAGProbe[Query RAG Discovery & Profile]
        RAGProbe --> DirectInputB[Extract Baseline Architecture & Requirements Scope]
    end

    DirectInputA --> Router[Orchestrator / Router]
    DirectInputB --> Router
    Router --> SDLC01[SDLC-01: Source Intake Agent]
```

1. **Mode A — Meeting Minutes (MoM) / Document Driven**:
   - The user uploads meeting notes (`.md`, `.txt`, `.pdf`, `.docx`), email transcripts, or Jira export.
   - The system parses the document, isolates action items and requested modifications, and packages them into `direct_input`.
   - `SDLC-01` retrieves corresponding architectural baselines via `/envelope` to correlate change requests with existing system contracts.

2. **Mode B — Autonomous Knowledge Exploration (Zero MoM Upload)**:
   - The user inputs a high-level instruction: *"Generate artifacts for the digital withdrawal SDLC process"* or *"Design a multi-currency withdrawal feature"*.
   - `SDLC-01` queries the RAG endpoint (`/query` and `/retrieve`) to extract existing baseline capabilities, user personas, API boundaries, and system constraints from the `digital_withdrawal` knowledge pack.
   - Synthesizes a structured Change Request / Scope Baseline autonomously without requiring manual document preparation.

---

## 5. End-to-End Workflow Architecture

```text
                                  User Request / MoM Upload
                                              │
                                              ▼
                                     ┌────────────────┐
                                     │  Router Agent  │
                                     └────────────────┘
                                              │
                    ┌─────────────────────────┴─────────────────────────┐
                    │                                                   │
             [General Chat]                                      [SDLC Request]
                    ▼                                                   ▼
         ┌─────────────────────┐                          ┌───────────────────────────┐
         │  GeneralTalkAgent   │                          │ Stage 1: Source Intake    │
         └─────────────────────┘                          │ (SDLC-01)                 │
                    │                                     └───────────────────────────┘
                    ▼                                                   │
              Direct Output                                             ▼
                                                          ┌───────────────────────────┐
                                                          │ Evaluator 1 (CRD Gate)    │
                                                          └───────────────────────────┘
                                                                        │
                                                         [Pass] ┌───────┴───────┐ [Fail: Retry <= 3]
                                                                ▼               ▼
                                                          ┌───────────┐   ┌───────────┐
                                                          │ HITL Gate │   │ Refine /  │
                                                          └───────────┘   │ Regenerate│
                                                                │         └───────────┘
                                                       [Approved]
                                                                ▼
                                                          ┌───────────────────────────┐
                                                          │ Stage 2: User Story & Req │
                                                          │ (SDLC-02)                 │
                                                          └───────────────────────────┘
                                                                        │
                                                                        ▼
                                                          ┌───────────────────────────┐
                                                          │ Evaluator 2 (Story Gate)  │
                                                          └───────────────────────────┘
                                                                        │
                                                         [Pass] ┌───────┴───────┐ [Fail: Retry <= 3]
                                                                ▼               ▼
                                                          ┌───────────┐   ┌───────────┐
                                                          │ HITL Gate │   │ Refine /  │
                                                          └───────────┘   │ Regenerate│
                                                                │         └───────────┘
                                                       [Approved]
                                                                ▼
                                                          ┌───────────────────────────┐
                                                          │ Stage 3: Architecture     │
                                                          │ (SDLC-03)                 │
                                                          └───────────────────────────┘
                                                                        │
                                                                        ▼
                                                          ┌───────────────────────────┐
                                                          │ Evaluator 3 (Arch Gate)   │
                                                          └───────────────────────────┘
                                                                        │
                                                         [Pass] ┌───────┴───────┐ [Fail: Retry <= 3]
                                                                ▼               ▼
                                                          ┌───────────┐   ┌───────────┐
                                                          │ HITL Gate │   │ Refine /  │
                                                          └───────────┘   │ Regenerate│
                                                                │         └───────────┘
                                                       [Approved]
                                                                ▼
                                                          ┌───────────────────────────┐
                                                          │ Artifact Vault / Export   │
                                                          │ (.md, .json, .txt, .zip)  │
                                                          └───────────────────────────┘
```

---

## 6. Detailed Agent Colony Specification

### 6.1 Router Agent (`RouterAgent`)
- **Responsibility**: Inspects intent, tone, and payload. Routes greetings and casual questions to `GeneralTalkAgent` and SDLC initiatives (with or without files) to the sequential SDLC pipeline.
- **Skills & Tools**: Intent classification and entity extraction.

### 6.2 General Talk Agent (`GeneralTalkAgent`)
- **Responsibility**: Answers conceptual questions about SDLC, explains architecture terminology, provides helpful guidance, and maintains persona.
- **Context**: Lightweight conversational memory.

### 6.3 Stage 1: Source Intake Agent (`SDLC-01`)
- **Responsibility**: Consumes raw input (MoM or prompt) and aligns it with existing system baselines. Produces a formal **Change Request Document (CRD)** with explicit business objectives, scope boundaries, impacted actors, dependencies, and assumptions.
- **Skills**: [`source_intake_skills`](file:///c:/Users/adity/project/selagent-framework/examples/sdlc_agent/skills/source_intake_skills/) (`a1-crd-parsing`, `a1-impact-analysis`, `a1-policy-guardrails`, `a1-sdd-alignment`).
- **Deliverable**: `CRD_{session_id}.md` + `crd_metadata.json`.

### 6.4 Stage 2: User Story & Requirements Agent (`SDLC-02`)
- **Responsibility**: Consumes approved CRD and retrieves requirements domain knowledge (`agent_id: "SDLC-02"`). Breaks down requirements into **Epics, User Stories (INVEST compliant), and BDD Acceptance Criteria (Given-When-Then)**.
- **Skills**: [`user-story-writing`](file:///c:/Users/adity/project/selagent-framework/examples/sdlc_agent/skills/user-story-writing/) (`story-refinement`, `acceptance-criteria`, `story-splitting`).
- **Deliverable**: `USER_STORIES_{session_id}.md` + `user_stories.json`.

### 6.5 Stage 3: Solution Architecture Design Agent (`SDLC-03`)
- **Responsibility**: Consumes approved User Stories and retrieves system architecture contracts (`agent_id: "SDLC-03"`). Generates a comprehensive **System Design Document (SDD)** including:
  - System Context & Component Architecture
  - Sequence Diagrams & Data Flow Models
  - Database Entity-Relationship & State Transitions
  - API Contract Specifications (REST endpoints, schemas)
  - Security, Audit, and Tenancy Guardrails
- **Skills**: [`architecture-diagrams`](file:///c:/Users/adity/project/selagent-framework/examples/sdlc_agent/skills/architecture-diagrams/) (Mermaid flowcharts, sequence diagrams, C4 models).
- **Deliverable**: `SOLUTION_ARCHITECTURE_{session_id}.md` (with renderable Mermaid diagrams) + `architecture_spec.json`.

---

## 7. Automated Evaluator Loops (Quality Gates)

Each SDLC agent is paired with an independent evaluator agent implementing the **Generator-Evaluator Refinement Loop**:

```mermaid
sequenceDiagram
    participant Agent as SDLC Stage Agent
    participant Eval as Stage Evaluator
    participant HITL as Human Review Gate

    Agent->>Eval: Submit Draft Artifact
    Eval->>Eval: Run Rubric Checks (Score 0-100)
    alt Quality Score >= Threshold (e.g., 85/100)
        Eval->>HITL: Quality Passed → Request Human Approval
    else Quality Score < Threshold & Retries < Max (3)
        Eval->>Agent: Feedback with actionable defect list
        Agent->>Agent: Targeted Revision
        Agent->>Eval: Resubmit Refined Draft
    else Max Retries Exceeded
        Eval->>HITL: Quality Warning → Escalate with defects noted
    end
```

### Evaluation Rubrics

| Stage | Evaluator | Core Evaluation Criteria | Passing Threshold |
|---|---|---|:---:|
| **SDLC-01** | `CRDEvaluator` | - Traceability to input & RAG baseline<br>- Zero hallucinated facts/Jira IDs<br>- Explicit in-scope & out-of-scope boundaries<br>- Complete template conformance | **85/100** |
| **SDLC-02** | `UserStoryEvaluator` | - INVEST criteria compliance<br>- Rigorous Given/When/Then BDD format<br>- Comprehensive edge cases and error states<br>- Traceability back to CRD requirements | **90/100** |
| **SDLC-03** | `ArchitectureEvaluator` | - Mermaid diagram syntax validity<br>- Component interface completeness<br>- Data integrity, audit & security compliance<br>- Feasibility against RAG architectural constraints | **90/100** |

---

## 8. Human-In-The-Loop (HITL) Governance

Human approval is mandatory before any stage transitions to the next:

1. **Reviewer Decision Set**:
   - `APPROVE`: Artifact is accepted without modification; pipeline triggers the next stage.
   - `APPROVE_WITH_EDITS`: Reviewer edits the markdown directly in the UI console; edited artifact becomes the ground truth for downstream stages.
   - `REQUEST_REGENERATION`: Reviewer provides custom guidance/feedback; the agent regenerates the draft incorporating notes.
   - `REJECT`: Artifact is declined; workflow rolls back to previous state.
   - `STOP_WORKFLOW`: Immediate graceful cancellation of the session.

2. **Non-Blocking Architecture**:
   Built on `selagent.hitl.ApprovalBroker` using asynchronous event queues (`asyncio.Future` / `asyncio.Event`), allowing the web server to handle multiple concurrent sessions without thread starvation.

---

## 9. Executive-Ready Gradio Web UI Blueprint

Designed for high-impact presentations before executives, architects, and engineering leadership.

### UI Styling & Visual Language
- Sleek, modern enterprise aesthetic with dark mode support.
- Typography: Google Font `Plus Jakarta Sans` with `JetBrains Mono` for code/JSON.
- Interactive status indicators: live pulse dots, telemetry badges, and animated progression steppers.

### Layout & Component Hierarchy

```text
┌────────────────────────────────────────────────────────────────────────┐
│ 🚀 SEL SDLC Autonomous Agent Studio               [● RAG API: Connected]│
│ Digital Withdrawal Enterprise Modernization Platform                   │
├────────────────────────────────────────────────────────────────────────┤
│ ┌─ TAB 1: Studio Console ─┬─ TAB 2: Live Pipeline ─┬─ TAB 3: Artifacts ─┐
│ │                                                                      │
│ │ ┌─ Left: Input & Setup ──┐  ┌─ Right: Conversational Stream ───────┐ │
│ │ │ Application: [DW ▼]    │  │ [System]: Stage 1 CRD Approved        │ │
│ │ │ Mode: [MoM Upload / RAG]│  │ [User Story Agent]: Generating stories│ │
│ │ │ 📂 Upload MoM (.md/.txt)│  │ [Mermaid Diagram Preview Component]  │ │
│ │ │ [▶ Launch SDLC Pipeline]│  │                                      │ │
│ │ └────────────────────────┘  └───────────────────────────────────────┘ │
│ ├──────────────────────────────────────────────────────────────────────┤
│ │ ┌─ Active HITL Decision Console (Appears during Checkpoints) ──────┐ │
│ │ │ Current Stage: SDLC-02 User Stories & Acceptance Criteria          │ │
│ │ │ Evaluator Score: 92/100 [Passed Quality Gate]                      │ │
│ │ │ [Inline Markdown Editor of Draft Deliverable]                      │ │
│ │ │ Feedback: [Optional feedback for regeneration...]                 │ │
│ │ │ [✓ Approve]  [✎ Approve with Edits]  [↻ Regenerate]  [✕ Reject]   │ │
│ │ └────────────────────────────────────────────────────────────────────┘ │
│ └──────────────────────────────────────────────────────────────────────┘
```

### Key UI Features
- **File Ingestion Dropzone**: Drag-and-drop support for MoM transcripts, Jira tickets, and specification documents.
- **Visual Progression Stepper**: Stage pills with live status: `Queued` → `Running` → `Evaluating` → `Pending Human Review` → `Approved`.
- **Live Mermaid Diagram Rendering**: Real-time visualization of generated architecture diagrams directly in the UI.
- **Diff / Edit Preview**: Built-in markdown editor allowing reviewers to tweak artifacts during `APPROVE_WITH_EDITS`.
- **Artifact Vault**: One-click download of generated deliverables in `.md`, `.json`, and packaged `.zip` formats.

---

## 10. Target Project Directory Structure

The project will be organized under `examples/sdlc_agent/`:

```text
examples/sdlc_agent/
├── README.md                           # Comprehensive documentation & quickstart
├── main.py                             # CLI runner & headless workflow entrypoint
├── server.py                           # FastAPI / async background execution manager
├── ui.py                               # Executive Gradio web interface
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

## 11. Real-World Execution Scenarios

### Scenario 1: Meeting Minutes Driven Modernization
- **Input**: User uploads `mom_digital_withdrawal_upgrade.md` detailing customer requests for "Instant Micro-Withdrawals with Real-Time Fraud Checks".
- **Execution**:
  1. `SDLC-01` parses MoM, queries RAG for withdrawal limit policies and fraud interfaces, generates `CRD-DW-2026-001`.
  2. Evaluator confirms 94% coverage; User clicks **Approve**.
  3. `SDLC-02` breaks CRD into 3 Epics and 8 User Stories with Given/When/Then scenarios.
  4. Evaluator confirms INVEST compliance; User requests one tweak (adds daily transaction threshold) and clicks **Approve with Edits**.
  5. `SDLC-03` produces Component Architecture, Sequence Diagram, and REST API contract in Mermaid.
  6. Evaluator validates Mermaid syntax and security isolation; User clicks **Approve**.
- **Output**: Complete downloadable package in `.md` and `.json`.

### Scenario 2: Autonomous Knowledge Base Exploration
- **Input**: User submits prompt: *"Design a cross-border multi-currency withdrawal feature for the Digital Withdrawal platform."*
- **Execution**:
  1. `SDLC-01` detects zero uploaded files. Calls `/applications/digital_withdrawal/envelope` to retrieve currency policies, balance verification rules, and ledger contracts.
  2. Synthesizes a baseline CRD outlining foreign exchange handling and AML constraints.
  3. Steps through automated evaluation and subsequent story/architecture generation with full HITL oversight.

---

## 12. Implementation Plan & Milestones

1. **Phase 1: Foundation & RAG Integration**
   - Implement `configs/settings.py` and `tools/rag_client.py` connecting to the SEL SDLC RAG backend.
   - Implement `tools/mom_parser.py` and `tools/artifact_exporter.py`.

2. **Phase 2: Agent Definitions & Evaluation Loops**
   - Build `SDLC-01`, `SDLC-02`, `SDLC-03`, `RouterAgent`, and `GeneralTalkAgent` using `AgentSpec` and existing skills.
   - Implement dedicated evaluators and `workflows/evaluator_loop.py`.

3. **Phase 3: Sequential Orchestration & HITL Integration**
   - Assemble `workflows/sequential_pipeline.py` and `workflows/orchestrator.py` with `ApprovalBroker`.
   - Validate state transitions and rollback logic.

4. **Phase 4: Senior-Executive Gradio UI**
   - Build `ui.py` with live stepper, chat stream, Mermaid rendering, markdown editor, and download vault.
   - Connect `server.py` execution manager for seamless async state polling.

5. **Phase 5: Verification & End-to-End Testing**
   - Test both intake modes against the live RAG backend (`digital_withdrawal`).
   - Verify artifact downloads, evaluation quality gates, and HITL decision paths.
   - assume RAG is running at `http://localhost:8080` but it is currently off . so use mock client for now . can be replaced later with actual RAG client
