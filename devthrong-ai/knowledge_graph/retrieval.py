"""Query the knowledge graph and turn matches into LLM context."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import PurePath
from typing import Any, Dict, List, Optional

import config

from .store import Neo4jStore, Neo4jUnavailableError, get_store

_LUCENE_SPECIAL = re.compile(r'([+\-!(){}\[\]^"~*?:\\/]|&&|\|\|)')

_STOPWORDS = {
    "a", "about", "all", "am", "an", "and", "any", "are", "as", "at", "be",
    "been", "but", "by", "can", "code", "did", "do", "does", "doing", "for",
    "from", "get", "give", "has", "have", "how", "i", "if", "in", "into", "is",
    "it", "its", "just", "me", "my", "of", "on", "or", "our", "please", "show",
    "so", "some", "tell", "that", "the", "their", "them", "then", "there",
    "these", "they", "this", "to", "us", "use", "using", "was", "we", "what",
    "when", "where", "which", "who", "why", "will", "with", "would", "you",
    "your",
}


@dataclass
class RetrievedChunk:
    file_path: str
    file_name: str
    directory: str
    root: str
    relative_path: Optional[str]
    extension: Optional[str]
    size_bytes: Optional[int]
    modified_at: Optional[str]
    chunk_index: int
    start_line: int
    end_line: int
    text: str
    score: float
    match_reason: str

    def as_dict(self) -> Dict[str, Any]:
        return {
            "file_path": self.file_path,
            "file_name": self.file_name,
            "directory": self.directory,
            "root": self.root,
            "relative_path": self.relative_path,
            "extension": self.extension,
            "size_bytes": self.size_bytes,
            "modified_at": self.modified_at,
            "chunk_index": self.chunk_index,
            "start_line": self.start_line,
            "end_line": self.end_line,
            "score": round(self.score, 4),
            "match_reason": self.match_reason,
            "text": self.text,
        }


@dataclass
class RetrievalResult:
    query: str
    terms: List[str] = field(default_factory=list)
    chunks: List[RetrievedChunk] = field(default_factory=list)
    matched_files: List[Dict[str, Any]] = field(default_factory=list)
    matched_directories: List[Dict[str, Any]] = field(default_factory=list)
    roots_searched: List[str] = field(default_factory=list)
    context: str = ""
    error: Optional[str] = None

    @property
    def has_context(self) -> bool:
        return bool(self.chunks)

    def as_dict(self) -> Dict[str, Any]:
        return {
            "query": self.query,
            "terms": self.terms,
            "roots_searched": self.roots_searched,
            "matched_directories": self.matched_directories,
            "matched_files": self.matched_files,
            "chunks": [chunk.as_dict() for chunk in self.chunks],
            "error": self.error,
        }


def extract_terms(query: str) -> List[str]:
    """Split a natural language question into useful search terms."""
    raw_tokens = re.split(r"[^A-Za-z0-9_.\-/]+", query)
    terms: List[str] = []

    for token in raw_tokens:
        token = token.strip(" ._-/")
        if len(token) < 3:
            continue
        if token.lower() in _STOPWORDS:
            continue
        if token not in terms:
            terms.append(token)

        # Split identifiers/paths so `agent/runner.py` also matches `runner`.
        for part in re.split(r"[._\-/]+", token):
            if len(part) >= 3 and part.lower() not in _STOPWORDS and part not in terms:
                terms.append(part)

    return terms


def _escape(term: str) -> str:
    return _LUCENE_SPECIAL.sub(r"\\\1", term)


def build_lucene_query(terms: List[str], fuzzy: bool = True) -> str:
    """Build an OR query, adding a fuzzy variant for longer terms."""
    clauses: List[str] = []
    for term in terms:
        escaped = _escape(term)
        clauses.append(escaped)
        if fuzzy and len(term) >= 5:
            clauses.append(f"{escaped}~1")
    return " OR ".join(clauses)


def _path_overlap_score(path: str, terms: List[str]) -> float:
    """Score how strongly a path mentions the query terms."""
    if not terms:
        return 0.0

    parts = [p.lower() for p in PurePath(path).parts]
    joined = "/".join(parts)
    hits = 0

    for term in terms:
        lowered = term.lower()
        if lowered in parts:
            hits += 2
        elif lowered in joined:
            hits += 1

    return hits / (2.0 * len(terms))


def _dedupe_key(row: Dict[str, Any]) -> str:
    return f"{row.get('file_path')}::{row.get('chunk_index')}"


def retrieve_context(
    query: str,
    store: Optional[Neo4jStore] = None,
    roots: Optional[List[str]] = None,
    max_chunks: Optional[int] = None,
    max_context_chars: Optional[int] = None,
    min_score: float = 0.0,
) -> RetrievalResult:
    """Find graph context relevant to a question.

    Relevance combines three signals: full-text matches on chunk content,
    full-text matches on file paths/names, and directory-name matches. When a
    directory or file in the question matches but its content does not, the
    leading chunks of that directory's files are used so the agent still gets
    context from the folder the user asked about.
    """
    max_chunks = max_chunks or config.KG_MAX_CONTEXT_CHUNKS
    max_context_chars = max_context_chars or config.KG_MAX_CONTEXT_CHARS

    terms = extract_terms(query)
    result = RetrievalResult(query=query, terms=terms, roots_searched=roots or [])

    if not terms:
        return result

    store = store or get_store()

    try:
        store.ensure_schema()
        lucene = build_lucene_query(terms)

        directory_hits = store.search_directories(
            build_lucene_query(terms, fuzzy=False) or lucene,
            limit=config.KG_MAX_DIRECTORY_MATCHES,
            roots=roots,
        )
        file_hits = store.search_files(
            lucene, limit=config.KG_MAX_FILE_MATCHES, roots=roots
        )
        chunk_hits = store.search_chunks(
            lucene, limit=max_chunks * 4, roots=roots
        )
    except Neo4jUnavailableError as exc:
        result.error = str(exc)
        return result

    # Directories whose own name/path matches the question.
    matched_directories = [
        {
            "path": row["path"],
            "name": row["name"],
            "root": row["root"],
            "score": round(
                float(row["score"]) * 0.1 + _path_overlap_score(row["path"], terms), 4
            ),
        }
        for row in directory_hits
        if _path_overlap_score(row["path"], terms) > 0
    ]
    matched_directories.sort(key=lambda item: item["score"], reverse=True)
    result.matched_directories = matched_directories

    matched_dir_paths = {item["path"] for item in matched_directories}

    matched_files = [
        {
            "file_path": row["file_path"],
            "file_name": row["file_name"],
            "directory": row["directory"],
            "root": row["root"],
            "relative_path": row.get("relative_path"),
            "score": round(
                float(row["score"]) * 0.1
                + _path_overlap_score(row["file_path"], terms),
                4,
            ),
        }
        for row in file_hits
        if _path_overlap_score(row["file_path"], terms) > 0
    ]
    matched_files.sort(key=lambda item: item["score"], reverse=True)
    result.matched_files = matched_files

    matched_file_paths = [item["file_path"] for item in matched_files]

    scored: Dict[str, RetrievedChunk] = {}

    def _add(row: Dict[str, Any], base_score: float, reason: str) -> None:
        key = _dedupe_key(row)
        directory = row.get("directory") or ""
        boost = 0.0

        if directory in matched_dir_paths or any(
            directory.startswith(path) for path in matched_dir_paths
        ):
            boost += config.KG_DIRECTORY_MATCH_BOOST
        if row.get("file_path") in matched_file_paths:
            boost += config.KG_FILE_MATCH_BOOST

        score = base_score + boost
        existing = scored.get(key)
        if existing is not None:
            if score > existing.score:
                existing.score = score
                existing.match_reason = reason
            return

        scored[key] = RetrievedChunk(
            file_path=row.get("file_path", ""),
            file_name=row.get("file_name", ""),
            directory=directory,
            root=row.get("root", ""),
            relative_path=row.get("relative_path"),
            extension=row.get("extension"),
            size_bytes=row.get("size_bytes"),
            modified_at=row.get("modified_at"),
            chunk_index=row.get("chunk_index", 0),
            start_line=row.get("start_line", 0),
            end_line=row.get("end_line", 0),
            text=row.get("text", ""),
            score=score,
            match_reason=reason,
        )

    # Lucene scores are unbounded, so normalise them before mixing with the
    # path/directory boosts.
    max_chunk_score = max(
        (float(row.get("score", 0.0)) for row in chunk_hits), default=0.0
    )
    for row in chunk_hits:
        raw = float(row.get("score", 0.0))
        normalised = (
            raw / max_chunk_score * config.KG_CONTENT_SCORE_WEIGHT
            if max_chunk_score > 0
            else 0.0
        )
        _add(row, normalised, "content match")

    # Path-only matches: pull content from the files the question named.
    if matched_file_paths:
        try:
            for row in store.chunks_for_files(
                matched_file_paths[: config.KG_MAX_FILE_MATCHES],
                limit_per_file=config.KG_CHUNKS_PER_MATCHED_FILE,
            ):
                _add(row, config.KG_PATH_ONLY_BASE_SCORE, "file path match")
        except Neo4jUnavailableError as exc:
            result.error = str(exc)

    if matched_dir_paths and len(scored) < max_chunks:
        try:
            for row in store.chunks_in_directories(
                sorted(matched_dir_paths),
                limit=max_chunks * 2,
            ):
                _add(row, config.KG_PATH_ONLY_BASE_SCORE, "directory match")
        except Neo4jUnavailableError as exc:
            result.error = str(exc)

    ranked = sorted(scored.values(), key=lambda c: c.score, reverse=True)
    ranked = [chunk for chunk in ranked if chunk.score >= min_score][:max_chunks]

    result.chunks = ranked
    result.context = format_context(ranked, max_context_chars=max_context_chars)
    return result


def format_context(
    chunks: List[RetrievedChunk],
    max_context_chars: Optional[int] = None,
) -> str:
    """Render chunks as a labelled context block for the LLM prompt."""
    max_context_chars = max_context_chars or config.KG_MAX_CONTEXT_CHARS
    if not chunks:
        return ""

    blocks: List[str] = []
    used = 0

    for index, chunk in enumerate(chunks, start=1):
        header = (
            f"[{index}] path: {chunk.file_path}\n"
            f"    directory: {chunk.directory}\n"
            f"    indexed_root: {chunk.root}\n"
            f"    lines: {chunk.start_line}-{chunk.end_line} "
            f"(chunk {chunk.chunk_index})\n"
            f"    matched_by: {chunk.match_reason} (score {chunk.score:.3f})"
        )
        body = chunk.text.strip()
        block = f"{header}\n---\n{body}\n---"

        if used + len(block) > max_context_chars:
            remaining = max_context_chars - used
            if remaining > len(header) + 40:
                blocks.append(block[:remaining] + "\n... [truncated]")
            break

        blocks.append(block)
        used += len(block)

    return "\n\n".join(blocks)


def build_context_prompt(result: RetrievalResult) -> str:
    """Wrap retrieved context in instructions for the agent turn."""
    if not result.has_context:
        return ""

    files = sorted({chunk.file_path for chunk in result.chunks})
    file_list = "\n".join(f"- {path}" for path in files)

    return (
        "KNOWLEDGE GRAPH CONTEXT (retrieved from Neo4j for this question)\n"
        "The excerpts below come from folders the user indexed. Prefer them "
        "over assumptions, cite the file paths you use, and read the files "
        "with your tools when you need more than the excerpt.\n\n"
        f"Relevant files:\n{file_list}\n\n"
        f"Excerpts:\n{result.context}\n"
    )
