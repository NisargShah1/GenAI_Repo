import os
import re
import math
import fnmatch
import difflib
from pathlib import Path
from typing import Dict, Any, List, Optional
from collections import Counter
import config

def _resolve_path(path_str: str) -> Path:
    """Helper to safely resolve a path within or relative to the default workspace root."""
    p = Path(path_str)
    if not p.is_absolute():
        p = (Path(config.DEFAULT_WORKSPACE_DIR) / p).resolve()
    return p

def read_file(filepath: str, start_line: int = 1, max_lines: int = 200) -> Dict[str, Any]:
    """
    Read a text file and return numbered lines. Use before editing when file context is needed.
    
    Args:
        filepath: Path to the file (absolute or relative to workspace).
        start_line: 1-indexed line number to start reading from. Default is 1.
        max_lines: Maximum number of lines to read. Default is 200.
        
    Returns:
        A dictionary containing the filepath, total line count, read line range, and the lines of content.
    """
    try:
        path = _resolve_path(filepath)
        if not path.exists():
            return {"status": "error", "message": f"File not found: {filepath}"}
        if not path.is_file():
            return {"status": "error", "message": f"Path is not a file: {filepath}"}

        with open(path, "r", encoding="utf-8", errors="replace") as f:
            all_lines = f.readlines()

        total_lines = len(all_lines)
        start_idx = max(0, start_line - 1)
        end_idx = min(total_lines, start_idx + max_lines)

        selected_lines = all_lines[start_idx:end_idx]
        formatted_content = "".join(
            f"{i + start_idx + 1}: {line}" for i, line in enumerate(selected_lines)
        )

        return {
            "status": "success",
            "filepath": str(path),
            "total_lines": total_lines,
            "start_line": start_idx + 1,
            "end_line": end_idx,
            "lines_returned": len(selected_lines),
            "content": formatted_content,
        }
    except Exception as e:
        return {"status": "error", "message": f"Failed to read file: {str(e)}"}

def find_files(pattern: str, directory: str = ".", recursive: bool = True) -> Dict[str, Any]:
    """
    Find files by filename/glob. Use when you need to locate a file.
    
    Args:
        pattern: Glob pattern to match filenames against (e.g. '*.py', '*agent*').
        directory: Directory to search in (relative or absolute). Defaults to current workspace.
        recursive: Whether to search recursively in subdirectories. Default is True.
        
    Returns:
        A dictionary containing matching files list, count of matches, and base search path.
    """
    try:
        root_dir = _resolve_path(directory)
        if not root_dir.exists() or not root_dir.is_dir():
            return {"status": "error", "message": f"Directory not found: {directory}"}

        matches = []
        skip_dirs = {".git", ".venv", "venv", "__pycache__", "node_modules", ".idea", ".vscode"}

        if recursive:
            for root, dirs, files in os.walk(root_dir):
                dirs[:] = [d for d in dirs if d not in skip_dirs]
                for file in files:
                    if fnmatch.fnmatch(file, pattern):
                        full_path = Path(root) / file
                        rel_path = full_path.relative_to(root_dir)
                        matches.append(str(rel_path))
        else:
            for item in root_dir.iterdir():
                if item.is_file() and fnmatch.fnmatch(item.name, pattern):
                    matches.append(item.name)

        return {
            "status": "success",
            "directory": str(root_dir),
            "pattern": pattern,
            "match_count": len(matches),
            "matched_files": matches[:100],  # Limit to first 100 for token efficiency
            "truncated": len(matches) > 100,
        }
    except Exception as e:
        return {"status": "error", "message": f"Failed to find files: {str(e)}"}

