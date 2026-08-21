"""Neo4j connection handling and Cypher access for the file knowledge graph.

Graph model
-----------
    (:Directory {path, name, parent_path, root, depth})
        -[:CONTAINS]-> (:Directory)
        -[:CONTAINS]-> (:File {path, name, extension, directory, root,
                               size_bytes, modified_at, num_lines})
    (:Chunk {id, file_path, directory, root, chunk_index,
             start_line, end_line, text}) -[:PART_OF]-> (:File)
    (:Chunk) -[:NEXT_CHUNK]-> (:Chunk)

Every node carries the absolute ``path`` plus its owning ``directory`` and
indexed ``root`` so retrieval can report where context came from.
"""

from __future__ import annotations

import ssl
import threading
from typing import Any, Dict, List, Optional, Tuple

import config


class Neo4jUnavailableError(RuntimeError):
    """Raised when the Neo4j driver or server cannot be used."""


# Routing schemes (Aura / clusters) mapped to the direct scheme to retry with
# when the routing table cannot be fetched, e.g. behind a firewall or proxy
# that blocks the routing handshake.
_DIRECT_SCHEME_FALLBACK = {
    "neo4j": "bolt",
    "neo4j+s": "bolt+s",
    "neo4j+ssc": "bolt+ssc",
}

_ROUTING_HINT = (
    "Could not fetch the Neo4j routing table. Common causes: the Aura instance "
    "is paused, outbound TCP port 7687 is blocked by a firewall/proxy, or the "
    "URI scheme is wrong. For Aura use neo4j+s://<id>.databases.neo4j.io with "
    "user `neo4j`; a direct bolt+s://<id>.databases.neo4j.io URI also works "
    "for a single instance."
)


def _direct_uri(uri: str) -> Optional[str]:
    """Return the equivalent single-instance URI for a routing URI."""
    scheme, separator, rest = uri.partition("://")
    if not separator:
        return None
    fallback = _DIRECT_SCHEME_FALLBACK.get(scheme.lower())
    return f"{fallback}://{rest}" if fallback else None


def _is_routing_error(exc: Optional[BaseException]) -> bool:
    """True when the failure looks like a routing/discovery problem."""
    if exc is None:
        return False
    text = str(exc).lower()
    return "routing" in text or "unable to retrieve routing information" in text


# TLS schemes: `+s` verifies the certificate chain, `+ssc` accepts self-signed
# certificates. The plain schemes allow explicit TLS configuration.
_SELF_SIGNED_SCHEME = {
    "neo4j+s": "neo4j+ssc",
    "bolt+s": "bolt+ssc",
    "neo4j": "neo4j+ssc",
    "bolt": "bolt+ssc",
}

_BASE_SCHEME = {
    "neo4j+s": "neo4j",
    "neo4j+ssc": "neo4j",
    "bolt+s": "bolt",
    "bolt+ssc": "bolt",
}

_TLS_HINT = (
    "TLS certificate verification failed. This usually means a corporate "
    "proxy/antivirus is intercepting TLS, or the local CA bundle is missing or "
    "outdated. Fixes: point NEO4J_CA_CERT_FILE at the proxy's root CA "
    "certificate (recommended), run `pip install --upgrade certifi`, or set "
    "NEO4J_TRUST_ALL_CERTIFICATES=true to keep the connection encrypted "
    "without verifying the certificate."
)


def _is_tls_error(exc: Optional[BaseException]) -> bool:
    """True when the failure looks like a TLS/certificate problem."""
    if exc is None:
        return False
    text = str(exc).lower()
    return (
        "sslcertverificationerror" in text
        or "certificate verify failed" in text
        or "failed to establish encrypted connection" in text
        or ("ssl" in text and "certificate" in text)
    )


def _swap_scheme(uri: str, mapping: Dict[str, str]) -> Optional[str]:
    """Rewrite the URI scheme using ``mapping``; None when not applicable."""
    scheme, separator, rest = uri.partition("://")
    if not separator:
        return None
    new_scheme = mapping.get(scheme.lower())
    return f"{new_scheme}://{rest}" if new_scheme else None


