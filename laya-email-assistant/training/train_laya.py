"""Phase 4: CPU-safe Laya training entrypoint."""

import argparse
import csv
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _load_training_rows(train_csv: Path) -> tuple[list[str], list[int], dict[str, int]]:
    """Load subject/body texts and integer-encoded labels from train.csv."""
    with train_csv.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        rows = list(reader)

    if not rows:
        raise ValueError(f"No training rows found in {train_csv}")

    labels = sorted({(r.get("label") or "").strip() for r in rows if (r.get("label") or "").strip()})
    if not labels:
        raise ValueError(f"No valid 'label' values found in {train_csv}")

    label2id = {label: idx for idx, label in enumerate(labels)}
    texts: list[str] = []
    targets: list[int] = []
    for row in rows:
        label = (row.get("label") or "").strip()
        if not label:
            continue
        subject = (row.get("subject") or "").strip()
        body = (row.get("body") or "").strip()
        text = f"Subject: {subject}\n\n{body}".strip() if subject else body
        texts.append(text)
        targets.append(label2id[label])

    return texts, targets, label2id


def run_training(
    model_dir: str | Path,
    dataset_dir: str | Path,
    output_dir: str | Path,
    num_threads: int = 4,
    epochs: int = 1,
    batch_size: int = 4,
    learning_rate: float = 5e-5,
    max_length: int = 512,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Run or validate a CPU-only Laya fine-tuning experiment."""
    model_path = Path(model_dir)
    data_path = Path(dataset_dir)
    out_path = Path(output_dir)
    out_path.mkdir(parents=True, exist_ok=True)

    train_csv = data_path / "train.csv"
    if not train_csv.exists():
        raise FileNotFoundError(f"Missing train.csv in {data_path}")

    if not dry_run and not model_path.exists():
        raise FileNotFoundError(
            f"Original Laya checkpoint not found at {model_path}. "
            "Complete Phase 0/1 (download & inspect convaiinnovations/laya) before training."
        )

    metadata: dict[str, Any] = {
        "started_at": datetime.now(timezone.utc).isoformat(),
        "model_dir": str(model_path),
        "dataset_dir": str(data_path),
        "output_dir": str(out_path),
        "device": "cpu",
        "num_threads": num_threads,
        "epochs": epochs,
        "batch_size": batch_size,
        "learning_rate": learning_rate,
        "max_length": max_length,
        "dry_run": dry_run,
    }

    if dry_run:
        metadata["status"] = "dry_run_validated"
        (out_path / "training_run.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
        return metadata

    try:
        import torch
        from transformers import AutoModelForSequenceClassification, AutoTokenizer
    except ImportError as exc:
        raise RuntimeError(
            "PyTorch and Hugging Face Transformers are required for training. "
            "Install them (e.g. `pip install torch transformers`) or pass --dry-run."
        ) from exc

    texts, targets, label2id = _load_training_rows(train_csv)
    id2label = {idx: label for label, idx in label2id.items()}

    torch.set_num_threads(num_threads)
    device = torch.device("cpu")

    tokenizer = AutoTokenizer.from_pretrained(str(model_path))
    if tokenizer.pad_token is None and tokenizer.eos_token is not None:
        tokenizer.pad_token = tokenizer.eos_token

    model = AutoModelForSequenceClassification.from_pretrained(
        str(model_path),
        num_labels=len(label2id),
        id2label=id2label,
        label2id=label2id,
        ignore_mismatched_sizes=True,
    )
    model.to(device)
    model.train()

    optimizer = torch.optim.AdamW(model.parameters(), lr=learning_rate)
    final_loss = 0.0

    for _epoch in range(epochs):
        epoch_loss = 0.0
        steps = 0
        for start in range(0, len(texts), batch_size):
            batch_texts = texts[start : start + batch_size]
            batch_targets = torch.tensor(targets[start : start + batch_size], dtype=torch.long, device=device)
            encoded = tokenizer(
                batch_texts,
                padding=True,
                truncation=True,
                max_length=max_length,
                return_tensors="pt",
            )
            encoded = {k: v.to(device) for k, v in encoded.items()}

            optimizer.zero_grad()
            outputs = model(**encoded, labels=batch_targets)
            loss = outputs.loss
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), max_norm=1.0)
            optimizer.step()

            epoch_loss += float(loss.item())
            steps += 1

        final_loss = epoch_loss / max(steps, 1)

    model.save_pretrained(str(out_path))
    tokenizer.save_pretrained(str(out_path))

    metadata.update(
        {
            "completed_at": datetime.now(timezone.utc).isoformat(),
            "num_samples": len(texts),
            "num_labels": len(label2id),
            "label2id": label2id,
            "final_loss": round(final_loss, 6),
            "status": "completed",
        }
    )
    (out_path / "training_run.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    return metadata


def main() -> None:
    parser = argparse.ArgumentParser(description="Run CPU-safe Laya fine-tuning.")
    parser.add_argument("--model-dir", default="./models/laya-base")
    parser.add_argument("--dataset-dir", required=True)
    parser.add_argument("--output-dir", default="./models/candidates/laya-priority-v1")
    parser.add_argument("--num-threads", type=int, default=4)
    parser.add_argument("--epochs", type=int, default=1)
    parser.add_argument("--batch-size", type=int, default=4)
    parser.add_argument("--learning-rate", type=float, default=5e-5)
    parser.add_argument("--max-length", type=int, default=512)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    result = run_training(
        model_dir=args.model_dir,
        dataset_dir=args.dataset_dir,
        output_dir=args.output_dir,
        num_threads=args.num_threads,
        epochs=args.epochs,
        batch_size=args.batch_size,
        learning_rate=args.learning_rate,
        max_length=args.max_length,
        dry_run=args.dry_run,
    )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
