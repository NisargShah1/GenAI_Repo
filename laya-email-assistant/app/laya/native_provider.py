import logging
from typing import Any

import requests

from app.config import settings

log = logging.getLogger("laya-native-provider")


class NativeLayaProvider:
    """Laya decision provider backed by a compatible local native Laya runtime."""

    def __init__(self, base_url: str | None = None, session: requests.Session | None = None):
        self.base_url = (base_url or settings.laya_native_url).rstrip("/")
        self.session = session or requests.Session()

    def predict(self, state: dict[str, Any] | str, questions: list[dict[str, Any]] | dict[str, Any]) -> dict[str, Any]:
        url = self.base_url if self.base_url.endswith("/v1/systemone") else f"{self.base_url}/v1/systemone"
        payload = {
            "model": settings.laya_model,
            "state": state,
            "questions": questions,
        }
        log.info("Sending to Native Laya runtime: url=%s", url)
        response = self.session.post(url, json=payload, timeout=90)
        response.raise_for_status()
        data = response.json()
        if "answers" not in data:
            raise ValueError("Unexpected Native Laya response: missing answers")
        return data
