"""Phase 5: Compare baseline and candidate models against promotion gates."""

import argparse
import json
from pathlib import Path
from typing import Any


def compare_reports(baseline: dict[str, Any], candidate: dict[str, Any]) -> dict[str, Any]:
    """Compare candidate metrics against baseline and evaluate promotion gates."""
    acc_delta = round(candidate.get("accuracy", 0.0) - baseline.get("accuracy", 0.0), 4)
    f1_delta = round(candidate.get("macro_f1", 0.0) - baseline.get("macro_f1", 0.0), 4)
    crit_delta = round(candidate.get("critical_recall", 0.0) - baseline.get("critical_recall", 0.0), 4)

    gates = {
        "macro_f1_non_regressing": f1_delta >= 0.0,
        "critical_recall_non_regressing": crit_delta >= 0.0,
        "has_evaluated_examples": candidate.get("count", 0) > 0,
    }
    return {
        "baseline": baseline,
        "candidate": candidate,
        "deltas": {
            "accuracy": acc_delta,
            "macro_f1": f1_delta,
            "critical_recall": crit_delta,
        },
        "gates": gates,
        "promotion_recommended": all(gates.values()),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Compare baseline and candidate evaluation reports.")
    parser.add_argument("--baseline", required=True)
    parser.add_argument("--candidate", required=True)
    parser.add_argument("--output", default=None)
    args = parser.parse_args()

    base = json.loads(Path(args.baseline).read_text(encoding="utf-8"))
    cand = json.loads(Path(args.candidate).read_text(encoding="utf-8"))
    result = compare_reports(base, cand)
    rendered = json.dumps(result, indent=2)
    if args.output:
        Path(args.output).write_text(rendered, encoding="utf-8")
    else:
        print(rendered)


if __name__ == "__main__":
    main()
