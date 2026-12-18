"""Phase 6: Assess Ollama compatibility for a fine-tuned Laya checkpoint."""

import argparse
import json
from pathlib import Path
from typing import Any


def assess_ollama_compatibility(model_dir: str | Path) -> dict[str, Any]:
    """Check whether a local Laya checkpoint appears compatible with Ollama import."""
    path = Path(model_dir)
    config_path = path / "config.json"
    if not config_path.exists():
        return {
            "compatible": False,
            "reason": f"Missing config.json in {path}",
            "recommended_runtime": "native",
        }

    cfg = json.loads(config_path.read_text(encoding="utf-8"))
    architectures = cfg.get("architectures", [])
    model_type = cfg.get("model_type", "")

    # ModernBERT / custom Laya decision heads are not assumed supported by Ollama import
    is_modernbert = "modernbert" in str(model_type).lower() or any("modernbert" in a.lower() for a in architectures)
    return {
        "compatible": False if is_modernbert else False,
        "architectures": architectures,
        "model_type": model_type,
        "reason": (
            "ModernBERT/Laya decision-head architecture requires explicit Ollama PoC verification; "
            "defaulting to native Laya runtime until proven."
        ),
        "recommended_runtime": "native",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Assess Ollama compatibility for Laya checkpoint.")
    parser.add_argument("--model-dir", default="./models/laya-base")
    args = parser.parse_args()

    print(json.dumps(assess_ollama_compatibility(args.model_dir), indent=2))


if __name__ == "__main__":
    main()
