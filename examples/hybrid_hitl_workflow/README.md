# Hybrid Human-In-The-Loop (HITL) Multi-Agent Workflow

An enterprise-grade reference implementation demonstrating the orchestration capabilities of the **agentforge-framework** in Python.

This example showcases how deterministic orchestration primitives (`SequentialAgent`, `ParallelAgent`, `LoopAgent`, `RouterAgent`) combine with **Human-In-The-Loop (HITL)** governance, dynamic agent routing, session namespacing, and full auditability.

---

## 🏗️ Architecture Overview

```mermaid
flowchart TD
    User([User / Operator]) --> Router[RouterAgent<br/>Triage & Dispatch]
    
    %% Casual chat branch
    Router -->|Casual Greetings / Small Talk| ChatAgent[GeneralTalkAgent<br/>Small Talk & Q&A]
    ChatAgent --> FinalChat[Direct Response to User]
    
    %% Complex task branch
    Router -->|Task Execution / Research / Reports| Hybrid[HybridTaskWorkflow<br/>Orchestrator]
    
    subgraph S1 [Phase 1: Strategic Planning]
        Hybrid --> Planner[PlannerAgent]
        Planner --> Gate1{HITL Checkpoint 1}
        Gate1 -->|Modify/Reject| Planner
        Gate1 -->|Approve: Recommends Parallel Research| S2
    end
    
    subgraph S2 [Phase 2: Parallel Research Fan-out]
        ParFan[ParallelAgent] --> ResA[ResearchAgent_Market<br/>Market Sizing & CAGR]
        ParFan --> ResB[ResearchAgent_Tech<br/>Architecture & Patterns]
        ResA --> Merge[Merge Dossiers]
        ResB --> Merge
        Merge --> Gate2{HITL Checkpoint 2}
        Gate2 -->|Modify/Reject| ParFan
        Gate2 -->|Approve: Recommends WriterAgent| S3
    end
    
    subgraph S3 [Phase 3: Iterative Content Authoring]
        Writer[WriterAgent<br/>Executive Brief Author]
        Gate3{HITL Checkpoint 3<br/>Feedback Loop}
        Writer --> Gate3
        Gate3 -->|Modify: Human Feedback| Writer
        Gate3 -->|Approve: Recommends ReviewerAgent| S4
    end
    
    subgraph S4 [Phase 4: Editorial & Technical Audit]
        Reviewer[ReviewerAgent<br/>Compliance & Quality Audit]
        Gate4{HITL Checkpoint 4<br/>Final Sign-off}
        Reviewer --> Gate4
        Gate4 -->|Modify/Reject| Reviewer
        Gate4 -->|Certified Approval| Delivery[Certified Production Release]
    end
```

---

## 🌟 Core Features Demonstrated

| Feature | Primitive / Component | Description |
| :--- | :--- | :--- |
| **Router Workflow** | `RouterAgent` | Intelligent triage using model routing to dispatch casual small talk to `GeneralTalkAgent` and complex objectives to `HybridTaskWorkflow`. |
| **Sequential Workflow** | `SequentialAgent` & `SequentialHITLPipeline` | Linear pipeline where step $N$ feeds into step $N+1$, with explicit HITL approval gates between stages. |
| **Parallel Workflow** | `ParallelAgent` & `merge_fn` | Concurrently runs Market Research and Technical Research specialists, merging their outputs into a unified synthesis dossier. |
| **Loop Workflow** | `LoopAgent` & `RefinementLoopHITLWorkflow` | Continuous Human-In-The-Loop feedback loops where operator feedback is iteratively fed back to the `WriterAgent` until approved. |
| **HITL Checkpoints** | `ApprovalAgent` & `agentforge.hitl` | Interactive and scripted checkpoints enabling operator approval (`[A]`), revision requests (`[M]`), or rejections (`[R]`). |
| **Dynamic Next Selection** | `ApprovalAgent.suggest_next_agent()` | Policy-driven agent recommendation engine that suggests the next best specialist and rationale after each approval step. |
| **Session Isolation** | `_run_child` & `InMemorySessionService` | Sub-agents execute inside isolated child session namespaces (`{parent_id}:child:{agent}:{step}`), preventing context pollution. |
| **Audit Trails** | `EventKind.SUB_AGENT_CALL / RESULT` | Comprehensive event stream tracking every tool call, sub-agent invocation, and human decision. |
| **Framework LLM & Mock Fallback** | `load_llm_config` & `SmartAgentMockLlm` | Automatically uses native agentforge model configuration from environment / `.env` (Azure OpenAI, Gemini, etc.), with optional offline mock. |