CONSTRAINTS = [
    "CREATE CONSTRAINT kg_directory_path IF NOT EXISTS "
    "FOR (d:Directory) REQUIRE d.path IS UNIQUE",
    "CREATE CONSTRAINT kg_file_path IF NOT EXISTS "
    "FOR (f:File) REQUIRE f.path IS UNIQUE",
    "CREATE CONSTRAINT kg_chunk_id IF NOT EXISTS "
    "FOR (c:Chunk) REQUIRE c.id IS UNIQUE",
]

INDEXES = [
    "CREATE INDEX kg_file_directory IF NOT EXISTS FOR (f:File) ON (f.directory)",
    "CREATE INDEX kg_file_root IF NOT EXISTS FOR (f:File) ON (f.root)",
    "CREATE INDEX kg_file_name IF NOT EXISTS FOR (f:File) ON (f.name)",
    "CREATE INDEX kg_chunk_file IF NOT EXISTS FOR (c:Chunk) ON (c.file_path)",
    "CREATE INDEX kg_directory_root IF NOT EXISTS FOR (d:Directory) ON (d.root)",
]

FULLTEXT_INDEXES = [
    (
        "CREATE FULLTEXT INDEX kg_chunk_text IF NOT EXISTS "
        "FOR (c:Chunk) ON EACH [c.text]"
    ),
    (
        "CREATE FULLTEXT INDEX kg_file_search IF NOT EXISTS "
        "FOR (f:File) ON EACH [f.path, f.name]"
    ),
    (
        "CREATE FULLTEXT INDEX kg_directory_search IF NOT EXISTS "
        "FOR (d:Directory) ON EACH [d.path, d.name]"
    ),
]


