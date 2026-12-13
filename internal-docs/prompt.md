Here's a stronger, more detailed prompt you can give to an AI agent to generate comprehensive documentation for agentforge-framework:

You are a senior technical writer and framework architect.

Your task is to create a complete developer documentation portal for the framework named "agentforge-framework".

## Objective
Generate a production-quality developer guide that helps new and experienced developers understand, install, configure, extend, and build applications using agentforge-framework.

## Documentation Structure

1. Create a new directory in the project root:

/developer-guide

2. Inside the developer-guide directory, create multiple Markdown (.md) files organized by topic.

Suggested structure:
```
developer-guide/
│
├── README.md
├── getting-started.md
├── installation.md
├── architecture-overview.md
├── project-structure.md
├── configuration.md
├── core-concepts.md
├── agents.md
├── tools.md
├── workflows.md
├── memory.md
├── orchestration.md
├── events.md
├── api-reference.md
├── examples/
│   ├── simple-agent.md
│   ├── multi-agent-system.md
│   ├── custom-tool.md
│   ├── custom-memory.md
│   └── complete-project.md
│
├── guides/
│   ├── creating-an-agent.md
│   ├── registering-tools.md
│   ├── debugging.md
│   ├── testing.md
│   └── deployment.md
│
└── faq.md
```
## Documentation Requirements

### 1. Analyze the Framework First
Before generating documentation:

- Inspect the entire codebase.
- Identify all modules, packages, classes, interfaces, decorators, utilities, APIs, and extension points.
- Understand how components communicate.
- Understand configuration loading.
- Understand execution flow.
- Understand lifecycle management.

Do not assume functionality.
Only document features that actually exist in the codebase.

### 2. For Every Major Component

Document:

- Purpose
- Responsibilities
- Internal Architecture
- Public APIs
- Configuration Options
- Dependencies
- Common Usage Patterns
- Best Practices
- Limitations
- Code Examples

### 3. Include Real Examples

Generate examples using actual framework APIs discovered in the source code.

Every example should contain:

- Complete code
- Explanations
- Expected output
- Common mistakes
- Production recommendations

### 4. Create Diagrams

Use Markdown Mermaid diagrams where appropriate.

Examples:

- Framework Architecture
- Agent Lifecycle
- Request Flow
- Tool Execution Flow
- Orchestration Flow
- Memory Flow

Example:

```mermaid
flowchart TD
    User --> Agent
    Agent --> Tool
    Tool --> Agent
    Agent --> Response
```
### 5. API Documentation

For public classes and functions include:

- Signature
- Parameters
- Return values
- Exceptions
- Example usage

Format:

## Agent

### create_agent()

#### Parameters

| Name | Type | Required | Description |
|--------|--------|--------|--------|
| name | str | Yes | Agent name |

#### Returns

Agent instance

#### Example

```python
agent = create_agent("assistant")

```
### 6. Developer Experience

Include:

- Installation steps
- Environment setup
- Required dependencies
- Configuration examples
- Local development workflow
- Testing workflow
- Deployment workflow

### 7. Troubleshooting

Create a dedicated troubleshooting section documenting:

- Common errors
- Error messages
- Root causes
- Resolution steps

### 8. FAQ

Generate FAQ entries based on the framework architecture and usage patterns discovered.

### 9. Documentation Quality Standards

Documentation must:

- Be beginner-friendly.
- Be technically accurate.
- Include cross-references between files.
- Use consistent formatting.
- Explain why something is done, not only how.
- Prefer practical examples over theory.

### 10. Output Requirements

For every generated file:

1. Show the target file path.
2. Then provide the complete file content.
3. Ensure all links between markdown files are valid.
4. Do not leave TODO placeholders.
5. Generate finished documentation ready to commit.

### 11. Framework Analysis Report

Before generating the documentation, create:

developer-guide/framework-analysis.md

This file should contain:

- High-level architecture summary
- Core modules discovered
- Dependency graph
- Extension points
- Entry points
- Important design patterns used
- Suggested documentation map

Only after completing the framework analysis should the rest of the documentation be generated.

Your output should be a complete documentation set that can be committed directly into the repository without further editing.


This version forces the AI to analyze the actual codebase first, generate modular documentation, include real code examples, Mermaid diagrams, and create a professional developer portal instead of a single README.