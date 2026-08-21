"""Neo4j-backed knowledge graph of local folders and files."""

from .store import (
    Neo4jStore,
    Neo4jUnavailableError,
    get_store,
    reset_store,
)
from .ingestion import IngestionResult, ingest_folder
from .retrieval import RetrievedChunk, RetrievalResult, format_context, retrieve_context

__all__ = [
    "Neo4jStore",
    "Neo4jUnavailableError",
    "get_store",
    "reset_store",
    "IngestionResult",
    "ingest_folder",
    "RetrievedChunk",
    "RetrievalResult",
    "format_context",
    "retrieve_context",
]
