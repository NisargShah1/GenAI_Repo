"""Phase 2: Export immutable training snapshots from SQLite feedback."""

import argparse
import hashlib
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

EXPORTER_VERSION = "1.0.0"
PREPROCESSOR_VERSION = "1.0.0"
SCHEMA_VERSION = "1.0"
LABEL_POLICY_VERSION = "1.0"


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def export_snapshot(
    db_path: str | Path,
    snapshots_dir: str | Path,
    snapshot_id: str | None = None,
    confirmed_only: bool = True,
) -> Path:
    """Export eligible feedback records into an immutable snapshot directory."""
    now = datetime.now(timezone.utc)
    snap_id = snapshot_id or f"snapshot_{now.strftime('%Y-%m-%d_%H%M%S')}"
    snap_dir = Path(snapshots_dir) / snap_id
    if snap_dir.exists():
        raise FileExistsError(f"Snapshot directory already exists (immutable): {snap_dir}")

    snap_dir.mkdir(parents=True, exist_ok=False)

    db_file = Path(db_path)
    if not db_file.exists():
        raise FileNotFoundError(
            f"SQLite database not found at {db_file}. "
            "Run the app or sync first to initialize the database."
        )

    records: list[dict[str, Any]] = []
    conn = sqlite3.connect(str(db_file))
    conn.row_factory = sqlite3.Row
    try:
        tables = {
            r[0]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        missing = {"feedback", "email_messages"} - tables
        if missing:
            raise RuntimeError(
                f"Database {db_file} is missing required table(s): {', '.join(sorted(missing))}. "
                "Initialize the database first (e.g. `python -c \"from app.db.database import init_db; init_db()\"`)."
            )

        query = """
            SELECT
                f.id AS feedback_id,
                f.message_id,
                e.thread_id,
                e.subject,
                e.body_text,
                f.task,
                f.predicted_label,
                f.corrected_label,
                f.approved,
                f.created_at
            FROM feedback f
            LEFT JOIN email_messages e ON e.message_id = f.message_id
        """
        if confirmed_only:
            query += " WHERE f.approved = 1"
        rows = conn.execute(query).fetchall()
        for row in rows:
            records.append(
                {
                    "feedback_id": row["feedback_id"],
                    "message_id": row["message_id"],
                    "thread_id": row["thread_id"] or row["message_id"],
                    "subject": row["subject"] or "",
                    "body": row["body_text"] or "",
                    "task": row["task"] or "priority",
                    "predicted_label": row["predicted_label"],
                    "corrected_label": row["corrected_label"],
                    "confirmed": bool(row["approved"]),
                    "feedback_timestamp": row["created_at"],
                    "snapshot_id": snap_id,
                    "preprocessor_version": PREPROCESSOR_VERSION,
                }
            )
    finally:
        conn.close()

    records_path = snap_dir / "records.jsonl"
    with records_path.open("w", encoding="utf-8") as f:
        for rec in records:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    manifest = {
        "snapshot_id": snap_id,
        "created_at": now.isoformat(),
        "source": "sqlite_feedback",
        "record_count": len(records),
        "confirmed_record_count": sum(1 for r in records if r["confirmed"]),
        "schema_version": SCHEMA_VERSION,
        "exporter_version": EXPORTER_VERSION,
        "text_preprocessor_version": PREPROCESSOR_VERSION,
        "split_strategy": "thread_grouped",
        "label_policy_version": LABEL_POLICY_VERSION,
    }
    manifest_path = snap_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    checksums = {
        "records.jsonl": _sha256_file(records_path),
        "manifest.json": _sha256_file(manifest_path),
    }
    (snap_dir / "checksums.sha256").write_text(
        "\n".join(f"{digest}  {name}" for name, digest in checksums.items()) + "\n",
        encoding="utf-8",
    )
    return snap_dir


def main() -> None:
    parser = argparse.ArgumentParser(description="Export immutable feedback snapshot.")
    parser.add_argument("--db", default="./data/email_assistant.db", help="Path to SQLite database.")
    parser.add_argument("--out-dir", default="./data/training/snapshots", help="Snapshots root directory.")
    parser.add_argument("--snapshot-id", default=None, help="Optional explicit snapshot ID.")
    parser.add_argument("--include-unconfirmed", action="store_true", help="Include unconfirmed feedback.")
    args = parser.parse_args()

    snap_dir = export_snapshot(
        db_path=args.db,
        snapshots_dir=args.out_dir,
        snapshot_id=args.snapshot_id,
        confirmed_only=not args.include_unconfirmed,
    )
    print(f"Exported snapshot to {snap_dir}")


if __name__ == "__main__":
    main()
