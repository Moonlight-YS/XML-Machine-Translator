from __future__ import annotations

import logging
import os
from typing import Any, Optional

import requests

from .base import TranslationError, Translator


class GeminiTranslator(Translator):
    """Translator implementation backed by Google Gemini's Generative Language API."""

    def __init__(
        self,
        *,
        api_key: Optional[str] = None,
        model: str = "gemini-pro",
        api_base: Optional[str] = None,
    ) -> None:
        self.api_key = api_key or os.getenv("GEMINI_API_KEY")
        if not self.api_key:
            raise ValueError("GeminiTranslator requires an API key")
        self.model = model or os.getenv("GEMINI_MODEL", "gemini-pro")
        base = api_base or os.getenv(
            "GEMINI_API_BASE", "https://generativelanguage.googleapis.com/v1beta"
        )
        self.api_base = base.rstrip("/")

    def translate(self, text: str, source_lang: str, target_lang: str) -> str:
        url = f"{self.api_base}/models/{self.model}:generateContent"
        params = {"key": self.api_key}
        payload: dict[str, Any] = {
            "contents": [
                {
                    "parts": [
                        {
                            "text": (
                                "Translate the following text from {source} to {target}. "
                                "Respond with the translated text only.\n{text}"
                            ).format(
                                source=source_lang, target=target_lang, text=text
                            )
                        }
                    ]
                }
            ]
        }

        try:
            response = requests.post(url, params=params, json=payload, timeout=30)
        except requests.RequestException as exc:  # pragma: no cover - network error path
            logging.warning("Gemini request failed: %s", exc)
            raise TranslationError(str(exc)) from exc

        if not response.ok:
            logging.warning(
                "Gemini HTTP error %s: %s", response.status_code, response.text[:200]
            )
            raise TranslationError(
                f"HTTP {response.status_code}: {response.text[:200]}"
            )

        try:
            data = response.json()
        except ValueError as exc:  # pragma: no cover - malformed response path
            logging.warning("Gemini response is not JSON: %s", response.text[:200])
            raise TranslationError("Invalid JSON response") from exc

        try:
            candidates = data["candidates"]
            parts = candidates[0]["content"]["parts"]
            text_part = parts[0]["text"]
        except (KeyError, IndexError, TypeError) as exc:
            logging.warning("Gemini unexpected payload: %s", str(data)[:200])
            raise TranslationError("Unexpected Gemini response structure") from exc

        if not isinstance(text_part, str):
            raise TranslationError("Gemini response is not textual")

        return text_part.strip()
