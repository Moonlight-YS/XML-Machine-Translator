from __future__ import annotations

import os
from typing import Any, Optional

from .base import TranslationError, Translator
from .deepl import DeepLTranslator
from .gemini import GeminiTranslator
from .openai import OpenAITranslator

__all__ = [
    "TranslationError",
    "Translator",
    "DeepLTranslator",
    "OpenAITranslator",
    "GeminiTranslator",
    "get_translator",
]


def get_translator(provider_name: Optional[str] = None, **config: Any) -> Translator:
    """Instantiate a translator backend by *provider_name*."""

    provider = provider_name or os.getenv("TRANSLATION_PROVIDER", "deepl")
    normalized = provider.strip().lower()

    if normalized in {"deepl", "deeplx"}:
        endpoints = config.get("endpoints")
        timeout = config.get("timeout", (5.0, 20.0))
        return DeepLTranslator(endpoints=endpoints, timeout=timeout)

    if normalized in {"openai", "chatgpt"}:
        return OpenAITranslator(
            api_key=config.get("api_key"),
            model=config.get("model", os.getenv("OPENAI_MODEL", "gpt-4o-mini")),
            api_base=config.get("api_base"),
            temperature=config.get("temperature", 0.0),
        )

    if normalized in {"gemini", "google"}:
        return GeminiTranslator(
            api_key=config.get("api_key"),
            model=config.get("model", os.getenv("GEMINI_MODEL", "gemini-pro")),
            api_base=config.get("api_base"),
        )

    raise ValueError(f"Unsupported translator provider: {provider}")
