from app.ai.training.base import TrainingAdapter


class LayaFinetuneAdapter(TrainingAdapter):
    """Disabled until Laya weights, tokenizer, licence, and training recipe are verified."""
    strategy = "LAYA_FINETUNE"

    def validate_environment(self, config: dict) -> dict:
        return {
            "available": False,
            "reason": (
                "LAYA_FINETUNE is disabled: Ollama inference endpoint does not provide "
                "original Laya training weights, tokenizer, or verified fine-tuning recipe."
            ),
        }

    def validate_dataset(self, snapshot_path: str, config: dict) -> dict:
        raise RuntimeError("LAYA_FINETUNE is disabled by feasibility gate")

    def estimate_resources(self, snapshot_path: str, config: dict) -> dict:
        return {"supported": False, "reason": "Feasibility gate not passed"}

    def train(self, snapshot_path: str, output_dir: str, config: dict, progress_callback=None) -> dict:
        raise RuntimeError("LAYA_FINETUNE is disabled by feasibility gate")

    def evaluate(self, artifact_path: str, test_path: str, config: dict) -> dict:
        raise RuntimeError("LAYA_FINETUNE is disabled by feasibility gate")

    def package_artifact(self, output_dir: str, config: dict) -> dict:
        raise RuntimeError("LAYA_FINETUNE is disabled by feasibility gate")
