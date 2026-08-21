"""Walk a local folder and store its structure and content in Neo4j."""

from __future__ import annotations

import fnmatch
import hashlib
import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import config

from .store import Neo4jStore, Neo4jUnavailableError, get_store


@dataclass
class IngestionResult:
    root: str
    directories: int = 0
    files: int = 0
    chunks: int = 0
    skipped_files: int = 0
    skipped_reasons: Dict[str, int] = field(default_factory=dict)
    errors: List[str] = field(default_factory=list)
    duration_seconds: float = 0.0

    def as_dict(self) -> Dict[str, Any]:
        return {
            "root": self.root,
            "directories": self.directories,
            "files": self.files,
            "chunks": self.chunks,
            "skipped_files": self.skipped_files,
            "skipped_reasons": self.skipped_reasons,
            "errors": self.errors,
            "duration_seconds": round(self.duration_seconds, 2),
        }


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _is_excluded_dir(name: str) -> bool:
    return any(fnmatch.fnmatch(name, pattern) for pattern in config.KG_EXCLUDED_DIRS)


def _is_excluded_file(name: str) -> bool:
    return any(fnmatch.fnmatch(name, pattern) for pattern in config.KG_EXCLUDED_FILES)


def _is_text_file(path: Path) -> bool:
    if config.KG_TEXT_EXTENSIONS and path.suffix.lower() in config.KG_TEXT_EXTENSIONS:
        return True
    return path.name.lower() in config.KG_TEXT_FILENAMES


def _read_text(path: Path) -> Optional[str]:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except Exception:
        return None


def chunk_text(
    text: str,
    chunk_lines: int = None,
    overlap_lines: int = None,
) -> List[Dict[str, Any]]:
    """Split text into overlapping line windows so line numbers stay reportable."""
    chunk_lines = chunk_lines or config.KG_CHUNK_LINES
    overlap_lines = config.KG_CHUNK_OVERLAP_LINES if overlap_lines is None else overlap_lines
    overlap_lines = max(0, min(overlap_lines, chunk_lines - 1))

    lines = text.splitlines()
    if not lines:
        return []

    chunks: List[Dict[str, Any]] = []
    step = chunk_lines - overlap_lines
    start = 0

    while start < len(lines):
        window = lines[start : start + chunk_lines]
        body = "\n".join(window).strip()
        if body:
            chunks.append(
                {
                    "chunk_index": len(chunks),
                    "start_line": start + 1,
                    "end_line": min(start + chunk_lines, len(lines)),
                    "text": body[: config.KG_MAX_CHUNK_CHARS],
                }
            )
        start += step

    return chunks


def _chunk_id(file_path: str, chunk_index: int) -> str:
    digest = hashlib.sha1(file_path.encode("utf-8")).hexdigest()[:16]
    return f"{digest}:{chunk_index}"