def search_and_count(
    query: str,
    directory: str = ".",
    file_pattern: str = "*",
    is_regex: bool = False
) -> Dict[str, Any]:
    """
    Search file contents for exact text or regex. Use when you know what to find.
    
    Args:
        query: String or regex pattern to search for.
        directory: Directory path to search within. Defaults to current workspace.
        file_pattern: File glob filter (e.g. '*.py', '*.md', '*.*'). Defaults to '*'.
        is_regex: Whether query should be treated as a regular expression. Defaults to False.
        
    Returns:
        A dictionary with total matches count, total files searched, matching files list with line numbers & snippets.
    """
    try:
        root_dir = _resolve_path(directory)
        if not root_dir.exists() or not root_dir.is_dir():
            return {"status": "error", "message": f"Directory not found: {directory}"}

        if is_regex:
            pattern_re = re.compile(query, re.IGNORECASE)
        else:
            pattern_re = re.compile(re.escape(query), re.IGNORECASE)

        skip_dirs = {".git", ".venv", "venv", "__pycache__", "node_modules", ".idea", ".vscode"}
        results = []
        total_matches = 0
        total_files_scanned = 0
        matching_files_count = 0

        for root, dirs, files in os.walk(root_dir):
            dirs[:] = [d for d in dirs if d not in skip_dirs]
            for file in files:
                if fnmatch.fnmatch(file, file_pattern):
                    total_files_scanned += 1
                    file_path = Path(root) / file
                    try:
                        with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
                            lines = f.readlines()
                    except Exception:
                        continue

                    file_matches = []
                    for line_num, line in enumerate(lines, start=1):
                        if pattern_re.search(line):
                            file_matches.append({
                                "line_number": line_num,
                                "content": line.strip()[:150]
                            })
                            total_matches += 1

                    if file_matches:
                        matching_files_count += 1
                        rel_path = file_path.relative_to(root_dir)
                        results.append({
                            "file": str(rel_path),
                            "match_count": len(file_matches),
                            "snippets": file_matches[:10]  # Limit per file snippets
                        })

        return {
            "status": "success",
            "query": query,
            "directory": str(root_dir),
            "file_pattern": file_pattern,
            "total_matches": total_matches,
            "matching_files_count": matching_files_count,
            "total_files_scanned": total_files_scanned,
            "results": results[:50],  # Top 50 matching files
        }
    except Exception as e:
        return {"status": "error", "message": f"Failed during search and count: {str(e)}"}

def list_directory(directory: str = ".", max_depth: int = 2) -> Dict[str, Any]:
    """
    List workspace files/directories. Use to discover project structure.
    
    Args:
        directory: Directory to list. Defaults to current workspace.
        max_depth: Maximum directory recursion depth (default 2).
        
    Returns:
        A dictionary containing folders, files, and counts.
    """
    try:
        root_dir = _resolve_path(directory)
        if not root_dir.exists() or not root_dir.is_dir():
            return {"status": "error", "message": f"Directory not found: {directory}"}

        skip_dirs = {".git", ".venv", "venv", "__pycache__", "node_modules"}
        items = []

        def _traverse(current_path: Path, current_depth: int):
            if current_depth > max_depth:
                return
            try:
                for entry in sorted(current_path.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower())):
                    if entry.name in skip_dirs:
                        continue
                    rel_p = entry.relative_to(root_dir)
                    if entry.is_dir():
                        items.append({"path": str(rel_p), "type": "directory"})
                        _traverse(entry, current_depth + 1)
                    else:
                        items.append({
                            "path": str(rel_p),
                            "type": "file",
                            "size_bytes": entry.stat().st_size
                        })
            except PermissionError:
                pass

        _traverse(root_dir, 1)

        return {
            "status": "success",
            "directory": str(root_dir),
            "total_items": len(items),
            "items": items[:150],
        }
    except Exception as e:
        return {"status": "error", "message": f"Failed to list directory: {str(e)}"}


# ---------------------------------------------------------------------------
# Similarity search helpers (no embeddings)
# ---------------------------------------------------------------------------

_STOP_WORDS = {
    "a", "an", "the", "and", "or", "but", "in", "on", "at", "to", "of",
    "for", "with", "is", "was", "are", "were", "be", "been", "that", "it",
    "this", "as", "by", "from", "not", "if", "do", "so", "we", "you", "i",
}

def _tokenize(text: str) -> List[str]:
    """Lowercase, strip punctuation, split into words, remove stop words."""
    words = re.findall(r"[a-z0-9]+", text.lower())
    return [w for w in words if len(w) > 1 and w not in _STOP_WORDS]

