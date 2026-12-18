from typing import Any

from app.laya.client import LayaClient


class OllamaLayaProvider:
    """Laya decision provider backed by the local Ollama service."""

    def __init__(self, client: LayaClient | None = None):
        self.client = client or LayaClient()

    def predict(self, state: dict[str, Any] | str, questions: list[dict[str, Any]] | dict[str, Any]) -> dict[str, Any]:
        return self.client.decide(state, questions)
