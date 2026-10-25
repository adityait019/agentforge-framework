---
name: architecture-diagrams
description: >
  Create system architecture diagrams using Mermaid, PlantUML, C4 model,
  flowcharts, and sequence diagrams. Use this skill when documenting system
  design, data flows, component relationships, deployments, or technical
  workflows.
---

# Architecture Diagrams

## Table of Contents

- [Overview](#overview)
- [When to Use](#when-to-use)
- [Quick Start](#quick-start)
- [Workflow](#workflow)
- [Reference Guides](#reference-guides)
- [Best Practices](#best-practices)

## Overview

Create clear, maintainable architecture diagrams using code-based diagramming tools like Mermaid and PlantUML for system design, data flows, and technical documentation.

## When to Use

- System architecture documentation
- C4 model diagrams
- Data flow diagrams
- Sequence diagrams
- Component relationships
- Deployment diagrams
- Infrastructure architecture
- Microservices architecture
- Database schemas (visual)
- Integration patterns

## Quick Start

Minimal working Mermaid example:

```mermaid
flowchart LR
    Client[Web or mobile client] --> Gateway[API gateway]
    Gateway --> Order[Order service]
    Order --> Database[(Order database)]
    Order --> Payment[Payment provider]
    Order --> Events[Message queue]
    Events --> Notifications[Notification service]
```

## Workflow

1. Identify the system boundary, audience, and question the diagram should answer.
2. Use only components and relationships supported by the supplied requirements or source. Mark assumptions instead of presenting them as facts.
3. Choose one focused view: use a context diagram for actors and external systems, a component diagram for internal structure, a deployment diagram for runtime placement, a data-flow diagram for data movement, or a sequence diagram for interaction order.
4. Choose Mermaid or PlantUML and keep the notation consistent throughout the diagram.
5. Add a short title and explain any non-obvious symbols, boundaries, or assumptions.

## Reference Guides

Detailed implementations in the `references/` directory:

| Guide | Contents |
|---|---|
| [System Architecture Diagram](./references/system-architecture-diagram.md) | System architecture overview |
| [Sequence Diagram](./references/sequence-diagram.md) | Interactions over time |
| [C4 Context Diagram](./references/c4-context-diagram.md) | System boundary, actors, and external systems |
| [Component Diagram (Mermaid)](./references/component-diagram.md) | Component diagram using Mermaid |
| [Deployment Diagram (Mermaid)](./references/deployment-diagram.md) | Deployment diagram using Mermaid |
| [Data Flow Diagram](./references/data-flow-diagram.md) | Data movement and transformations |
| [Class Diagram](./references/class-diagram.md) | Classes and their relationships |
| [Component Diagram (PlantUML)](./references/component-diagram-2.md) | Component diagram using PlantUML |
| [Deployment Diagram (PlantUML)](./references/deployment-diagram-2.md) | Deployment diagram using PlantUML |

## Best Practices

### ✅ DO

- Use consistent notation and symbols
- Include legends for complex diagrams
- Keep diagrams focused on one aspect
- Use color coding meaningfully
- Include titles and descriptions
- Version control your diagrams
- Use text-based formats (Mermaid, PlantUML)
- Show data flow direction clearly
- Include deployment details
- Document diagram conventions
- Keep diagrams up-to-date with code
- Use subgraphs for logical grouping

### ❌ DON'T

- Overcrowd diagrams with details
- Use inconsistent styling
- Skip diagram legends
- Create binary image files only
- Forget to document relationships
- Mix abstraction levels in one diagram
- Use proprietary formats
