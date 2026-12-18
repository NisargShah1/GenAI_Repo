"""Phase 3: Build thread-grouped train/validation/test CSV datasets."""

import argparse
import csv
import hashlib
import json
from pathlib import Path
from typing import Any


def _assign_split(thread_id: str, val_ratio: float = 0.15, test_ratio: float = 0.15) -> str:
    """Deterministically assign a thread_id to train, validation, or test."""
    digest = hashlib.sha256(thread_id.encode("utf-8")).hexdigest()
    bucket = int(digest[:8], 16) / 0xFFFFFFFF
    if bucket < test_ratio:
        return "test"
    if bucket < test_ratio + val_ratio:
        return "validation"
    return "train"


def build_task_datasets(
    snapshot_dir: str | Path,
    datasets_root: str | Path,
    task: str = "priority",
    val_ratio: float = 0.15,
    test_ratio: float = 0.15,
) -> dict[str, int]:
    """Build thread-grouped train/validation/test CSVs for a given task."""
    snap_path = Path(snapshot_dir)
    records_path = snap_path / "records.jsonl"
    if not records_path.exists():
        raise FileNotFoundError(f"Missing records.jsonl in {snap_path}")

    out_dir = Path(datasets_root) / snap_path.name / task
    out_dir.mkdir(parents=True, exist_ok=True)

    splits: dict[str, list[dict[str, Any]]] = {"train": [], "validation": [], "test": []}
    with records_path.open("r", encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            rec = json.loads(line)
            if (rec.get("task") or "priority").lower() != task.lower():
                continue
            thread_id = str(rec.get("thread_id") or rec.get("message_id") or "")
            split = _assign_split(thread_id, val_ratio=val_ratio, test_ratio=test_ratio)
            splits[split].append(rec)

    fieldnames = ["feedback_id", "message_id", "thread_id", "subject", "body", "label"]
    counts: dict[str, int] = {}
    for split_name, rows in splits.items():
        csv_path = out_dir / f"{split_name}.csv"
        with csv_path.open("w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            for r in rows:
                writer.writerow(
                    {
                        "feedback_id": r.get("feedback_id", ""),
                        "message_id": r.get("message_id", ""),
                        "thread_id": r.get("thread_id", ""),
                        "subject": r.get("subject", ""),
                        "body": r.get("body", ""),
                        "label": r.get("corrected_label", ""),
                    }
                )
        counts[split_name] = len(rows)

    return counts


def main() -> None:
    parser = argparse.ArgumentParser(description="Build thread-grouped task datasets.")
    parser.add_argument("--snapshot-dir", required=True, help="Path to snapshot directory.")
    parser.add_argument("--datasets-root", default="./data/training/datasets", help="Datasets root directory.")
    parser.add_argument("--task", default="priority", help="Task name (priority, category, etc.).")
    args = parser.parse_args()

    counts = build_task_datasets(args.snapshot_dir, args.datasets_root, task=args.task)
    print(json.dumps({"task": args.task, "counts": counts}, indent=2))


if __name__ == "__main__":
    main()