def _ngrams(words: List[str], n: int) -> List[str]:
    """Generate n-gram tuples joined as strings from a word list."""
    return [" ".join(words[i:i + n]) for i in range(len(words) - n + 1)]

def _bm25_score(
    query_tokens: List[str],
    doc_tokens: List[str],
    doc_len: int,
    avg_doc_len: float,
    df: Dict[str, int],
    num_docs: int,
    k1: float = 1.5,
    b: float = 0.75,
) -> float:
    """BM25 relevance scoring (no embedding, pure term statistics)."""
    if not doc_tokens or not query_tokens:
        return 0.0
    doc_freq = Counter(doc_tokens)
    score = 0.0
    for term in query_tokens:
        if term not in doc_freq:
            continue
        tf = doc_freq[term]
        idf_val = math.log((num_docs - df.get(term, 0) + 0.5) / (df.get(term, 0) + 0.5) + 1)
        tf_norm = (tf * (k1 + 1)) / (tf + k1 * (1 - b + b * doc_len / max(avg_doc_len, 1)))
        score += idf_val * tf_norm
    return score

def _sequence_ratio(a: str, b: str) -> float:
    """SequenceMatcher similarity ratio between two strings."""
    return difflib.SequenceMatcher(None, a, b).ratio()


def fuzzy_search_content(
    query: str,
    directory: str = ".",
    file_pattern: str = "*",
    top_k: int = 10,
    min_score: float = 0.05,
) -> Dict[str, Any]:
    """
    Searches files for content similar to the query using fuzzy/similarity scoring
    without exact matching and without embeddings.

    Uses a combination of BM25 term-frequency ranking, n-gram overlap, and
    SequenceMatcher character similarity to rank lines by relevance.

    Args:
        query: Natural language query or search phrase to match against file content.
        directory: Directory path to search within. Defaults to current workspace.
        file_pattern: File glob filter (e.g. '*.py', '*.md', '*.*'). Defaults to '*'.
        top_k: Maximum number of top-scoring result lines to return. Defaults to 10.
        min_score: Minimum similarity score threshold (0.0 to 1.0). Lines below this are excluded. Defaults to 0.05.

    Returns:
        A dictionary with ranked results containing file path, line number, content snippet, and relevance score.
    """
    try:
        root_dir = _resolve_path(directory)
        if not root_dir.exists() or not root_dir.is_dir():
            return {"status": "error", "message": f"Directory not found: {directory}"}

        query_tokens = _tokenize(query)
        query_bigrams = _ngrams(query_tokens, 2) if len(query_tokens) >= 2 else []
        query_norm = " ".join(query_tokens)
        skip_dirs = {".git", ".venv", "venv", "__pycache__", "node_modules", ".idea", ".vscode"}

        # --- Phase 1: collect all line documents ---
        line_docs: List[Dict] = []  # {file, line_num, raw, tokens}
        for root, dirs, files in os.walk(root_dir):
            dirs[:] = [d for d in dirs if d not in skip_dirs]
            for fname in files:
                if not fnmatch.fnmatch(fname, file_pattern):
                    continue
                fpath = Path(root) / fname
                try:
                    with open(fpath, "r", encoding="utf-8", errors="ignore") as f:
                        for line_num, line in enumerate(f, start=1):
                            stripped = line.strip()
                            if len(stripped) < 3:
                                continue
                            tokens = _tokenize(stripped)
                            if tokens:
                                line_docs.append({
                                    "file": str(fpath.relative_to(root_dir)),
                                    "line_num": line_num,
                                    "raw": stripped[:200],
                                    "tokens": tokens,
                                })
                except Exception:
                    continue

        if not line_docs:
            return {"status": "success", "query": query, "results": [], "total_scanned": 0}

        # --- Phase 2: compute IDF across all docs for BM25 ---
        num_docs = len(line_docs)
        avg_doc_len = sum(len(d["tokens"]) for d in line_docs) / num_docs
        df: Dict[str, int] = Counter()
        for d in line_docs:
            for term in set(d["tokens"]):
                df[term] += 1

        # --- Phase 3: score each line ---
        scored: List[Dict] = []
        for doc in line_docs:
            doc_tokens = doc["tokens"]
            doc_len = len(doc_tokens)

            # BM25
            bm25 = _bm25_score(query_tokens, doc_tokens, doc_len, avg_doc_len, df, num_docs)

            # N-gram overlap (bigram Jaccard between doc and query bigrams)
            doc_bigrams = _ngrams(doc_tokens, 2)
            if query_bigrams and doc_bigrams:
                q_set, d_set = set(query_bigrams), set(doc_bigrams)
                ngram_score = len(q_set & d_set) / len(q_set | d_set)
            else:
                # Unigram Jaccard fallback
                q_set, d_set = set(query_tokens), set(doc_tokens)
                ngram_score = len(q_set & d_set) / len(q_set | d_set) if (q_set | d_set) else 0.0

            # SequenceMatcher character-level similarity
            doc_norm = " ".join(doc_tokens)
            seq_ratio = _sequence_ratio(query_norm, doc_norm[:len(query_norm) * 3])

            # Weighted composite score: BM25 dominates, bigram & seq boost
            composite = (bm25 * 0.6) + (ngram_score * 0.25) + (seq_ratio * 0.15)

            if composite >= min_score:
                scored.append({
                    "file": doc["file"],
                    "line_num": doc["line_num"],
                    "content": doc["raw"],
                    "score": round(composite, 4),
                    "bm25": round(bm25, 4),
                    "ngram_similarity": round(ngram_score, 4),
                    "sequence_ratio": round(seq_ratio, 4),
                })

        # Sort descending by composite score
        scored.sort(key=lambda x: x["score"], reverse=True)
        top_results = scored[:top_k]

        return {
            "status": "success",
            "query": query,
            "directory": str(root_dir),
            "file_pattern": file_pattern,
            "total_lines_scanned": num_docs,
            "results_returned": len(top_results),
            "results": top_results,
        }
    except Exception as e:
        return {"status": "error", "message": f"Failed during fuzzy search: {str(e)}"}
