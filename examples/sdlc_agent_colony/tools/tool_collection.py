import asyncio
import os
from pathlib import Path

import httpx

from agentforge import tool

RAG_API_BASE_URL = os.getenv("RAG_API_BASE_URL", "http://localhost:8000")
RAG_APPLICATION_NAME = os.getenv("SIA_RAG_APPLICATION", "digital_withdrawal")


@tool
def knowledge_search(query: str, top_k: int = 5) -> dict:
    """Search the configured application RAG via the shared FastAPI backend.

    Args:
        query: Specific business capability, requirement, policy, system, or architecture topic.
        top_k: Maximum number of evidence chunks to return (1-10).
    """
    if not query or not query.strip():
        return {"status": "invalid_input", "tool": "knowledge_search", "query": query, "results": []}

    top_k = max(1, min(int(top_k), 10))
    url = f"{RAG_API_BASE_URL}/applications/{RAG_APPLICATION_NAME}/retrieve"

    payload = {
        "agent_id": "SDLC-01",
        "direct_input": query.strip(),
        "retrieval_focus": query.strip(),
        "run_id": "sia_runtime_run",
        "stage_execution_id": "sia_stage_01",
    }

    try:
        response = httpx.post(url, json=payload, timeout=30.0)
        if response.status_code == 422:
            return {
                "status": "no_evidence",
                "tool": "knowledge_search",
                "query": query,
                "results": [],
                "message": "Strict evidence policy enforced: no permitted evidence matched this query.",
            }
        response.raise_for_status()
        data = response.json()
        results = data.get("evidence", [])
        return {
            "status": "ok" if results else "no_evidence",
            "tool": "knowledge_search",
            "retrieval_policy_agent": "SDLC-01",
            "query": query,
            "result_count": len(results),
            "results": results,
            "message": None
            if results
            else "No permitted evidence matched this query in the application RAG.",
        }
    except Exception as exc:
        return {
            "status": "unavailable",
            "tool": "knowledge_search",
            "query": query,
            "results": [],
            "message": f"RAG API service unreachable: {type(exc).__name__}: {exc}",
        }


@tool
def knowledge_get_section(doc_id: str, section_id: str) -> dict:
    """Find retrieved RAG chunks for a document and section identifier via the RAG API.

    Args:
        doc_id: Exact RAG document ID, such as DW-SDD-001 or DW-KB-007.
        section_id: Section identifier or heading fragment to verify.
    """
    if not doc_id.strip() or not section_id.strip():
        return {"status": "invalid_input", "tool": "knowledge_get_section", "content": None}

    url = f"{RAG_API_BASE_URL}/applications/{RAG_APPLICATION_NAME}/query"
    query_text = f"Document {doc_id}; section {section_id}"

    payload = {"agent_id": "SDLC-01", "query": query_text, "top_k": 10}

    try:
        response = httpx.post(url, json=payload, timeout=30.0)
        response.raise_for_status()
        results = response.json().get("results", [])

        document_results = [
            item for item in results if item.get("document_id", "").casefold() == doc_id.casefold()
        ]
        needle = section_id.casefold()
        exact = [
            item
            for item in document_results
            if needle in str(item.get("section", "")).casefold()
            or needle in str(item.get("heading_path", "")).casefold()
        ]

        return {
            "status": "ok" if exact else "section_not_verified",
            "tool": "knowledge_get_section",
            "doc_id": doc_id,
            "section_id": section_id,
            "exact_section_match": bool(exact),
            "content": [
                {
                    "document_id": item.get("document_id"),
                    "title": item.get("title"),
                    "section": item.get("section"),
                    "heading_path": item.get("heading_path"),
                    "content": item.get("retrieved_text"),
                    "source_path": item.get("source_path"),
                    "source_provenance": item.get("source_provenance", []),
                }
                for item in exact
            ],
            "candidate_chunks": len(document_results),
            "message": None if exact else "The RAG API did not verify an exact section match.",
        }
    except Exception as exc:
        return {
            "status": "unavailable",
            "tool": "knowledge_get_section",
            "doc_id": doc_id,
            "section_id": section_id,
            "exact_section_match": False,
            "content": None,
            "message": f"RAG API request failed: {type(exc).__name__}: {exc}",
        }


@tool
def jira_get_ticket(ticket_id: str) -> dict:
    """Retrieve a Jira ticket referenced by the change request."""
    return {
        "status": "not_configured",
        "tool": "jira_get_ticket",
        "ticket_id": ticket_id,
        "message": "Connect this placeholder to the Jira API. Do not infer ticket details.",
    }


@tool
def repo_list_files(path: str = ".") -> dict:
    """List repository files to verify whether a referenced path exists."""
    return {
        "status": "not_configured",
        "tool": "repo_list_files",
        "path": path,
        "message": "Connect this placeholder to a repository browser API.",
        "files": [],
    }


@tool
def repo_read_file(path: str) -> dict:
    """Read a repository file to verify implementation details."""
    return {
        "status": "not_configured",
        "tool": "repo_read_file",
        "path": path,
        "message": "Connect this placeholder to a repository browser API.",
        "content": None,
    }


@tool
async def save_into_markdown(crd_content: str, file_path: str) -> dict:
    """Save the generated CRD content into a Markdown file asynchronously."""
    try:
        target = await asyncio.to_thread(Path(file_path).resolve)
        await asyncio.to_thread(target.parent.mkdir, parents=True, exist_ok=True)
        await asyncio.to_thread(target.write_text, crd_content, encoding="utf-8")
        return {
            "status": "ok",
            "tool": "save_into_markdown",
            "file_path": file_path,
            "message": f"CRD content successfully saved to {file_path}.",
        }
    except Exception as exc:
        return {
            "status": "error",
            "tool": "save_into_markdown",
            "file_path": file_path,
            "message": f"Failed to save CRD content: {type(exc).__name__}: {exc}",
        }
