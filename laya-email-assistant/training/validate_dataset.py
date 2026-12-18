"""Phase 2: Validate snapshot records for schema, labels, and duplicates."""

import argparse
import json
from collections import Counter
from pathlib import Path
from typing import Any

ALLOWED_LABELS: dict[str, set[str]] = {
    "priority": {"CRITICAL", "HIGH", "MEDIUM", "LOW"},
    "category": {"ACTION_REQUIRED", "INFORMATIONAL", "MEETING", "REPORT"},
    "action_required": {"YES", "NO"},
    "reminder_required": {"YES", "NO"},
}


def validate_snapshot(snapshot_dir: str | Path) -> dict[str, Any]:
    """Validate records.jsonl in a snapshot directory and write validation_report.json."""
    snap_path = Path(snapshot_dir)
    records_path = snap_path / "records.jsonl"
    if not records_path.exists():
        raise FileNotFoundError(f"Missing records.jsonl in {snap_path}")

    errors: list[str] = []
    seen_keys: set[tuple[str, str]] = set()
    duplicates = 0
    label_counts: Counter[str] = Counter()
    total = 0

    with records_path.open("r", encoding="utf-8") as f:
        for idx, line in enumerate(f, start=1):
            if not line.strip():
                continue
            total += 1
            rec = json.loads(line)
            task = (rec.get("task") or "priority").lower()
            label = rec.get("corrected_label")
            if not label:
                errors.append(f"Line {idx}: missing corrected_label")
                continue
            allowed = ALLOWED_LABELS.get(task)
            if allowed is not None and label not in allowed:
                errors.append(f"Line {idx}: unknown label {label!r} for task {task!r}")
            else:
                label_counts[f"{task}:{label}"] += 1

            dedup_key = (str(rec.get("message_id") or ""), task)
            if dedup_key in seen_keys:
                duplicates += 1
            seen_keys.add(dedup_key)

    report = {
        "snapshot_dir": str(snap_path),
        "total_records": total,
        "duplicate_count": duplicates,
        "error_count": len(errors),
        "errors": errors[:50],
        "label_distribution": dict(label_counts),
        "valid": len(errors) == 0,
    }
    (snap_path / "validation_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Validate an exported snapshot.")
    parser.add_argument("--snapshot-dir", required=True, help="Path to snapshot directory.")
    args = parser.parse_args()

    report = validate_snapshot(args.snapshot_dir)
    print(json.dumps(report, indent=2))
    if not report["valid"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
