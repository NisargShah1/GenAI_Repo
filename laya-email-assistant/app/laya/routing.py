import logging
from typing import Any

from app.config import settings
from app.laya.native_provider import NativeLayaProvider
from app.laya.ollama_provider import OllamaLayaProvider
from app.laya.provider import LayaDecisionProvider

log = logging.getLogger("laya-routing")


def get_provider(provider_name: str | None = None) -> LayaDecisionProvider:
    """Return the configured LayaDecisionProvider instance."""
    name = (provider_name or settings.laya_provider).strip().lower()
    if name == "native":
        return NativeLayaProvider()
    if name == "ollama":
        return OllamaLayaProvider()
    raise ValueError(f"Unsupported Laya provider: {name}")


def predict_with_routing(
    state: dict[str, Any] | str,
    questions: list[dict[str, Any]] | dict[str, Any],
    provider_name: str | None = None,
    shadow_mode: bool | None = None,
) -> dict[str, Any]:
    """Run primary prediction and optional non-blocking shadow prediction."""
    primary = get_provider(provider_name)
    result = primary.predict(state, questions)

    use_shadow = settings.model_shadow_mode if shadow_mode is None else shadow_mode
    if use_shadow:
        primary_name = (provider_name or settings.laya_provider).strip().lower()
        shadow_name = "native" if primary_name == "ollama" else "ollama"
        try:
            shadow_provider = get_provider(shadow_name)
            shadow_result = shadow_provider.predict(state, questions)
            log.info("Shadow prediction (%s) completed: keys=%s", shadow_name, list(shadow_result.keys()))
        except Exception as exc:
            log.warning("Shadow prediction (%s) failed (non-fatal): %s", shadow_name, exc)

    return result
