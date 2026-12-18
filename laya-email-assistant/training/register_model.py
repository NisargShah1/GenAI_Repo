"""Register a trained Laya candidate model in models/registry.json."""

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def register_model(
    registry_path: str | Path,
    model_id: str,
    checkpoint_path: str,
    snapshot_id: str,
    metrics: dict[str, Any] | None = None,
    provider: str = "native",
) -> dict[str, Any]:
    """Add or update a model entry in registry.json."""
    reg_file = Path(registry_path)
    reg_file.parent.mkdir(parents=True, exist_ok=True)
    if reg_file.exists():
        registry = json.loads(reg_file.read_text(encoding="utf-8"))
    else:
        registry = {"active_model_id": None, "previous_model_id": None, "models": {}}

    entry = {
        "model_id": model_id,
        "checkpoint_path": checkpoint_path,
        "snapshot_id": snapshot_id,
        "provider": provider,
        "metrics": metrics or {},
        "registered_at": datetime.now(timezone.utc).isoformat(),
        "status": "registered",
    }
    registry["models"][model_id] = entry
    reg_file.write_text(json.dumps(registry, indent=2), encoding="utf-8")
    return entry


def main() -> None:
    parser = argparse.ArgumentParser(description="Register a Laya candidate model.")
    parser.add_argument("--registry", default="./models/registry.json")
    parser.add_argument("--model-id", required=True)
    parser.add_argument("--checkpoint-path", required=True)
    parser.add_argument("--snapshot-id", required=True)
    parser.add_argument("--provider", default="native")
    args = parser.parse_args()

    entry = register_model(args.registry, args.model_id, args.checkpoint_path, args.snapshot_id, provider=args.provider)
    print(json.dumps(entry, indent=2))


if __name__ == "__main__":
    main()