class Neo4jStore:
    """Thin wrapper around the Neo4j driver with graph specific helpers."""

    def __init__(
        self,
        uri: Optional[str] = None,
        user: Optional[str] = None,
        password: Optional[str] = None,
        database: Optional[str] = None,
    ):
        self.uri = uri or config.NEO4J_URI
        self.user = user or config.NEO4J_USER
        self.password = password or config.NEO4J_PASSWORD
        self.database = database or config.NEO4J_DATABASE
        self._driver = None
        self._schema_ready = False

    # -- connection ------------------------------------------------------
    @property
    def driver(self):
        if self._driver is None:
            try:
                from neo4j import GraphDatabase
            except ImportError as exc:
                raise Neo4jUnavailableError(
                    "The `neo4j` package is not installed. "
                    "Run `pip install -r requirements.txt`."
                ) from exc

            self._driver = self._connect(GraphDatabase)
        return self._driver

    def _tls_target(self, uri: str) -> Tuple[str, Dict[str, Any]]:
        """
        Apply TLS preferences to a URI and return ``(uri, driver_kwargs)``.

        NEO4J_TRUST_ALL_CERTIFICATES switches to the ``+ssc`` scheme (still
        encrypted, certificate not verified). NEO4J_CA_CERT_FILE keeps
        verification but trusts a custom root CA, which requires the plain
        scheme because ``+s``/``+ssc`` URIs forbid explicit TLS settings.
        """
        kwargs: Dict[str, Any] = {}

        if config.NEO4J_TRUST_ALL_CERTIFICATES:
            return _swap_scheme(uri, _SELF_SIGNED_SCHEME) or uri, kwargs

        ca_file = config.NEO4J_CA_CERT_FILE
        if ca_file:
            context = ssl.create_default_context(cafile=ca_file)
            kwargs["ssl_context"] = context
            return _swap_scheme(uri, _BASE_SCHEME) or uri, kwargs

        return uri, kwargs

    def _connect(self, graph_database: Any):
        """
        Create a verified driver.

        Routing URIs (``neo4j://``, ``neo4j+s://``) are retried once with the
        matching direct scheme (``bolt://``, ``bolt+s://``) so a blocked routing
        handshake still connects to a single instance such as Aura.
        """
        requested_uri, tls_kwargs = self._tls_target(self.uri)
        candidates = [requested_uri]
        fallback = _direct_uri(requested_uri)
        if fallback:
            candidates.append(fallback)

        last_error: Optional[BaseException] = None
        for candidate in candidates:
            driver = None
            try:
                driver = graph_database.driver(
                    candidate,
                    auth=(self.user, self.password),
                    connection_timeout=config.NEO4J_CONNECTION_TIMEOUT,
                    **tls_kwargs,
                )
                driver.verify_connectivity()
                self.uri = candidate
                return driver
            except Exception as exc:
                last_error = exc
                if driver is not None:
                    try:
                        driver.close()
                    except Exception:
                        pass
                if not _is_routing_error(exc):
                    break

        message = f"Could not connect to Neo4j at {requested_uri}: {last_error}"
        if _is_tls_error(last_error):
            message = f"{message}. {_TLS_HINT}"
        elif _is_routing_error(last_error):
            message = f"{message}. {_ROUTING_HINT}"
        raise Neo4jUnavailableError(message) from last_error

    def close(self) -> None:
        if self._driver is not None:
            self._driver.close()
            self._driver = None
            self._schema_ready = False

    def verify_connection(self) -> Dict[str, Any]:
        """Return connection status without raising."""
        try:
            self.driver.verify_connectivity()
            return {"connected": True, "uri": self.uri, "database": self.database}
        except Neo4jUnavailableError as exc:
            return {"connected": False, "uri": self.uri, "error": str(exc)}
        except Exception as exc:
            return {"connected": False, "uri": self.uri, "error": str(exc)}

    def run(
        self,
        query: str,
        params: Optional[Dict[str, Any]] = None,
    ) -> List[Dict[str, Any]]:
        """Execute a Cypher statement and return records as dictionaries."""
        try:
            with self.driver.session(database=self.database) as session:
                result = session.run(query, params or {})
                return [record.data() for record in result]
        except Neo4jUnavailableError:
            raise
        except Exception as exc:
            raise Neo4jUnavailableError(f"Neo4j query failed: {exc}") from exc

    # -- schema ----------------------------------------------------------
    def ensure_schema(self, force: bool = False) -> None:
        """Create constraints and (full-text) indexes once per connection."""
        if self._schema_ready and not force:
            return

        for statement in CONSTRAINTS + INDEXES + FULLTEXT_INDEXES:
            try:
                self.run(statement)
            except Neo4jUnavailableError:
                # Older servers may not support a specific statement; the
                # graph still works without that index.
                continue

        self._schema_ready = True

    # -- writes ----------------------------------------------------------
    def upsert_directories(self, directories: List[Dict[str, Any]]) -> None:
        self.run(
            """
            UNWIND $rows AS row
            MERGE (d:Directory {path: row.path})
            SET d.name = row.name,
                d.parent_path = row.parent_path,
                d.root = row.root,
                d.depth = row.depth,
                d.is_root = row.is_root,
                d.indexed_at = row.indexed_at
            """,
            {"rows": directories},
        )

        self.run(
            """
            UNWIND $rows AS row
            WITH row WHERE row.parent_path IS NOT NULL
            MATCH (parent:Directory {path: row.parent_path})
            MATCH (child:Directory {path: row.path})
            MERGE (parent)-[:CONTAINS]->(child)
            """,
            {"rows": directories},
        )

    def upsert_files(self, files: List[Dict[str, Any]]) -> None:
        self.run(
            """
            UNWIND $rows AS row
            MERGE (f:File {path: row.path})
            SET f.name = row.name,
                f.extension = row.extension,
                f.directory = row.directory,
                f.root = row.root,
                f.relative_path = row.relative_path,
                f.size_bytes = row.size_bytes,
                f.modified_at = row.modified_at,
                f.num_lines = row.num_lines,
                f.is_text = row.is_text,
                f.indexed_at = row.indexed_at
            WITH f, row
            MATCH (d:Directory {path: row.directory})
            MERGE (d)-[:CONTAINS]->(f)
            """,
            {"rows": files},
        )

    def replace_file_chunks(self, file_path: str, chunks: List[Dict[str, Any]]) -> None:
        """Delete previous chunks of a file and store the new ones."""
        self.run(
            """
            MATCH (c:Chunk {file_path: $file_path})
            DETACH DELETE c
            """,
            {"file_path": file_path},
        )

        if not chunks:
            return

        self.run(
            """
            MATCH (f:File {path: $file_path})
            UNWIND $rows AS row
            CREATE (c:Chunk {
                id: row.id,
                file_path: row.file_path,
                directory: row.directory,
                root: row.root,
                relative_path: row.relative_path,
                chunk_index: row.chunk_index,
                start_line: row.start_line,
                end_line: row.end_line,
                text: row.text
            })
            CREATE (c)-[:PART_OF]->(f)
            """,
            {"file_path": file_path, "rows": chunks},
        )

        self.run(
            """
            MATCH (c:Chunk {file_path: $file_path})
            WITH c ORDER BY c.chunk_index
            WITH collect(c) AS ordered
            UNWIND range(0, size(ordered) - 2) AS i
            WITH ordered[i] AS current, ordered[i + 1] AS next
            MERGE (current)-[:NEXT_CHUNK]->(next)
            """,
            {"file_path": file_path},
        )

    # -- reads -----------------------------------------------------------
    def list_roots(self) -> List[Dict[str, Any]]:
        return self.run(
            """
            MATCH (d:Directory {is_root: true})
            OPTIONAL MATCH (f:File {root: d.path})
            OPTIONAL MATCH (sub:Directory {root: d.path})
            RETURN d.path AS path,
                   d.indexed_at AS indexed_at,
                   count(DISTINCT f) AS files,
                   count(DISTINCT sub) AS directories
            ORDER BY path
            """
        )

    def graph_stats(self) -> Dict[str, Any]:
        rows = self.run(
            """
            OPTIONAL MATCH (d:Directory)
            WITH count(d) AS directories
            OPTIONAL MATCH (f:File)
            WITH directories, count(f) AS files
            OPTIONAL MATCH (c:Chunk)
            RETURN directories, files, count(c) AS chunks
            """
        )
        return rows[0] if rows else {"directories": 0, "files": 0, "chunks": 0}

    def delete_root(self, root_path: str) -> Dict[str, Any]:
        rows = self.run(
            """
            MATCH (c:Chunk {root: $root})
            DETACH DELETE c
            RETURN count(c) AS deleted_chunks
            """,
            {"root": root_path},
        )
        deleted_chunks = rows[0]["deleted_chunks"] if rows else 0

        rows = self.run(
            """
            MATCH (f:File {root: $root})
            DETACH DELETE f
            RETURN count(f) AS deleted_files
            """,
            {"root": root_path},
        )
        deleted_files = rows[0]["deleted_files"] if rows else 0

        rows = self.run(
            """
            MATCH (d:Directory {root: $root})
            DETACH DELETE d
            RETURN count(d) AS deleted_directories
            """,
            {"root": root_path},
        )
        deleted_directories = rows[0]["deleted_directories"] if rows else 0

        return {
            "root": root_path,
            "deleted_chunks": deleted_chunks,
            "deleted_files": deleted_files,
            "deleted_directories": deleted_directories,
        }

    def clear_graph(self) -> Dict[str, Any]:
        self.run("MATCH (n) WHERE n:Chunk OR n:File OR n:Directory DETACH DELETE n")
        return {"status": "success", "message": "Knowledge graph cleared."}

    # -- search ----------------------------------------------------------
    def search_chunks(
        self,
        lucene_query: str,
        limit: int,
        roots: Optional[List[str]] = None,
    ) -> List[Dict[str, Any]]:
        return self.run(
            """
            CALL db.index.fulltext.queryNodes('kg_chunk_text', $q, {limit: $limit})
            YIELD node, score
            WITH node, score
            WHERE $roots IS NULL OR node.root IN $roots
            MATCH (node)-[:PART_OF]->(f:File)
            RETURN f.path AS file_path,
                   f.name AS file_name,
                   f.directory AS directory,
                   f.root AS root,
                   f.relative_path AS relative_path,
                   f.extension AS extension,
                   f.size_bytes AS size_bytes,
                   f.modified_at AS modified_at,
                   node.chunk_index AS chunk_index,
                   node.start_line AS start_line,
                   node.end_line AS end_line,
                   node.text AS text,
                   score AS score
            ORDER BY score DESC
            """,
            {"q": lucene_query, "limit": limit, "roots": roots},
        )

    def search_files(
        self,
        lucene_query: str,
        limit: int,
        roots: Optional[List[str]] = None,
    ) -> List[Dict[str, Any]]:
        return self.run(
            """
            CALL db.index.fulltext.queryNodes('kg_file_search', $q, {limit: $limit})
            YIELD node, score
            WITH node, score
            WHERE $roots IS NULL OR node.root IN $roots
            RETURN node.path AS file_path,
                   node.name AS file_name,
                   node.directory AS directory,
                   node.root AS root,
                   node.relative_path AS relative_path,
                   node.extension AS extension,
                   node.size_bytes AS size_bytes,
                   node.modified_at AS modified_at,
                   score AS score
            ORDER BY score DESC
            """,
            {"q": lucene_query, "limit": limit, "roots": roots},
        )

    def search_directories(
        self,
        lucene_query: str,
        limit: int,
        roots: Optional[List[str]] = None,
    ) -> List[Dict[str, Any]]:
        return self.run(
            """
            CALL db.index.fulltext.queryNodes('kg_directory_search', $q, {limit: $limit})
            YIELD node, score
            WITH node, score
            WHERE $roots IS NULL OR node.root IN $roots
            RETURN node.path AS path,
                   node.name AS name,
                   node.root AS root,
                   score AS score
            ORDER BY score DESC
            """,
            {"q": lucene_query, "limit": limit, "roots": roots},
        )

    def chunks_in_directories(
        self,
        directory_paths: List[str],
        limit: int,
    ) -> List[Dict[str, Any]]:
        """Return the leading chunks of files that live under given directories."""
        return self.run(
            """
            UNWIND $directories AS dir
            MATCH (f:File)
            WHERE f.directory = dir OR f.directory STARTS WITH dir + '/'
                  OR f.directory STARTS WITH dir + '\\\\'
            MATCH (c:Chunk)-[:PART_OF]->(f)
            WITH f, c ORDER BY f.path, c.chunk_index
            RETURN f.path AS file_path,
                   f.name AS file_name,
                   f.directory AS directory,
                   f.root AS root,
                   f.relative_path AS relative_path,
                   f.extension AS extension,
                   f.size_bytes AS size_bytes,
                   f.modified_at AS modified_at,
                   c.chunk_index AS chunk_index,
                   c.start_line AS start_line,
                   c.end_line AS end_line,
                   c.text AS text
            LIMIT $limit
            """,
            {"directories": directory_paths, "limit": limit},
        )

    def chunks_for_files(
        self,
        file_paths: List[str],
        limit_per_file: int,
    ) -> List[Dict[str, Any]]:
        return self.run(
            """
            UNWIND $file_paths AS fp
            MATCH (c:Chunk)-[:PART_OF]->(f:File {path: fp})
            WITH f, c ORDER BY c.chunk_index
            WITH f, collect(c)[0..$limit_per_file] AS chunks
            UNWIND chunks AS c
            RETURN f.path AS file_path,
                   f.name AS file_name,
                   f.directory AS directory,
                   f.root AS root,
                   f.relative_path AS relative_path,
                   f.extension AS extension,
                   f.size_bytes AS size_bytes,
                   f.modified_at AS modified_at,
                   c.chunk_index AS chunk_index,
                   c.start_line AS start_line,
                   c.end_line AS end_line,
                   c.text AS text
            """,
            {"file_paths": file_paths, "limit_per_file": limit_per_file},
        )

    def directory_tree(self, root_path: str, max_items: int = 200) -> List[Dict[str, Any]]:
        return self.run(
            """
            MATCH (d:Directory {root: $root})
            OPTIONAL MATCH (d)-[:CONTAINS]->(f:File)
            RETURN d.path AS directory,
                   d.depth AS depth,
                   count(f) AS files
            ORDER BY directory
            LIMIT $max_items
            """,
            {"root": root_path, "max_items": max_items},
        )


_store_lock = threading.Lock()
_store: Optional[Neo4jStore] = None


def get_store(**kwargs: Any) -> Neo4jStore:
    """Return the process-wide store, creating it on first use."""
    global _store
    with _store_lock:
        if _store is None:
            _store = Neo4jStore(**kwargs)
        return _store


def reset_store() -> None:
    """Close and drop the cached store (used when settings change)."""
    global _store
    with _store_lock:
        if _store is not None:
            _store.close()
        _store = None