# ---------------------------------------------------------------------------
# File write/update helpers
# ---------------------------------------------------------------------------

def write_file(
    filepath: str,
    content: str,
    overwrite: bool = False,
    create_dirs: bool = True,
) -> Dict[str, Any]:
    """
    Create/write a complete text file. Use for a new file; use edit_file for targeted changes.

    Args:
        filepath: Path to the file (absolute or relative to workspace).
        content: Text content to write.
        overwrite: If False, an existing file is not overwritten.
        create_dirs: Create parent directories when they do not exist.

    Returns:
        Dictionary containing operation status, filepath and bytes written.
    """
    try:
        path = _resolve_path(filepath)

        if path.exists() and not overwrite:
            return {
                "status": "error",
                "message": f"File already exists: {filepath}. Set overwrite=True to replace it.",
            }

        if path.exists() and not path.is_file():
            return {"status": "error", "message": f"Path is not a file: {filepath}"}

        if create_dirs:
            path.parent.mkdir(parents=True, exist_ok=True)

        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(content)

        return {
            "status": "success",
            "operation": "write",
            "filepath": str(path),
            "bytes_written": len(content.encode("utf-8")),
            "lines_written": len(content.splitlines()),
        }
    except Exception as e:
        return {"status": "error", "message": f"Failed to write file: {str(e)}"}


