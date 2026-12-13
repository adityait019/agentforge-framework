You are an expert developer with deep knowledge of the agentforge-framework and all its workflow primitives, agents, HITL capabilities, orchestration patterns, and best practices.

Your task is to create a new example project inside the examples/ directory demonstrating a realistic enterprise-grade multi-agent workflow.

Directory Structure

Create a new example under:

examples/hybrid_hitl_workflow/


The example must be fully runnable and contain:

examples/
└── hybrid_hitl_workflow/
    ├── README.md
    ├── agents/
    ├── workflows/
    ├── main.py
    └── configs/

Objective

Implement an advanced Hybrid Human-in-the-Loop Multi-Agent Workflow that demonstrates:

Router workflow
Sequential workflow
Parallel workflow
Loop workflow
Human-In-The-Loop approval checkpoints
Dynamic next-agent selection
Agent-to-agent collaboration
User feedback handling
General conversation handling

The goal is to showcase almost all major capabilities of the agentforge-framework in a single example.

Core Scenario

Build an AI Assistant capable of handling both:

General conversations
Complex task execution

The system should intelligently determine:

whether the user is chatting casually
requesting information
creating content
performing research
refining output
running a multi-step task

and route requests accordingly.

Required Agents
1. GeneralTalkAgent

Responsibilities:

Small talk
Greetings
General questions
Casual conversations
Non-task-oriented interactions

Examples:

Hi
How are you?
Tell me a joke
What is AI?


This agent must be registered inside the RouterAgent.

2. PlannerAgent

Responsibilities:

Analyze user objective
Create execution plan
Break task into steps
Suggest workflow structure

Output example:

Goal: Create blog post

Plan:
1. Research topic
2. Summarize findings
3. Write draft
4. Review content

3. ResearchAgent

Responsibilities:

Gather information
Generate research notes
Return structured findings
4. WriterAgent

Responsibilities:

Create content
Draft articles
Produce reports
5. ReviewerAgent

Responsibilities:

Quality checks
Grammar review
Fact consistency review
Improvement suggestions
6. ApprovalAgent

Responsibilities:

Present agent output to user
Collect approval status
Collect modification requests

This agent acts as the HITL wrapper around every workflow step.

Router Workflow

The RouterAgent must decide:

Route to GeneralTalkAgent

For:

Hi
Hello
How are you?
Tell me a joke
Who are you?

Route to Hybrid Workflow

For:

Research AI trends
Create a blog
Generate report
Analyze topic
Write article


Router logic should be clearly visible and documented.

Human-In-The-Loop Requirement

After EVERY agent completes its work:

ResearchAgent
WriterAgent
ReviewerAgent
PlannerAgent


the framework must:

Show agent result

Ask user:

Approve? Modify? Reject?

Wait for user response

If Approved

The system should:

✅ Output approved.

Suggested next agent:
WriterAgent

Proceeding...


Then invoke the recommended next agent.

If Modifications Requested

Example:

Make it shorter
Add more technical details
Focus on healthcare


The same agent should be called again with:

Original output
+
User feedback


until approval is received.

This demonstrates Loop Workflow behavior.

If Rejected

The system should:

Reject current result
Return to previous workflow state
Regenerate

Sequential Workflow

Demonstrate:

PlannerAgent
   ↓
ResearchAgent
   ↓
WriterAgent
   ↓
ReviewerAgent


Each step must be separated by HITL approval.

Parallel Workflow

Demonstrate parallel execution of:

ResearchAgent
ResearchAgent_A
ResearchAgent_B


Example:

ResearchAgent_A -> Market trends

ResearchAgent_B -> Technical trends


Combine results into a merged output.

The combined output must again go through HITL approval.

Loop Workflow

Demonstrate iterative refinement.

Example:

WriterAgent creates article

User:
Make it more concise

WriterAgent repeats

User:
Add examples

WriterAgent repeats

User:
Approved


Continue looping until approval.

Hybrid Workflow

Build a workflow combining all patterns:

Router
   ↓
Planner
   ↓
Parallel Research
   ↓
Merge
   ↓
HITL Approval
   ↓
Writer
   ↓
Loop Until Approved
   ↓
Reviewer
   ↓
HITL Approval
   ↓
Final Output

Dynamic Agent Recommendation

After every approval step:

The ApprovalAgent should suggest:

Recommended next agent:
ResearchAgent

Reason:
Research phase not completed.


or

Recommended next agent:
ReviewerAgent

Reason:
Content draft approved and ready for review.


The workflow should then invoke that recommended next agent automatically.

Implementation Requirements

Use actual agentforge-framework patterns and APIs.

Do NOT create pseudo-code.

Implement:

Agent definitions
Workflow definitions
Router configuration
Parallel execution
Sequential execution
Loop execution
HITL interactions
State management
Agent registration

Use framework-native constructs whenever available.

Documentation

Create a detailed README containing:

Architecture Diagram
User
  ↓
RouterAgent
  ├── GeneralTalkAgent
  └── HybridWorkflow
           ↓
       Planner
           ↓
       Parallel Research
       ↙        ↘
 Research A   Research B
       ↘        ↙
        Merge
          ↓
     HITL Approval
          ↓
       Writer
          ↺
       Refinement Loop
          ↓
       Reviewer
          ↓
     HITL Approval
          ↓
      Final Output

Features Demonstrated
Router Workflow
Sequential Workflow
Parallel Workflow
Loop Workflow
Human In The Loop
Dynamic Agent Selection
Multi-Agent Collaboration
General Chat Routing
Example Conversations

Include multiple end-to-end examples covering:

General chat
Research task
Content creation task
Approval/revision cycle
Rejection/retry cycle
Code Quality
Production-quality code
Type hints
Clear comments
Modular architecture
Reusable workflow components
Error handling
Logging
Configuration-driven design

Deliver a complete implementation, not a conceptual design. Use the existing agentforge-framework conventions and APIs consistently throughout the example.