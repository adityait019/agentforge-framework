"""Native SEL Tasks for RAG querying and knowledge retrieval.

Wraps RAGClient into @task primitives with automatic retries, exponential backoff,
timeout enforcement, and OpenAPI schema generation.
"""

from __future__ import annotations

import logging
from typing import Any

from agentforge import task
from examples.sdlc_agent.configs.settings import SDLCConfig
from examples.sdlc_agent.tools.rag_client import RAGClient

logger = logging.getLogger("agentforge.sdlc.rag_tasks")

# Module-level client instance (can be configured)
_default_client: RAGClient | None = None


def get_rag_client(config: SDLCConfig | None = None) -> RAGClient:
    """Get or initialize the shared RAG client."""
    global _default_client
    if _default_client is None:
        cfg = config or SDLCConfig()
        _default_client = RAGClient(
            base_url=cfg.rag_base_url,
            application_name=cfg.rag_application_name,
            mock_mode=cfg.use_mock_rag,
        )
    return _default_client


def set_rag_client(client: RAGClient) -> None:
    """Set custom RAGClient instance."""
    global _default_client
    _default_client = client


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
) -> dict[str, Any]:
    """Retrieve grounded architecture contracts, policies, and baselines from the RAG store.

    Args:
        agent_id: The calling SDLC agent ID (e.g. SDLC-01, SDLC-02, SDLC-03, SDLC-04).
        query_text: Specific domain query, policy topic, or architecture component name.
        retrieval_focus: Guidance focus area (e.g. limits, fraud, security, schemas, ledger).
    """
    client = get_rag_client()
    return await client.query(
        agent_id=agent_id,
        query=query_text,
        top_k=5,
    )


@task(
    idempotent=True,
    retries=3,
    retry_delay_sec=1.0,
    retry_backoff=2.0,
    timeout_sec=15.0,
)
async def get_rag_envelope(
    agent_id: str,
    direct_input_summary: str,
    retrieval_focus: str = "general",
) -> dict[str, Any]:
    """Fetch the curated RAG stage envelope containing evidence chunks and application context.

    Args:
        agent_id: The designated SDLC agent identifier (SDLC-01, SDLC-02, SDLC-03, or SDLC-04).
        direct_input_summary: Summary of current stage direct input or upstream approved deliverable.
        retrieval_focus: Guidance focus area for the stage retrieval.
    """
    client = get_rag_client()
    return await client.envelope(
        agent_id=agent_id,
        direct_input={"summary": direct_input_summary},
        retrieval_focus=retrieval_focus,
    )
