from typing import Any, Protocol


class LayaDecisionProvider(Protocol):
    """Protocol for Laya decision inference providers."""

    def predict(self, state: dict[str, Any] | str, questions: list[dict[str, Any]] | dict[str, Any]) -> dict[str, Any]:
        """Run decision inference on email state and questions."""
        ...
