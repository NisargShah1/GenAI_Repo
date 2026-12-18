import csv
import hashlib
import json
import random
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from sqlalchemy.orm import Session

from app.config import settings
from app.db.models import DatasetSnapshot, DatasetSnapshotItem, EmailMessage, FeedbackRecord
from app.services.operations import strip_signature

_SECRET_RE = re.compile(r"(ya29\.[A-Za-z0-9\-_]+|1//[A-Za-z0-9\-_]+|Bearer\s+[A-Za-z0-9\-_.]+|password\s*[:=]\s*\S+)", re.IGNORECASE)


def _mask_sensitive(text: str) -> str:
    return _SECRET_RE.sub("[REDACTED]", text or "")


def _sender_domain(sender: str | None) -> str:
    if not sender or "@" not in sender:
        return ""
    part = sender.split("@")[-1].strip().rstrip(">")
    return part.lower()


def dataset_summary(db: Session) -> dict:
    total_emails = db.query(EmailMessage).count()
    all_fb = db.query(FeedbackRecord).all()
    approved = [f for f in all_fb if f.review_status == "APPROVED" and f.eligible_for_training]
    accepted = [f for f in approved if f.source == "ACCEPTED"]
    corrected = [f for f in approved if f.source == "CORRECTED"]
    uncertain = [f for f in all_fb if f.review_status == "UNCERTAIN"]
    excluded = [f for f in all_fb if not f.eligible_for_training]

    cat_counts = Counter()
    pri_counts = Counter()
    for f in approved:
        tgt = f.corrected_json or {}
        if tgt.get("category"):
            cat_counts[str(tgt["category"])] += 1
        if tgt.get("priority") is not None:
            pri_counts[str(tgt["priority"])] += 1

    return {
        "total_emails": total_emails,
        "reviewed_examples": len(all_fb),
        "approved_examples": len(approved),
        "accepted_predictions": len(accepted),
        "corrected_predictions": len(corrected),
        "uncertain_examples": len(uncertain),
        "excluded_examples": len(excluded),
        "category_distribution": dict(cat_counts),
        "priority_distribution": dict(pri_counts),
    }


def list_dataset_examples(
    db: Session,
    category: str | None = None,
    review_status: str | None = None,
    source: str | None = None,
) -> list[dict]:
    rows = db.query(FeedbackRecord).order_by(FeedbackRecord.id.desc()).all()
    out = []
    for fb in rows:
        if review_status and fb.review_status != review_status:
            continue
        if source and fb.source != source:
            continue
        tgt = fb.corrected_json or {}
        if category and str(tgt.get("category", "")).lower() != category.lower():
            continue
        em = db.query(EmailMessage).filter_by(id=fb.email_id).first()
        out.append({
            "feedback_id": fb.id,
            "email_id": fb.email_id,
            "subject": em.subject if em else None,
            "sender_domain": _sender_domain(em.sender if em else None),
            "source": fb.source,
            "review_status": fb.review_status,
            "eligible_for_training": fb.eligible_for_training,
            "target": tgt,
            "created_at": fb.created_at.isoformat() if fb.created_at else None,
        })
    return out


def _canonical_example(fb: FeedbackRecord, em: EmailMessage) -> dict:
    clean_body = _mask_sensitive(strip_signature(em.body))[:1500]
    clean_subject = _mask_sensitive(re.sub(r"\s+", " ", (em.subject or "")).strip())
    thread_hash = hashlib.sha256((em.gmail_thread_id or str(em.id)).encode()).hexdigest()[:16]
    return {
        "schema_version": "1.0",
        "example_id": f"feedback-{fb.id}",
        "email_id": em.id,
        "thread_group_id": thread_hash,
        "input": {
            "subject": clean_subject,
            "sender_domain": _sender_domain(em.sender),
            "body_text": clean_body,
        },
        "target": fb.corrected_json or {},
        "provenance": {
            "feedback_source": fb.source,
            "review_status": fb.review_status,
            "prediction_id": fb.prediction_id,
        },
    }