def update_file(
    filepath: str,
    content: str,
    mode: str = "replace",
    start_line: Optional[int] = None,
    end_line: Optional[int] = None,
    old_content: Optional[str] = None,
    create_if_missing: bool = False,
) -> Dict[str, Any]:
    """
    Update an existing file. Use for whole-file replacement or exact block/range replacement; use edit_file for small targeted edits.

    Supported modes:
      - replace: Replace the complete file.
      - lines: Replace a 1-indexed inclusive line range.
      - find_replace: Replace an exact old_content string.

    Args:
        filepath: Path to the file (absolute or relative to workspace).
        content: Replacement content.
        mode: One of replace, lines, find_replace.
        start_line/end_line: Required for mode='lines'.
        old_content: Required for mode='find_replace'.
        create_if_missing: For mode='replace', create the file if missing.

    Returns:
        Dictionary describing the update.
    """
    try:
        path = _resolve_path(filepath)

        if not path.exists():
            if create_if_missing and mode == "replace":
                return write_file(filepath, content, overwrite=False)
            return {"status": "error", "message": f"File not found: {filepath}"}

        if not path.is_file():
            return {"status": "error", "message": f"Path is not a file: {filepath}"}

        with open(path, "r", encoding="utf-8", errors="replace") as f:
            original = f.read()

        if mode == "replace":
            updated = content

        elif mode == "lines":
            if start_line is None or end_line is None:
                return {
                    "status": "error",
                    "message": "start_line and end_line are required for mode='lines'.",
                }
            if start_line < 1 or end_line < start_line:
                return {
                    "status": "error",
                    "message": "Invalid line range. start_line must be >= 1 and end_line >= start_line.",
                }

            lines = original.splitlines(keepends=True)
            if start_line > len(lines):
                return {
                    "status": "error",
                    "message": f"start_line {start_line} is beyond the end of the file ({len(lines)} lines).",
                }

            replacement_lines = content.splitlines(keepends=True)
            if content and not replacement_lines:
                replacement_lines = [content]

            # Preserve the original newline style when the replacement does
            # not explicitly contain a line ending.
            if content and not content.endswith(("\n", "\r")):
                replacement = content + ("\n" if lines[end_line - 1].endswith(("\n", "\r")) else "")
            else:
                replacement = content

            updated = "".join(lines[:start_line - 1]) + replacement + "".join(lines[end_line:])

        elif mode == "find_replace":
            if old_content is None:
                return {
                    "status": "error",
                    "message": "old_content is required for mode='find_replace'.",
                }

            occurrences = original.count(old_content)
            if occurrences == 0:
                return {
                    "status": "error",
                    "message": "old_content was not found in the file.",
                }
            if occurrences > 1:
                return {
                    "status": "error",
                    "message": (
                        f"old_content occurs {occurrences} times. "
                        "Provide a more specific block so the update is unambiguous."
                    ),
                }

            updated = original.replace(old_content, content, 1)

        else:
            return {
                "status": "error",
                "message": "Invalid mode. Use 'replace', 'lines', or 'find_replace'.",
            }

        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(updated)

        return {
            "status": "success",
            "operation": "update",
            "mode": mode,
            "filepath": str(path),
            "bytes_written": len(updated.encode("utf-8")),
            "lines_before": len(original.splitlines()),
            "lines_after": len(updated.splitlines()),
        }

    except Exception as e:
        return {"status": "error", "message": f"Failed to update file: {str(e)}"}
# ---------------------------------------------------------------------------
# Targeted file editing
# ---------------------------------------------------------------------------