---

## 📁 Directory Structure

```
examples/hybrid_hitl_workflow/
├── README.md                           # Comprehensive documentation & architecture guide
├── main.py                             # CLI entrypoint (interactive, automated demo, standalone modes)
├── configs/
│   ├── __init__.py
│   └── settings.py                     # Provider configuration, HITL modes, and smart mock LLM
├── agents/
│   ├── __init__.py                     # Package exports
│   ├── general_talk.py                 # Small talk, jokes, casual conversational agent
│   ├── planner.py                      # Task decomposition and milestone planning
│   ├── researcher.py                   # Unified and parallel domain research specialists
│   ├── writer.py                       # Content authoring and synthesis specialist
│   ├── reviewer.py                     # Editorial, factual consistency, and quality auditor
│   └── approval.py                     # HITL gatekeeper, loop handler, and dynamic agent selector
└── workflows/
    ├── __init__.py                     # Package exports
    ├── sequential_pipeline.py          # 4-stage sequential pipeline with checkpoints
    ├── parallel_research.py            # Concurrent research fan-out with unified merge
    ├── refinement_loop.py              # Iterative feedback refinement loop
    └── hybrid_orchestrator.py          # Master orchestrator combining Router and all primitives
```

---

## 🚀 Quick Start & Usage

### 1. Run the Automated Demo (Recommended)

Executes an automated end-to-end showcase of all 5 workflow patterns with pre-configured decisions:

```bash
python examples/hybrid_hitl_workflow/main.py --mode demo
```

### 2. Run Interactive Assistant

Start an interactive conversation in the terminal. Try chatting casually or triggering full multi-agent tasks:

```bash
python examples/hybrid_hitl_workflow/main.py --mode interactive
```

**Example inputs to try in Interactive Mode:**
- Casual chat: `"Hello! Who are you and what can you do?"`
- Joke: `"Tell me a funny joke"`
- Multi-agent task: `"Research enterprise multi-agent trends and draft an executive report"`

### 3. Run Individual Workflows

You can isolate and run specific workflow primitives:

```bash
# Parallel Research Fan-out (Market + Technical)
python examples/hybrid_hitl_workflow/main.py --mode parallel

# Iterative Refinement Loop (WriterAgent + Human Feedback)
python examples/hybrid_hitl_workflow/main.py --mode loop

# 4-Stage Sequential Pipeline (Planner -> Research -> Writer -> Reviewer)
python examples/hybrid_hitl_workflow/main.py --mode sequential

# Master Hybrid Orchestrator
python examples/hybrid_hitl_workflow/main.py --mode hybrid
```

### 4. Running with Live LLMs (Optional)

To connect real LLM providers (e.g. OpenAI, Azure OpenAI, Ollama), configure environment variables:

```bash
# OpenAI
export OPENAI_API_KEY="sk-..."
python examples/hybrid_hitl_workflow/main.py --provider openai --model gpt-4o-mini

# Ollama (Local)
python examples/hybrid_hitl_workflow/main.py --provider ollama --model llama3.2
```

---

## 🖥️ Web UI (Gradio) & REST Endpoints (FastAPI)

### 1. Launch Gradio Studio

Launch the interactive web console with real-time HITL review cards:

```bash
python examples/hybrid_hitl_workflow/ui.py
# Or via main.py:
python examples/hybrid_hitl_workflow/main.py --mode ui
```
Open **[http://localhost:7860](http://localhost:7860)** in your browser.

### 2. Launch FastAPI Server + Gradio (All-in-One)

Launch the FastAPI backend serving both REST endpoints and the Gradio UI:

```bash
python examples/hybrid_hitl_workflow/server.py
# Or via main.py:
python examples/hybrid_hitl_workflow/main.py --mode server
```

- **Interactive Gradio Studio**: [http://localhost:8000/](http://localhost:8000/)
- **Interactive OpenAPI / Swagger Docs**: [http://localhost:8000/docs](http://localhost:8000/docs)

### 3. REST API Endpoints Overview

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `POST` | `/api/workflow/start` | Start an async workflow execution (`prompt`, `mode: hybrid \| parallel \| loop \| sequential \| chat`) |
| `GET` | `/api/workflow/status/{session_id}` | Poll execution status and check if waiting at a HITL checkpoint |
| `POST` | `/api/workflow/decision/{session_id}` | Submit operator decision (`action: approve \| modify \| reject`, `feedback`) |
| `GET` | `/api/workflow/events/{session_id}` | Fetch full audit event trace and sub-agent call metrics |
| `POST` | `/api/chat` | Synchronous direct Q&A / small-talk endpoint |
| `GET` | `/api/health` | Healthcheck endpoint |

---

## 💬 Example Execution Scenarios

### Scenario 1: Router Triage — Casual Conversation
**User Input**: `"Hi there! Tell me a quick joke and what you can do."`

**Routing Action**:
The `RouterAgent` examines available agents and dispatches to `GeneralTalkAgent`.

**Output**:
```
Why do programmers prefer dark mode?
Because light attracts bugs! :) How can I help you today?
```

---

### Scenario 2: Parallel Research Fan-out & Merge
**User Input**: `"Research enterprise trends in autonomous multi-agent systems."`

**Execution**:
`ParallelAgent` concurrently invokes:
1. `ResearchAgent_Market` (CAGR of 43.2%, enterprise investments, adoption metrics)
2. `ResearchAgent_Tech` (Session namespacing, fail-fast gating, HITL protocols)

**Merged Output**:
```markdown
## [RESEARCH] Unified Research Synthesis Dossier (Merged from Parallel Streams)

### Stream 1: Market & Industry Intelligence (Agent A)
- Market Expansion: Projected to reach $31.8B by 2028 (CAGR of 43.2%).
- Adoption Trends: 68% of enterprise CTOs deploying multi-agent pipelines within 12 months.

---

### Stream 2: Technical & Architecture Intelligence (Agent B)
- Orchestration Patterns: Hybrid topologies combining Sequential pipelines, Parallel fan-outs, and Loop agents.
- State & Session Isolation: Child session namespacing prevents parent context pollution.
```

---

### Scenario 3: Iterative Refinement Loop with Human Feedback
**User Input**: `"Draft an executive summary on modern multi-agent architecture."`

1. **Round 1 (Initial Draft)**:
   `WriterAgent` generates baseline draft.
   Checkpoint asks: `[A]pprove / [M]odify / [R]eject`
   **Operator**: `[M]odify` -> *"Make it more concise and emphasize enterprise compliance."*

2. **Round 2 (Revision Loop)**:
   `WriterAgent` re-invoked with prior draft + human feedback.
   Checkpoint asks: `[A]pprove / [M]odify / [R]eject`
   **Operator**: `[A]pprove`

**Final Output**:
```markdown
### Executive Brief: Modern Multi-Agent Architecture (Revised Draft)

> *Updated incorporating human feedback: concise phrasing, emphasized enterprise compliance & concrete metrics.*

#### 1. Executive Summary
Autonomous multi-agent systems are shifting from experimental prototypes to mission-critical enterprise backbones...
```

---

### Scenario 4: Master Hybrid Orchestrator End-to-End
Combines all phases with dynamic next-agent recommendations:

1. **RouterAgent** -> Dispatches to `HybridTaskWorkflow`
2. **PlannerAgent** -> Formulates 4-phase plan -> Approved (Recommended next: `ParallelResearchAgent`)
3. **ParallelResearchAgent** -> Market + Tech fan-out -> Merged -> Approved (Recommended next: `WriterAgent`)
4. **WriterAgent** -> Generates draft -> Revised with feedback -> Approved (Recommended next: `ReviewerAgent`)
5. **ReviewerAgent** -> Quality & Fact Audit -> Certified for release (Recommended next: `FinalDelivery`)
6. **Final Delivery** -> Packaged with comprehensive governance & audit trail!

---

## 🧪 Running Unit Tests

The test suite validates dynamic agent recommendation, router dispatch, parallel fan-out, iterative feedback loops, sequential pipelines, and end-to-end execution:

```bash
pytest tests/test_hybrid_hitl_workflow.py -v
```

All 6 tests run in `< 1.0s` with 0 external dependencies.
