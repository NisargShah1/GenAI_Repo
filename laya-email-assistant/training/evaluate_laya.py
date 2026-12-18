"""Phase 5: Evaluate Laya predictions (accuracy, macro F1, critical recall, ECE, Brier)."""

import argparse
import json
from collections import Counter
from pathlib import Path
from typing import Any


def compute_metrics(records: list[dict[str, Any]], critical_label: str = "CRITICAL") -> dict[str, Any]:
    """Compute classification and calibration metrics from prediction records."""
    if not records:
        return {"count": 0, "accuracy": 0.0, "macro_f1": 0.0, "critical_recall": 0.0, "ece": 0.0, "brier_score": 0.0}

    labels = sorted({str(r["y_true"]) for r in records} | {str(r["y_pred"]) for r in records})
    correct = sum(1 for r in records if r["y_true"] == r["y_pred"])
    accuracy = correct / len(records)

    per_class: dict[str, dict[str, float]] = {}
    f1s: list[float] = []
    for lbl in labels:
        tp = sum(1 for r in records if r["y_true"] == lbl and r["y_pred"] == lbl)
        fp = sum(1 for r in records if r["y_true"] != lbl and r["y_pred"] == lbl)
        fn = sum(1 for r in records if r["y_true"] == lbl and r["y_pred"] != lbl)
        prec = tp / (tp + fp) if (tp + fp) > 0 else 0.0
        rec = tp / (tp + fn) if (tp + fn) > 0 else 0.0
        f1 = (2 * prec * rec / (prec + rec)) if (prec + rec) > 0 else 0.0
        per_class[lbl] = {"precision": round(prec, 4), "recall": round(rec, 4), "f1": round(f1, 4)}
        f1s.append(f1)

    macro_f1 = sum(f1s) / len(f1s) if f1s else 0.0
    critical_recall = per_class.get(critical_label, {}).get("recall", 0.0)

    # Calibration: Brier score and 5-bin ECE on top-class confidence
    brier_sum = 0.0
    bins: dict[int, list[tuple[float, int]]] = {i: [] for i in range(5)}
    for r in records:
        conf = float(r.get("confidence", 0.5))
        is_correct = 1 if r["y_true"] == r["y_pred"] else 0
        brier_sum += (conf - is_correct) ** 2
        bin_idx = min(4, max(0, int(conf * 5)))
        bins[bin_idx].append((conf, is_correct))

    ece = 0.0
    for items in bins.values():
        if items:
            avg_conf = sum(c for c, _ in items) / len(items)
            avg_acc = sum(a for _, a in items) / len(items)
            ece += (len(items) / len(records)) * abs(avg_conf - avg_acc)

    confusion = Counter((str(r["y_true"]), str(r["y_pred"])) for r in records)
    return {
        "count": len(records),
        "accuracy": round(accuracy, 4),
        "macro_f1": round(macro_f1, 4),
        "critical_recall": round(critical_recall, 4),
        "ece": round(ece, 4),
        "brier_score": round(brier_sum / len(records), 4),
        "per_class": per_class,
        "confusion_matrix": {f"{t}->{p}": c for (t, p), c in confusion.items()},
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate Laya prediction JSONL.")
    parser.add_argument("--predictions", required=True, help="Path to predictions JSONL.")
    parser.add_argument("--output", default=None, help="Optional output JSON report path.")
    args = parser.parse_args()

    records = [
        json.loads(line)
        for line in Path(args.predictions).read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    report = compute_metrics(records)
    rendered = json.dumps(report, indent=2)
    if args.output:
        Path(args.output).write_text(rendered, encoding="utf-8")
    else:
        print(rendered)


if __name__ == "__main__":
    main()