def edit_file(
    filepath: str,
    operation: str,
    content: str,
    start_line: Optional[int] = None,
    end_line: Optional[int] = None,
    anchor: Optional[str] = None,
    position: str = "after",
) -> Dict[str, Any]:
    """
    Make a targeted edit to an existing text file.

    Args:
        filepath:
            Path of the existing file to edit. Can be an absolute path or a
            path relative to the configured workspace directory.

        operation:
            Type of edit to perform. Valid values:
              - "insert": Add content at a specific location. Use either
                `anchor` or `start_line` to specify where to insert.
              - "replace_lines": Replace an inclusive range of existing lines.
                Requires both `start_line` and `end_line`.
              - "append": Add content to the end of the file. Line numbers
                and anchor are not required.

        content:
            The exact text/code to insert or use as the replacement.
            For "insert", this is added at the specified location.
            For "replace_lines", this replaces the specified line range.
            For "append", this is added to the end of the file.

        start_line:
            1-based line number used to identify an edit location.
            For "replace_lines", this is the first line to replace.
            For "insert", this means insert immediately before this line.
            Not required when using `anchor` or when operation is "append".

        end_line:
            1-based inclusive last line to replace.
            Only used with operation="replace_lines".
            Must be greater than or equal to `start_line`.

        anchor:
            Exact text or code block used to identify an insertion location.
            Only used with operation="insert".
            The anchor must occur exactly once in the file to avoid editing
            the wrong location.
            When provided, `position` determines whether content is inserted
            before or after the anchor.

        position:
            Where to insert `content` relative to the `anchor`.
            Valid values:
              - "before": Insert content immediately before the anchor.
              - "after": Insert content immediately after the anchor.
            Only used when operation="insert" and `anchor` is provided.
            Defaults to "after".

    Returns:
        A dictionary containing the operation status, filepath, operation,
        and line counts before and after the edit.

    Examples:
        Insert after an exact function:
            operation="insert",
            anchor="def my_function():",
            position="after"

        Replace lines 20 through 25:
            operation="replace_lines",
            start_line=20,
            end_line=25

        Insert before line 15:
            operation="insert",
            start_line=15

        Append to file:
            operation="append"
    """
    try:
        path = _resolve_path(filepath)

        if not path.exists():
            return {"status": "error", "message": f"File not found: {filepath}"}

        if not path.is_file():
            return {"status": "error", "message": f"Path is not a file: {filepath}"}

        if operation not in {"insert", "replace_lines", "append"}:
            return {
                "status": "error",
                "message": "operation must be 'insert', 'replace_lines', or 'append'.",
            }

        original = path.read_text(encoding="utf-8", errors="replace")
        lines = original.splitlines(keepends=True)
        lines_before = len(lines)

        if operation == "append":
            prefix = "\n" if original and not original.endswith(("\n", "\r")) else ""
            updated = original + prefix + content

        elif operation == "replace_lines":
            if start_line is None or end_line is None:
                return {
                    "status": "error",
                    "message": "replace_lines requires start_line and end_line.",
                }

            if start_line < 1 or end_line < start_line:
                return {
                    "status": "error",
                    "message": "Invalid line range.",
                }

            if end_line > len(lines):
                return {
                    "status": "error",
                    "message": (
                        f"end_line {end_line} is beyond the file's "
                        f"{len(lines)} lines."
                    ),
                }

            replacement = content
            if (
                replacement
                and not replacement.endswith(("\n", "\r"))
                and lines[end_line - 1].endswith(("\n", "\r"))
            ):
                replacement += "\n"

            updated = (
                "".join(lines[: start_line - 1])
                + replacement
                + "".join(lines[end_line:])
            )

        else:  # insert
            if anchor is not None:
                if position not in {"before", "after"}:
                    return {
                        "status": "error",
                        "message": "position must be 'before' or 'after'.",
                    }

                occurrences = original.count(anchor)

                if occurrences == 0:
                    return {
                        "status": "error",
                        "message": "Anchor was not found in the file.",
                    }

                if occurrences > 1:
                    return {
                        "status": "error",
                        "message": (
                            f"Anchor occurs {occurrences} times. "
                            "Provide a more specific anchor."
                        ),
                    }

                replacement = (
                    content + anchor
                    if position == "before"
                    else anchor + content
                )
                updated = original.replace(anchor, replacement, 1)

            elif start_line is not None:
                if start_line < 1 or start_line > len(lines) + 1:
                    return {
                        "status": "error",
                        "message": (
                            f"Invalid insertion line {start_line}. "
                            f"Valid range is 1..{len(lines) + 1}."
                        ),
                    }

                insertion = content
                if (
                    insertion
                    and not insertion.endswith(("\n", "\r"))
                    and start_line <= len(lines)
                    and lines[start_line - 1].endswith(("\n", "\r"))
                ):
                    insertion += "\n"

                updated = (
                    "".join(lines[: start_line - 1])
                    + insertion
                    + "".join(lines[start_line - 1:])
                )

            else:
                return {
                    "status": "error",
                    "message": "insert requires either anchor or start_line.",
                }

        path.write_text(updated, encoding="utf-8", newline="")

        return {
            "status": "success",
            "operation": operation,
            "filepath": str(path),
            "lines_before": lines_before,
            "lines_after": len(updated.splitlines()),
        }

    except Exception as e:
        return {
            "status": "error",
            "message": f"Failed to edit file: {str(e)}",
        }