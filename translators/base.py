from __future__ import annotations

from typing import Protocol


class TranslationError(RuntimeError):
    """Raised when a translator backend fails to produce a translation."""


class Translator(Protocol):
    """Protocol for translator backends."""

    def translate(self, text: str, source_lang: str, target_lang: str) -> str:
        """Translate *text* from *source_lang* into *target_lang*."""
        ...
