"""Promote or roll back a registered Laya model in models/registry.json."""

import argparse
import json
from pathlib import Path
from typing import Any


def promote_model(registry_path: str | Path, model_id: str) -> dict[str, Any]:
    """Promote a registered model to active_model_id, preserving previous_model_id for rollback."""
    reg_file = Path(registry_path)
    registry = json.loads(reg_file.read_text(encoding="utf-8"))
    if model_id not in registry.get("models", {}):
        raise KeyError(f"Model {model_id!r} not found in registry")

    registry["previous_model_id"] = registry.get("active_model_id")
    registry["active_model_id"] = model_id
    registry["models"][model_id]["status"] = "active"
    reg_file.write_text(json.dumps(registry, indent=2), encoding="utf-8")
    return registry


def rollback_model(registry_path: str | Path) -> dict[str, Any]:
    """Restore previous_model_id as active_model_id."""
    reg_file = Path(registry_path)
    registry = json.loads(reg_file.read_text(encoding="utf-8"))
    prev = registry.get("previous_model_id")
    if not prev:
        raise ValueError("No previous_model_id available for rollback")

    current = registry.get("active_model_id")
    registry["active_model_id"] = prev
    registry["previous_model_id"] = current
    reg_file.write_text(json.dumps(registry, indent=2), encoding="utf-8")
    return registry


def main() -> None:
    parser = argparse.ArgumentParser(description="Promote or roll back a Laya model.")
    parser.add_argument("--registry", default="./models/registry.json")
    parser.add_argument("--model-id", default=None, help="Model ID to promote.")
    parser.add_argument("--rollback", action="store_true", help="Roll back to previous active model.")
    args = parser.parse_args()

    if args.rollback:
        res = rollback_model(args.registry)
    elif args.model_id:
        res = promote_model(args.registry, args.model_id)
    else:
        raise SystemExit("Specify --model-id or --rollback")
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