def create_immutable_snapshot(db: Session, name: str, filters: dict | None = None) -> DatasetSnapshot:
    """Create an immutable, thread-split dataset snapshot from APPROVED feedback."""
    approved = (
        db.query(FeedbackRecord)
        .filter_by(review_status="APPROVED", eligible_for_training=True)
        .order_by(FeedbackRecord.id.asc())
        .all()
    )

    examples = []
    seen_hashes = set()
    exclusions = []

    for fb in approved:
        em = db.query(EmailMessage).filter_by(id=fb.email_id).first()
        if not em:
            exclusions.append({"feedback_id": fb.id, "reason": "missing_email"})
            continue
        tgt = fb.corrected_json or {}
        if not tgt.get("category"):
            exclusions.append({"feedback_id": fb.id, "reason": "missing_category"})
            continue
        ex = _canonical_example(fb, em)
        dedup_key = hashlib.sha256(f"{ex['input']['subject']}|{ex['input']['body_text']}".encode()).hexdigest()
        if settings.training_deduplicate and dedup_key in seen_hashes:
            exclusions.append({"feedback_id": fb.id, "reason": "duplicate_content"})
            continue
        seen_hashes.add(dedup_key)
        examples.append((fb, ex, dedup_key))

    # Thread-level grouping to prevent conversation leakage across splits
    groups: dict[str, list] = {}
    for item in examples:
        tid = item[1]["thread_group_id"]
        groups.setdefault(tid, []).append(item)

    group_keys = sorted(groups.keys())
    rng = random.Random(settings.training_random_seed)
    rng.shuffle(group_keys)

    n_groups = len(group_keys)
    n_test = max(1, int(round(n_groups * settings.training_test_size))) if n_groups >= 3 else 0
    n_val = max(1, int(round(n_groups * settings.training_validation_size))) if n_groups >= 5 else 0

    test_keys = set(group_keys[:n_test])
    val_keys = set(group_keys[n_test : n_test + n_val])

    partitions = {"train": [], "val": [], "test": []}
    for gk, grp_items in groups.items():
        part = "test" if gk in test_keys else ("val" if gk in val_keys else "train")
        for fb, ex, item_hash in grp_items:
            partitions[part].append((fb, ex, item_hash))

    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    snap_dir = Path(settings.training_data_dir) / "snapshots" / f"snap_{ts}"
    snap_dir.mkdir(parents=True, exist_ok=True)

    hasher = hashlib.sha256()
    for part_name, part_items in partitions.items():
        pfile = snap_dir / f"{part_name}.jsonl"
        with pfile.open("w", encoding="utf-8") as f:
            for _, ex, _ in part_items:
                line = json.dumps(ex, ensure_ascii=False)
                hasher.update(line.encode("utf-8"))
                f.write(line + "\n")

    content_hash = hasher.hexdigest()
    manifest = {
        "schema_version": "1.0",
        "name": name,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "random_seed": settings.training_random_seed,
        "group_by_thread": settings.training_group_by_thread,
        "counts": {k: len(v) for k, v in partitions.items()},
        "total_included": sum(len(v) for v in partitions.values()),
        "exclusions": exclusions,
        "content_hash": content_hash,
    }
    (snap_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    snap = DatasetSnapshot(
        name=name,
        schema_version="1.0",
        filter_json=filters or {},
        manifest_json=manifest,
        content_hash=content_hash,
        artifact_directory=str(snap_dir),
        status="CREATED",
    )
    db.add(snap)
    db.commit()

    for part_name, part_items in partitions.items():
        for fb, _, item_hash in part_items:
            db.add(DatasetSnapshotItem(
                snapshot_id=snap.id,
                feedback_id=fb.id,
                partition=part_name,
                item_hash=item_hash,
            ))
    db.commit()
    return snap


def export_snapshot(snapshot: DatasetSnapshot, fmt: str = "jsonl") -> dict:
    snap_dir = Path(snapshot.artifact_directory)
    export_dir = Path(settings.training_export_dir) / f"snapshot_{snapshot.id}"
    export_dir.mkdir(parents=True, exist_ok=True)

    exported_files = []
    for part in ("train", "val", "test"):
        src = snap_dir / f"{part}.jsonl"
        if not src.exists():
            continue
        if fmt == "csv":
            dst = export_dir / f"{part}.csv"
            rows = [json.loads(line) for line in src.read_text(encoding="utf-8").splitlines() if line.strip()]
            with dst.open("w", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)
                writer.writerow(["example_id", "email_id", "thread_group_id", "subject", "sender_domain", "body_text", "category", "priority"])
                for r in rows:
                    writer.writerow([
                        r["example_id"],
                        r["email_id"],
                        r["thread_group_id"],
                        r["input"]["subject"],
                        r["input"]["sender_domain"],
                        r["input"]["body_text"],
                        r["target"].get("category", ""),
                        r["target"].get("priority", ""),
                    ])
            exported_files.append(str(dst))
        else:
            dst = export_dir / f"{part}.jsonl"
            dst.write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
            exported_files.append(str(dst))

    manifest = {
        "snapshot_id": snapshot.id,
        "format": fmt,
        "content_hash": snapshot.content_hash,
        "files": exported_files,
        "exported_at": datetime.now(timezone.utc).isoformat(),
    }
    (export_dir / "export_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest
