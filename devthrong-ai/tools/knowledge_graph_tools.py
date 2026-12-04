"""Agent tools for querying the Neo4j file knowledge graph."""

from typing import Any, Dict

import config
from knowledge_graph import (
    Neo4jUnavailableError,
    get_store,
    retrieve_context,
)


def search_knowledge_graph(
    query: str,
    directory: str = "",
    max_results: int = 5,
) -> Dict[str, Any]:
    """
    Search the Neo4j knowledge graph of indexed folders for relevant file excerpts.

    Args:
        query: Natural language question or keywords to look for.
        directory: Optional indexed root path to restrict the search to.
        max_results: Maximum number of file excerpts to return. Default is 5.

    Returns:
        Dictionary with matched directories, matched files, and excerpts including path, directory and line range metadata.
    """
    try:
        roots = [directory] if directory else None
        result = retrieve_context(
            query,
            roots=roots,
            max_chunks=max(1, min(int(max_results or 5), config.KG_MAX_CONTEXT_CHUNKS * 2)),
        )

        if result.error:
            return {"status": "error", "message": result.error}

        return {
            "status": "success",
            "query": query,
            "terms": result.terms,
            "matched_directories": result.matched_directories,
            "matched_files": result.matched_files,
            "results": [chunk.as_dict() for chunk in result.chunks],
            "result_count": len(result.chunks),
        }
    except Neo4jUnavailableError as exc:
        return {"status": "error", "message": str(exc)}
    except Exception as exc:
        return {"status": "error", "message": f"Knowledge graph search failed: {exc}"}


def list_knowledge_graph_folders() -> Dict[str, Any]:
    """
    List the folders currently indexed in the Neo4j knowledge graph.

    Returns:
        Dictionary containing each indexed root path with its file and directory counts.
    """
    try:
        store = get_store()
        roots = store.list_roots()
        stats = store.graph_stats()
        return {
            "status": "success",
            "roots": roots,
            "totals": stats,
        }
    except Neo4jUnavailableError as exc:
        return {"status": "error", "message": str(exc)}
    except Exception as exc:
        return {"status": "error", "message": f"Failed to list indexed folders: {exc}"}
