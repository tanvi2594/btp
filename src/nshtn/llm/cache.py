"""An answer cache in front of a chat client.

Every answer is stored under a hash of the model, its settings and the content of the
messages (their words, whatever their order: the same facts listed differently are the same
question). A campaign can then stop when the daily quota is spent and go on the next day without asking
anything twice, arms that ask the same question share the answer, and a finished episode
replays exactly, without the network. When one episode asks the same question again, the
repeat is a new sample with its own entry (``sample`` counts repeats within the episode).
"""

from __future__ import annotations

import hashlib
import json
import os
from collections import Counter
from collections.abc import Callable
from pathlib import Path

from nshtn.llm.client import ChatClient, Completion, LLMFormatError, LLMSettings


class CacheMissError(RuntimeError):
    """Replay without an endpoint, and the question was never asked before."""


class CachedClient:
    """``make`` builds the real client on the first miss only, so a replay needs no key."""

    def __init__(self, settings: LLMSettings, directory: Path, make: Callable[[], ChatClient] | None) -> None:
        self.settings = settings
        self.directory = directory
        self.make = make
        self.hits = 0
        self.misses = 0
        self._client: ChatClient | None = None
        self._asked: Counter[str] = Counter()

    def key(self, messages: list[dict[str, str]]) -> str:
        s = self.settings
        asked = {
            "model": s.model,
            "temperature": s.temperature,
            "max_tokens": s.max_tokens,
            "json_mode": s.json_mode,
            "extra": s.extra,
            "messages": [[m["role"], sorted(m["content"].replace(",", " ").split())] for m in messages],
        }
        return hashlib.sha256(json.dumps(asked, sort_keys=True).encode("utf-8")).hexdigest()

    def complete(self, messages: list[dict[str, str]]) -> Completion:
        key = self.key(messages)
        sample = self._asked[key]
        self._asked[key] += 1
        path = self.directory / self.settings.model.replace("/", "_") / f"{key}-{sample}.json"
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
        try:
            done = self._client.complete(messages)
        except LLMFormatError as exc:  # an answer too: the model failed to write JSON
            self._store(path, {"format_error": str(exc)})
            raise
        self._store(
            path,
            {
                "text": done.text,
                "prompt_tokens": done.prompt_tokens,
                "completion_tokens": done.completion_tokens,
                "latency_s": round(done.latency_s, 3),
            },
        )
        return done

    @staticmethod
    def _store(path: Path, data: dict[str, object]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(data), encoding="utf-8")
        tmp.replace(path)
