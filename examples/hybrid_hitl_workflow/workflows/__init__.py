"""Workflows package for the Hybrid HITL Multi-Agent Workflow."""

from examples.hybrid_hitl_workflow.workflows.hybrid_orchestrator import (
    HybridTaskWorkflow,
    create_hybrid_hitl_assistant,
)
from examples.hybrid_hitl_workflow.workflows.parallel_research import (
    ParallelResearchHITLWorkflow,
    create_native_parallel_research_agent,
    merge_research_dossiers,
)
from examples.hybrid_hitl_workflow.workflows.refinement_loop import (
    RefinementLoopHITLWorkflow,
    create_native_loop_agent,
)
from examples.hybrid_hitl_workflow.workflows.sequential_pipeline import (
    SequentialHITLPipeline,
    create_native_sequential_pipeline,
)

__all__ = [
    "HybridTaskWorkflow",
    "create_hybrid_hitl_assistant",
    "ParallelResearchHITLWorkflow",
    "create_native_parallel_research_agent",
    "merge_research_dossiers",
    "RefinementLoopHITLWorkflow",
    "create_native_loop_agent",
    "SequentialHITLPipeline",
    "create_native_sequential_pipeline",
]
