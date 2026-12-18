"""Phase 0: Inspect original Laya checkpoint architecture, tokenizer, and licence."""

import argparse
import json
from pathlib import Path
from typing import Any


def inspect_local_model(model_dir: str | Path) -> dict[str, Any]:
    """Inspect a local Hugging Face model directory and return an architecture report."""
    path = Path(model_dir)
    if not path.exists():
        return {"exists": False, "model_dir": str(path), "error": "Model directory not found"}

    report: dict[str, Any] = {
        "exists": True,
        "model_dir": str(path),
        "files": sorted(p.name for p in path.iterdir() if p.is_file()),
        "config": None,
        "architectures": [],
        "model_type": None,
        "license_files": [p.name for p in path.iterdir() if "license" in p.name.lower()],
    }

    config_path = path / "config.json"
    if config_path.exists():
        cfg = json.loads(config_path.read_text(encoding="utf-8"))
        report["config"] = cfg
        report["architectures"] = cfg.get("architectures", [])
        report["model_type"] = cfg.get("model_type")

    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Inspect local Laya model checkpoint.")
    parser.add_argument("--model-dir", default="./models/laya-base", help="Path to local HF model directory.")
    parser.add_argument("--output", default=None, help="Optional JSON output path.")
    args = parser.parse_args()

    report = inspect_local_model(args.model_dir)
    rendered = json.dumps(report, indent=2)
    if args.output:
        out = Path(args.output)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(rendered, encoding="utf-8")
    else:
        print(rendered)


if __name__ == "__main__":
    main()
