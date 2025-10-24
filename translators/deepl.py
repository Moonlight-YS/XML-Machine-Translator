from __future__ import annotations

import logging
from itertools import cycle
from threading import Lock
from typing import Iterable, Optional, Sequence

import requests
from requests.adapters import HTTPAdapter

from .base import TranslationError, Translator


class DeepLTranslator(Translator):
    """Translator implementation that proxies requests to public DeepL API mirrors."""

    DEFAULT_ENDPOINTS: Sequence[str] = (
        "https://api.deeplx.org/translate",
        "https://deeplxpro.vercel.app/translate",
        "https://deeplx.llleman.com/translate",
        "https://deeplx.papercar.top/translate",
        "https://dlx.bitjss.com/translate",
        "https://deeplx.ychinfo.com/translate",
        "https://free-deepl.speedcow.top/translate",
        "https://deepx.dumpit.top/translate",
        "https://deepl.wuyongx.uk/translate",
        "https://deeplx.he-sb.top/translate",
        "https://deepl.aimoyu.tech/translate",
        "https://deepl.tr1ck.cn/translate",
        "https://translate.dftianyi.com/translate",
    )

    def __init__(
        self,
        endpoints: Optional[Iterable[str]] = None,
        *,
        timeout: tuple[float, float] = (5.0, 20.0),
        session: Optional[requests.Session] = None,
    ) -> None:
        self._endpoints = tuple(endpoints or self.DEFAULT_ENDPOINTS)
        if not self._endpoints:
            raise ValueError("DeepLTranslator requires at least one endpoint")
        self._endpoint_cycle = cycle(self._endpoints)
        self._cycle_lock = Lock()
        self._timeout = timeout
        self._session = session or requests.Session()
        adapter = HTTPAdapter(pool_connections=20, pool_maxsize=20)
        self._session.mount("https://", adapter)
        self._session.mount("http://", adapter)

    def translate(self, text: str, source_lang: str, target_lang: str) -> str:
        payload = {
            "text": text,
            "source_lang": source_lang,
            "target_lang": target_lang,
        }
        headers = {"Content-Type": "application/json"}

        with self._cycle_lock:
            url = next(self._endpoint_cycle)

        try:
            response = self._session.post(
                url, json=payload, headers=headers, timeout=self._timeout
            )
        except requests.RequestException as exc:  # pragma: no cover - network error path
            logging.warning("DeepL request failed: %s", exc)
            raise TranslationError(str(exc)) from exc

        if not response.ok:
            logging.warning(
                "DeepL HTTP error %s: %s", response.status_code, response.text[:200]
            )
            raise TranslationError(
                f"HTTP {response.status_code}: {response.text[:200]}"
            )

        try:
            data = response.json()
        except ValueError as exc:  # pragma: no cover - malformed response path
            logging.warning("DeepL response is not JSON: %s", response.text[:200])
            raise TranslationError("Invalid JSON response") from exc

        result = None
        if isinstance(data, dict):
            result = data.get("data")

        if not isinstance(result, str):
            logging.warning("DeepL unexpected payload: %s", str(data)[:200])
            raise TranslationError("Unexpected DeepL response structure")

        return result
