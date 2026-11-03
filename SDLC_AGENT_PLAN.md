# Enterprise Multi-Agent SDLC Platform Plan (Modernized for agentforge-framework)

## 1. Executive Summary & Core Objective

The **SEL SDLC Multi-Agent Platform** is an enterprise-grade autonomous software engineering solution built on the [`agentforge-framework`](file:///c:/Users/adity/project/agentforge-framework). It automates the transition from raw business inputs (client Meeting Minutes / MoM, Jira tickets, or change requests) to verified, traceable, and production-ready SDLC deliverables:

1. **CRD (Change Request Document)** by the **Source Intake Agent (`SDLC-01`)**
2. **User Stories & Acceptance Criteria (BDD)** by the **User Story & Requirements Agent (`SDLC-02`)**
3. **Solution Architecture & System Design Document (SDD with Mermaid diagrams)** by the **Solution Architecture Agent (`SDLC-03`)** and **Security / Compliance Architect**

This plan modernizes the existing `examples/sdlc_agent` implementation from a procedural scripting model to an **idiomatic, high-performance architecture utilizing the full suite of `agentforge-framework` capabilities**:

- **Workflow Primitives (`agentforge.agents.workflow`)**: Native `RouterAgent`, `SequentialAgent`, `ParallelAgent`, and `LoopAgent`.
- **On-Demand Skills (`agentforge.skills`)**: Standardized `SKILL.md` catalogs loaded dynamically via `load_skill` / `read_skill_file` with SHA-256 audit events.
- **Enterprise Tools & Tasks (`@tool`, `@task`)**: Schema validation, exponential backoff retries, timeouts, and background execution for RAG and artifact exports.
- **Hierarchical Delegation (`as_tool`)**: Namespaced child sessions (`{parent}:child:{name}:{step}`) protecting context windows.
- **Resumable Zero-Resource HITL**: Non-blocking `ApprovalBroker` gates, `requires_human_approval=True`, `pause_for_human`, and `Runner.resume()`.
- **Semantic Memory**: Domain and project policy persistence across turns with auto-recall.
- **Senior-Executive Web UI (Gradio)**: Live telemetry, stepper, inline deliverable editor, real-time Mermaid diagram rendering, and single-click artifact downloads.

---

## 2. Core Framework Capabilities & Modernization Matrix

The table below contrasts the legacy approach in `examples/sdlc_agent` with the modernized, native `agentforge-framework` design:

| Capability                 | Legacy `sdlc_agent` Approach                                                                                                                        | Modernized `agentforge` Architecture                                                                                                               |
| -------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------ |
| **Workflow Orchestration** | Custom procedural class `SequentialSDLCPipeline` in `sequential_pipeline.py` calling agents imperatively.                                           | Native **`SequentialAgent`** pipeline combining stages, supporting composition, nested workflows, and event emission.                            |
| **Intent Triage**          | Custom `Agent` outputting JSON, parsed via ad-hoc regex in `orchestrator.py`.                                                                       | Native **`RouterAgent`** (`agentforge.agents.workflow.RouterAgent`) classifying intent and delegating directly.                                    |
| **Iterative Refinement**   | Custom procedural `while` loop in `evaluator_loop.py` doing manual prompt formatting and `runner.run()`.                                            | Native **`LoopAgent`** (`agentforge.agents.workflow.LoopAgent`) with evaluator-driven `stop_condition(output, step)`.                              |
| **Parallel Execution**     | Completely absent. Architecture and reviews ran sequentially or were omitted.                                                                       | Native **`ParallelAgent`** running concurrent Architecture Design and Security/Compliance Audits with custom `merge_fn`.                         |
| **Skills System**          | Inactive: skill files existed in `skills/` but were never passed to `Agent(skills=...)`. Nested folders in `source_intake_skills/` broke discovery. | Flat, compliant skill catalogs discovered via **`load_skills()`** and injected into `Agent(skills=...)`. Model calls `load_skill` on demand.     |
| **Tools vs. Tasks**        | `RAGClient` and `MoMParser` were plain classes; agents had zero tools (`tools=[]`) and were fed raw prompt blocks.                                  | Tools decorated with **`@tool`** and **`@task`** (with `idempotent=True`, `retries=3`, `timeout_sec=15.0`) passed directly to agents.            |
| **Sub-Agent Delegation**   | Disconnected procedural calls; no sub-agent tool contracts.                                                                                         | Sub-agents wrapped with **`as_tool()`** (`AgentTool`) providing isolated child sessions (`{parent}:child:{name}:{step}`).                        |
| **HITL Governance**        | Custom `HITLApprovalAgent` class wrapping an `ApprovalBroker` outside the agent loop.                                                               | Native **`ApprovalBroker`**, **`requires_human_approval=True`** on stage transition tools, and **`pause_for_human`** with **`Runner.resume()`**. |
| **Semantic Memory**        | No memory used; stateless prompt stuffing.                                                                                                          | **`InMemoryMemory`** with `auto_recall=3` for enterprise policies, architecture standards, and user preferences.                                 |

---

## 3. Architecture & Multi-Agent Workflow Blueprint

The modernized architecture leverages a **Hybrid Workflow** integrating `RouterAgent`, `SequentialAgent`, `ParallelAgent`, `LoopAgent`, and HITL checkpoints:

```mermaid
flowchart TD
    user["User Prompt / MoM Upload"] --> router["RouterAgent: Intent Triage"]

    router -->|Casual / Advisory / Methodology| generalTalk["GeneralTalkAgent<br/>(with Semantic Memory)"]
    router -->|SDLC Initiative / Feature Request| workflowBox["Hybrid SDLC Workflow"]

    subgraph pipeline["SequentialAgent: Staged SDLC Pipeline"]
        direction TB

        subgraph stage1["Stage 1: Source Intake & CRD"]
            direction TB
            crdLoop["LoopAgent: Generator-Evaluator Loop"]
            sourceIntake["SourceIntakeAgent<br/>+ RAG Task Tools<br/>+ CRD Parsing Skills"]
            crdEval{"CRD Evaluator<br/>Score >= 85/100?"}
            crdLoop --> sourceIntake --> crdEval
            crdEval -->|Fail and retry <= 3| sourceIntake
        end

        hitl1{"HITL Gate 1:<br/>CRD Sign-off<br/>(Approve / Edit / Regenerate)"}

        subgraph stage2["Stage 2: User Stories & BDD"]
            direction TB
            storyLoop["LoopAgent: Generator-Evaluator Loop"]
            userStory["UserStoryAgent<br/>+ Story Splitting Skills<br/>+ BDD Gherkin Skills"]
            storyEval{"Story Evaluator<br/>Score >= 90/100?"}
            storyLoop --> userStory --> storyEval
            storyEval -->|Fail and retry <= 3| userStory
        end

        hitl2{"HITL Gate 2:<br/>User Stories Sign-off<br/>(Approve / Edit / Regenerate)"}

        subgraph stage3["Stage 3: Multi-Perspective System Architecture"]
            direction TB
            archFanOut["ParallelAgent: Concurrent Fan-Out"]

            subgraph branchA["Branch A: Core Architecture"]
                archAgent["SolutionArchitectureAgent<br/>+ Mermaid Diagram Skills<br/>+ REST Contract Tools"]
            end

            subgraph branchB["Branch B: Security & Audit"]
                securityAgent["Security & Compliance Agent<br/>+ Zero-Trust Skills<br/>+ Policy Guardrails"]
            end

            archFanOut --> branchA
            archFanOut --> branchB

            mergeArch["merge_fn: Synthesize Complete SDD"]
            branchA --> mergeArch
            branchB --> mergeArch

            archLoop["LoopAgent: Evaluator Quality Gate"]
            archEval{"Architecture Evaluator<br/>Score >= 90/100?"}
            archLoop --> mergeArch --> archEval
            archEval -->|Fail and retry <= 3| archLoop
        end

        hitl3{"HITL Gate 3:<br/>Architecture Sign-off<br/>(Approve / Edit / Regenerate)"}

        vault["Artifact Exporter Task:<br/>Export .md, .json, and .zip Archive"]

        stage1 --> hitl1
        hitl1 --> stage2
        stage2 --> hitl2
        hitl2 --> stage3
        stage3 --> hitl3
        hitl3 --> vault
    end
```

---

## 4. Skills Catalog Architecture (`agentforge.skills`)

### 4.1 Directory Structure Compliance

Skills must follow the `agentforge` catalog structure: every skill directory must contain a valid `SKILL.md` with YAML front-matter (`name`, `description`) conforming to `_NAME = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")`.

```text
examples/sdlc_agent/skills/
├── crd-parsing/
│   ├── SKILL.md                          # YAML front matter: name: crd-parsing
│   └── references/
│       ├── crd_template.md
│       └── scope_boundaries.md
├── impact-analysis/
│   ├── SKILL.md                          # YAML front matter: name: impact-analysis
│   └── references/
│       └── actor_stakeholder_matrix.md
├── user-story-writing/
│   ├── SKILL.md                          # YAML front matter: name: user-story-writing
│   ├── references/
│   │   ├── invest_checklist.md
│   │   └── gherkin_bdd_guide.md
│   └── templates/
│       └── story_template.md
├── architecture-diagrams/
│   ├── SKILL.md                          # YAML front matter: name: architecture-diagrams
│   ├── references/
│   │   ├── c4_model_standards.md
│   │   └── mermaid_syntax_rules.md
│   └── templates/
│       ├── flowchart_sample.md
│       └── sequence_sample.md
└── security-guardrails/
    ├── SKILL.md                          # YAML front matter: name: security-guardrails
    └── references/
        ├── ledger_double_entry_policy.md
        └── pci_dss_compliance.md
```

### 4.2 On-Demand Loading & Auditing

- When the agent initializes:
  ```python
  from agentforge import load_skills
  skill_catalog = load_skills(Path(__file__).parent.parent / "skills")
  ```
- The agent's system prompt receives **only** the names and short descriptions (low token cost).
- When a task requires specialized instructions, the agent calls `load_skill("architecture-diagrams")` or `read_skill_file("architecture-diagrams", "references/mermaid_syntax_rules.md")`.
- The framework automatically logs `EventKind.SKILL_LOADED` with the folder's SHA-256 hash.

---

## 5. Enterprise Tools & Tasks Architecture (`@tool`, `@task`)

Instead of making external HTTP calls in procedural Python and injecting the raw payload into system prompts, operations are defined as framework tools and tasks:

### 5.1 RAG Query Tasks (`tools/rag_tasks.py`)

```python
from agentforge import task

@task(
    idempotent=True,
    retries=3,
    retry_delay_sec=1.0,
    retry_backoff=2.0,
    timeout_sec=15.0,
)
async def query_rag_knowledge(
    agent_id: str,
    query_text: str,
    retrieval_focus: str = "general",
) -> dict:
    """Retrieve grounded architecture contracts, policies, and baselines from the RAG store.

    Args:
        agent_id: The calling SDLC agent ID (e.g. SDLC-01, SDLC-02, SDLC-03).
        query_text: Specific domain query or requirement topic.
        retrieval_focus: Guidance focus area (e.g. limits, security, schemas).
    """
    ...
```

### 5.2 Document Ingestion & Artifact Exporter Tools (`tools/sdlc_tools.py`)

- `@tool def parse_mom_document(file_path: str) -> dict`: Parses MoM, Jira, or specification documents into structured action items.
- `@task(idempotent=True) def export_stage_deliverable(stage: str, session_id: str, content: str, metadata: dict) -> str`: Writes markdown, JSON schemas, and packages zip bundles into `artifacts/{session_id}/`.

---

## 6. Workflow Implementation Blueprint

### 6.1 Intent Triage via Native `RouterAgent`

```python
from agentforge.agents.workflow import RouterAgent
from agentforge import load_llm_config

model = load_llm_config()

sdlc_router = RouterAgent(
    name="sdlc_triage_router",
    model=model,
    agents=[general_talk_agent, sdlc_pipeline_workflow],
    default_agent=general_talk_agent,
)
```

### 6.2 Evaluator Refinement via Native `LoopAgent`

```python
from agentforge.agents.workflow import LoopAgent

def make_evaluator_loop(agent: Agent, evaluator, threshold: int, max_iterations: int = 3) -> LoopAgent:
    """Wrap any generator agent in an autonomous LoopAgent quality gate."""
    return LoopAgent(
        name=f"{agent.name}_quality_loop",
        agent=agent,
        stop_condition=lambda output, step: evaluator.evaluate_sync(output).score >= threshold,
        max_iterations=max_iterations,
    )
```

### 6.3 Multi-Perspective System Design via Native `ParallelAgent`

```python
from agentforge.agents.workflow import ParallelAgent

def merge_architecture_outputs(outputs: list[str]) -> str:
    """Combine system architecture and security audit into a unified SDD."""
    arch_doc, security_doc = outputs[0], outputs[1]
    return f"{arch_doc}\n\n## Security, Tenancy & Compliance Guardrails\n{security_doc}"

architecture_parallel = ParallelAgent(
    name="architecture_synthesis_stage",
    agents=[solution_arch_agent, security_compliance_agent],
    merge_fn=merge_architecture_outputs,
    fail_fast=True,
)
```

### 6.4 End-to-End Orchestration via `SequentialAgent`

```python
from agentforge.agents.workflow import SequentialAgent

sdlc_pipeline = SequentialAgent(
    name="sdlc_enterprise_pipeline",
    agents=[
        crd_loop_agent,
        user_story_loop_agent,
        architecture_parallel,
    ],
    fail_fast=True,
)
```

---

## 7. Human-In-The-Loop (HITL) Checkpoints & Resumption

Between each major pipeline stage, human verification is enforced:

1. **ApprovalBroker Integration**:
   - Each checkpoint pauses execution and emits an `APPROVAL_REQUEST` event into the live stream.
   - The UI displays:
     - Formatted deliverable preview (with rendered Mermaid diagrams).
     - Automated evaluator score card (e.g. `92/100`) and identified defects/strengths.
     - Inline markdown editor for `APPROVE_WITH_EDITS`.
     - Feedback text area for `REQUEST_REGENERATION`.
2. **Resumption Semantics**:
   - When the user submits their verdict in Gradio or via CLI:
     ```python
     await runner.resume(decision, session_id=state.session_id)
     ```
   - If `APPROVE`: Advancing directly to the next stage.
   - If `APPROVE_WITH_EDITS`: Updated content replaces draft as ground truth for downstream stages.
   - If `REQUEST_REGENERATION`: Re-triggers the stage's `LoopAgent` with reviewer feedback.
   - If `REJECT`: Gracefully halts or steps back.

---

## 8. Detailed Agent Colony Specifications

### 8.1 `SDLC-01`: Source Intake Agent

- **Role**: Parses raw input (MoM or autonomous topic) and synthesizes a formal Change Request Document (CRD).
- **Skills**: `crd-parsing`, `impact-analysis`.
- **Tools**: `query_rag_knowledge`, `parse_mom_document`.
- **Target Deliverable**: `CRD_{session_id}.md` (executive summary, scope boundaries, actors, citations).

### 8.2 `SDLC-02`: User Story & Requirements Agent

- **Role**: Decomposes approved CRD into Epics, INVEST-compliant User Stories, and Given-When-Then BDD scenarios.
- **Skills**: `user-story-writing` (`invest_checklist`, `gherkin_bdd_guide`).
- **Tools**: `query_rag_knowledge`.
- **Target Deliverable**: `USER_STORIES_{session_id}.md` (epics, persona stories, BDD test matrices).

### 8.3 `SDLC-03`: Solution Architecture Design Agent

- **Role**: Consumes user stories and RAG contracts to design the system architecture with Mermaid diagrams and REST specs.
- **Skills**: `architecture-diagrams` (`c4_model_standards`, `mermaid_syntax_rules`).
- **Tools**: `query_rag_knowledge`.
- **Target Deliverable**: System component diagrams, sequence flows, state machines, REST contracts.

### 8.4 `SDLC-04`: Security & Compliance Architect Agent

- **Role**: Runs concurrently in `ParallelAgent` with `SDLC-03`. Audits ledger safety, idempotency keys, data encryption, and zero-trust policies.
- **Skills**: `security-guardrails` (`ledger_double_entry_policy`, `pci_dss_compliance`).
- **Tools**: `query_rag_knowledge`.
- **Target Deliverable**: Security architecture, audit log specs, token isolation models.

### 8.5 `GeneralTalkAgent`: SDLC Solutions Consultant

- **Role**: Handles small talk, methodology questions (INVEST, BDD, C4), and conceptual navigation.
- **Memory**: Scoped user memory recalling previous inquiries and preferred diagram styling.

---

## 9. Quality Gate Rubrics & Passing Thresholds

| Stage            | Evaluator               | Core Evaluation Rubric                                                                                                                                                                                                                                | Passing Score |
| ---------------- | ----------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | :-----------: |
| **SDLC-01**      | `CRDEvaluator`          | - Traceability to raw input & RAG baselines<br>- Zero hallucinated Jira keys or unverified facts<br>- Explicit in-scope and out-of-scope boundaries<br>- CRD template conformance                                                                     | **85 / 100**  |
| **SDLC-02**      | `UserStoryEvaluator`    | - INVEST compliance (Independent, Negotiable, Valuable, Estimable, Small, Testable)<br>- Given-When-Then BDD acceptance criteria syntax<br>- Edge cases, validation failures, and fraud branch coverage<br>- CRD requirement traceability             | **90 / 100**  |
| **SDLC-03 & 04** | `ArchitectureEvaluator` | - Valid, renderable Mermaid flowchart & sequence syntax<br>- REST API contracts with HTTP methods, paths, and JSON schemas<br>- Persistence, ledger hold protocol, and idempotency guarantees<br>- Security, zero-trust tenancy, and audit compliance | **90 / 100**  |

---

## 10. Refactoring Roadmap & Implementation Phases

### Phase 1: Skills Standardization & Cleanup

1. Reorganize `examples/sdlc_agent/skills/` into standard top-level skill folders:
   - `crd-parsing`
   - `impact-analysis`
   - `user-story-writing`
   - `architecture-diagrams`
   - `security-guardrails`
2. Ensure each folder contains a valid `SKILL.md` with conforming YAML front-matter (`name`, `description`).
3. Verify discovery using `load_skills(SKILLS_DIR)`.

### Phase 2: Native Tools & Tasks Implementation

1. Convert `tools/rag_client.py` methods into `@task(idempotent=True, retries=3, timeout_sec=15.0)`.
2. Convert `tools/mom_parser.py` and `tools/artifact_exporter.py` into native `@tool` / `@task` callables.
3. Pass toolsets directly to the corresponding agents.

### Phase 3: Agent Definitions & Skills Binding

1. Update `source_intake_agent.py` to register `skills=skills` and RAG tools.
2. Update `user_story_agent.py` to register `skills=skills` and RAG tools.
3. Update `solution_architecture_agent.py` to register `skills=skills` and RAG tools.
4. Implement `security_compliance_agent.py` for the parallel architecture stage.

### Phase 4: Workflow Re-architecture

1. Implement `RouterAgent` from `agentforge.agents.workflow` replacing custom regex triage.
2. Implement `ParallelAgent` for combined System Architecture + Security Review.
3. Implement `LoopAgent` for the Generator-Evaluator cycles.
4. Combine into a master `SequentialAgent` pipeline with `ApprovalBroker` HITL gates.

### Phase 5: UI & Server Integration

1. Update `ui.py` (Gradio) and `server.py` to hook into the unified `Runner` and stream typed `Event` objects (`TOOL_CALL`, `SKILL_LOADED`, `APPROVAL_REQUEST`, `MESSAGE`).
2. Validate end-to-end runs with `python examples/sdlc_agent/main.py --demo` and `python examples/sdlc_agent/main.py --ui`.
