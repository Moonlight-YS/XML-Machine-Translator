from __future__ import annotations

import logging
import os
from typing import Any, Optional

import requests

from .base import TranslationError, Translator


class OpenAITranslator(Translator):
    """Translator implementation backed by OpenAI's chat completion API."""

    def __init__(
        self,
        *,
        api_key: Optional[str] = None,
        model: str = "gpt-4o-mini",
        api_base: Optional[str] = None,
        temperature: float = 0.0,
    ) -> None:
        self.api_key = api_key or os.getenv("OPENAI_API_KEY")
        if not self.api_key:
            raise ValueError("OpenAITranslator requires an API key")
        self.model = model or os.getenv("OPENAI_MODEL", "gpt-4o-mini")
        self.api_base = api_base or os.getenv("OPENAI_API_BASE", "https://api.openai.com/v1")
        self.temperature = temperature

    def translate(self, text: str, source_lang: str, target_lang: str) -> str:
        url = f"{self.api_base.rstrip('/')}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        payload: dict[str, Any] = {
            "model": self.model,
            "temperature": self.temperature,
            "messages": [
                {
                    "role": "system",
                    "content": "You are a professional translation engine that preserves formatting.",
                },
                {
                    "role": "user",
                    "content": (
                        "Translate the following text from {source} to {target} without adding commentary:\n"
                        "{text}"
                    ).format(source=source_lang, target=target_lang, text=text),
                },
            ],
        }

        try:
            response = requests.post(url, json=payload, headers=headers, timeout=30)
        except requests.RequestException as exc:  # pragma: no cover - network error path
            logging.warning("OpenAI request failed: %s", exc)
            raise TranslationError(str(exc)) from exc

        if not response.ok:
            logging.warning(
                "OpenAI HTTP error %s: %s", response.status_code, response.text[:200]
            )
            raise TranslationError(
                f"HTTP {response.status_code}: {response.text[:200]}"
            )

        try:
            data = response.json()
        except ValueError as exc:  # pragma: no cover - malformed response path
            logging.warning("OpenAI response is not JSON: %s", response.text[:200])
            raise TranslationError("Invalid JSON response") from exc

        try:
            choice = data["choices"][0]
            content = choice["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            logging.warning("OpenAI unexpected payload: %s", str(data)[:200])
            raise TranslationError("Unexpected OpenAI response structure") from exc

        if not isinstance(content, str):
            raise TranslationError("OpenAI response is not textual")

        return content.strip()
