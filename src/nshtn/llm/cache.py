"""An answer cache in front of a chat client.

Each answer is keyed by the exact ordered messages, provider, endpoint and model
settings. Word order is part of meaning (e.g. "release A before B" versus "release B
before A"). The versioned key deliberately does not reuse legacy bag-of-words
entries. The caller isolates campaign episodes by directory; repeats within one
episode use numbered samples. Replay is deterministic only for recorded answers,
not for fresh queries to an external service.
"""

from __future__ import annotations

import hashlib
import json
import os
from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from nshtn.llm.client import ChatClient, Completion, LLMFormatError, LLMSettings
from nshtn.timing import timed

CACHE_SCHEMA = 2


class CacheMissError(RuntimeError):
    """Replay without an endpoint, and the question was never asked before."""


class CachedClient:
    """``make`` builds the real client on the first miss only, so a replay needs no key.

    ``requests`` counts the questions the proposer asked; ``hits`` those answered from the
    store; ``misses`` those sent to the service. ``http_attempts`` counts the HTTP requests
    behind the misses, retries included, which is what a provider may bill. Each new answer is
    stored with the model the service says answered and the time it was asked."""

    def __init__(self, settings: LLMSettings, directory: Path, make: Callable[[], ChatClient] | None) -> None:
        self.settings = settings
        self.directory = directory
        self.make = make
        self.requests = 0
        self.hits = 0
        self.misses = 0
        self._client: ChatClient | None = None
        self._asked: Counter[str] = Counter()

    def key(self, messages: list[dict[str, str]]) -> str:
        s = self.settings
        asked = {
            "schema": CACHE_SCHEMA,
            "provider": s.provider,
            "base_url": s.base_url.rstrip("/"),
            "model": s.model,
            "temperature": s.temperature,
            "max_tokens": s.max_tokens,
            "json_mode": s.json_mode,
            "extra": s.extra,
            "messages": messages,
        }
        return hashlib.sha256(json.dumps(asked, sort_keys=True).encode("utf-8")).hexdigest()

    @property
    def http_attempts(self) -> int:
        return int(getattr(self._client, "attempts", self.misses)) if self._client is not None else 0

    def complete(self, messages: list[dict[str, str]]) -> Completion:
        self.requests += 1
        key = self.key(messages)
        sample = self._asked[key]
        self._asked[key] += 1
        path = self.directory / f"v{CACHE_SCHEMA}" / self.settings.model.replace("/", "_") / f"{key}-{sample}.json"
        if path.exists():
            self.hits += 1
            stored = json.loads(path.read_text(encoding="utf-8"))
            if stored.get("format_error"):
                raise LLMFormatError(stored["format_error"])
            return Completion(stored["text"], stored["prompt_tokens"], stored["completion_tokens"], stored["latency_s"])
        if self.make is None:
            raise CacheMissError(f"no stored answer for this question ({key[:12]}, sample {sample})")
        if self._client is None:
            self._client = self.make()
        self.misses += 1
        asked = {
            "schema": CACHE_SCHEMA,
            "provider": self.settings.provider,
            "model": self.settings.model,
            "asked_at": datetime.now(UTC).isoformat(timespec="seconds"),
        }
        try:
            with timed("llm_fresh"):
                done = self._client.complete(messages)
        except LLMFormatError as exc:  # an answer too: the model failed to write JSON
            self._store(path, {"format_error": str(exc)} | asked)
            raise
        self._store(
            path,
            {
                "text": done.text,
                "prompt_tokens": done.prompt_tokens,
                "completion_tokens": done.completion_tokens,
                "latency_s": round(done.latency_s, 3),
                "served_model": done.served_model,
            }
            | asked,
        )
        return done

    @staticmethod
    def _store(path: Path, data: dict[str, object]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(data), encoding="utf-8")
        tmp.replace(path)
