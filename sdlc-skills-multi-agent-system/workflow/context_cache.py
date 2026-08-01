"""Best-effort Gemini context caching for large, reusable instructions."""

import hashlib
import logging
from typing import Dict, Optional

from google.genai import types
from config import ENABLE_CONTEXT_CACHE

logger = logging.getLogger("skillforge.workflow.context_cache")
_CACHE_BY_KEY: Dict[tuple[str, str], str] = {}
MIN_CACHE_TOKENS = 1024


def cached_content_name(model: str, instruction: str) -> Optional[str]:
    """Create or reuse a remote cache; return None when caching is unsuitable."""
    if not ENABLE_CONTEXT_CACHE:
        logger.debug("Skipping Gemini context cache: ENABLE_CONTEXT_CACHE is disabled")
        return None
    estimated_tokens = len(instruction) // 4
    if estimated_tokens < MIN_CACHE_TOKENS:
        logger.debug("Skipping Gemini context cache: instruction is below minimum token size")
        return None
    key = (model, hashlib.sha256(instruction.encode("utf-8")).hexdigest())
    if key in _CACHE_BY_KEY:
        return _CACHE_BY_KEY[key]
    try:
        from config import get_genai_client
        client = get_genai_client()
        cache = client.caches.create(
            model=model,
            config=types.CreateCachedContentConfig(
                system_instruction=instruction,
                ttl="3600s",
            ),
        )
        name = getattr(cache, "name", None)
        if name:
            _CACHE_BY_KEY[key] = name
            return name
    except Exception as exc:
        logger.debug("Gemini context cache unavailable; running uncached: %s", exc)
    return None