def ingest_folder(
    folder_path: str,
    store: Optional[Neo4jStore] = None,
    index_content: bool = True,
    max_file_size_bytes: Optional[int] = None,
    max_files: Optional[int] = None,
    progress_callback: Optional[Callable[[str, Dict[str, Any]], None]] = None,
) -> IngestionResult:
    """Add a folder tree to the knowledge graph.

    Directories and files become nodes carrying their absolute path, parent
    directory, and indexed root, and text files are additionally split into
    :Chunk nodes so retrieval can quote exact line ranges.
    """
    started = datetime.now(timezone.utc)
    root = Path(folder_path).expanduser()

    if not root.is_absolute():
        root = (Path(config.DEFAULT_WORKSPACE_DIR) / root).resolve()
    else:
        root = root.resolve()

    if not root.exists():
        raise FileNotFoundError(f"Folder not found: {folder_path}")
    if not root.is_dir():
        raise NotADirectoryError(f"Not a folder: {folder_path}")

    store = store or get_store()
    store.ensure_schema()

    root_str = str(root)
    result = IngestionResult(root=root_str)
    max_file_size_bytes = max_file_size_bytes or config.KG_MAX_FILE_SIZE_BYTES
    max_files = max_files or config.KG_MAX_FILES_PER_ROOT
    indexed_at = _now_iso()

    def _skip(reason: str) -> None:
        result.skipped_files += 1
        result.skipped_reasons[reason] = result.skipped_reasons.get(reason, 0) + 1

    directory_rows: List[Dict[str, Any]] = [
        {
            "path": root_str,
            "name": root.name or root_str,
            "parent_path": None,
            "root": root_str,
            "depth": 0,
            "is_root": True,
            "indexed_at": indexed_at,
        }
    ]
    file_rows: List[Dict[str, Any]] = []
    pending_chunks: Dict[str, List[Dict[str, Any]]] = {}

    for current_dir, dir_names, file_names in os.walk(root_str):
        dir_names[:] = sorted(d for d in dir_names if not _is_excluded_dir(d))
        current_path = Path(current_dir)
        depth = len(current_path.relative_to(root).parts)

        if depth > config.KG_MAX_DEPTH:
            dir_names[:] = []
            continue

        for dir_name in dir_names:
            child = current_path / dir_name
            directory_rows.append(
                {
                    "path": str(child),
                    "name": dir_name,
                    "parent_path": str(current_path),
                    "root": root_str,
                    "depth": depth + 1,
                    "is_root": False,
                    "indexed_at": indexed_at,
                }
            )

        for file_name in sorted(file_names):
            if len(file_rows) >= max_files:
                _skip("max_files_reached")
                continue
            if _is_excluded_file(file_name):
                _skip("excluded_pattern")
                continue

            file_path = current_path / file_name
            try:
                stat = file_path.stat()
            except OSError as exc:
                result.errors.append(f"{file_path}: {exc}")
                _skip("stat_error")
                continue

            is_text = _is_text_file(file_path)
            content: Optional[str] = None

            if index_content and is_text:
                if stat.st_size > max_file_size_bytes:
                    _skip("file_too_large")
                else:
                    content = _read_text(file_path)
                    if content is None:
                        _skip("unreadable")

            file_rows.append(
                {
                    "path": str(file_path),
                    "name": file_name,
                    "extension": file_path.suffix.lower(),
                    "directory": str(current_path),
                    "root": root_str,
                    "relative_path": str(file_path.relative_to(root)),
                    "size_bytes": stat.st_size,
                    "modified_at": datetime.fromtimestamp(
                        stat.st_mtime, tz=timezone.utc
                    ).isoformat(),
                    "num_lines": len(content.splitlines()) if content else 0,
                    "is_text": is_text,
                    "indexed_at": indexed_at,
                }
            )

            if content:
                chunks = chunk_text(content)
                pending_chunks[str(file_path)] = [
                    {
                        "id": _chunk_id(str(file_path), chunk["chunk_index"]),
                        "file_path": str(file_path),
                        "directory": str(current_path),
                        "root": root_str,
                        "relative_path": str(file_path.relative_to(root)),
                        **chunk,
                    }
                    for chunk in chunks
                ]

    # Persist directories first so CONTAINS relationships can be attached.
    for batch in _batched(directory_rows, config.KG_WRITE_BATCH_SIZE):
        store.upsert_directories(batch)
    result.directories = len(directory_rows)

    if progress_callback:
        progress_callback("directories", {"count": result.directories})

    for batch in _batched(file_rows, config.KG_WRITE_BATCH_SIZE):
        store.upsert_files(batch)
    result.files = len(file_rows)

    if progress_callback:
        progress_callback("files", {"count": result.files})

    for index, (file_path, chunks) in enumerate(pending_chunks.items(), start=1):
        try:
            store.replace_file_chunks(file_path, chunks)
            result.chunks += len(chunks)
        except Neo4jUnavailableError as exc:
            result.errors.append(f"{file_path}: {exc}")

        if progress_callback and index % 25 == 0:
            progress_callback(
                "chunks",
                {"files_done": index, "files_total": len(pending_chunks)},
            )

    result.duration_seconds = (
        datetime.now(timezone.utc) - started
    ).total_seconds()
    return result


def _batched(rows: List[Dict[str, Any]], size: int):
    for start in range(0, len(rows), size):
        yield rows[start : start + size]
