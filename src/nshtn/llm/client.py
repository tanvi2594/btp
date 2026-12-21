"""OpenAI-compatible chat client (Groq, vLLM, Ollama), standard library only.

The API key is read from the environment variable the settings name, or from a
git-ignored ``.env`` file in the repository root; it is never logged or stored. Every
call is appended to a JSONL log with the messages, the answer, token usage and latency.
"""

from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

from pydantic import Field

from nshtn.config import FrozenModel, load_config
from nshtn.paths import REPO_ROOT, config_dir


class PromptLimits(FrozenModel):
    max_actions: int = 40
    max_facts: int = 120
    max_objects_per_type: int = 12


class LLMSettings(FrozenModel):
    provider: str
    base_url: str
    model: str
    api_key_env: str
    temperature: float = 0.2
    max_tokens: int = 700
    timeout_s: float = 60.0
    retries: int = 4
    json_mode: bool = True
    extra: dict[str, Any] = Field(default_factory=dict)  # extra request fields (e.g. reasoning_effort)
    prompt: PromptLimits = PromptLimits()
    rag: Any = None  # nshtn.llm.rag.RagSettings (validated by the proposer; kept loose to avoid a cycle)
    log_dir: str = "runs/llm_logs"
    cache_dir: str | None = None  # stored answers (nshtn.llm.cache): resumable campaigns, exact replay


def load_llm_settings(path: Path | None = None) -> LLMSettings:
    return load_config(path or config_dir() / "llm.yaml", LLMSettings).cfg


class MissingKeyError(RuntimeError):
    pass


class LLMFormatError(RuntimeError):
    """The endpoint refused the model's output as invalid JSON (a format failure)."""


class LLMUnavailableError(RuntimeError):
    """The endpoint could not be reached or kept refusing (rate limits, outages)."""


class DailyQuotaError(LLMUnavailableError):
    """The endpoint's daily quota is spent: nothing more can be asked today."""


def api_key(name: str) -> str:
    """The key from the environment, else from ``.env`` (KEY=VALUE lines)."""
    if os.environ.get(name):
        return os.environ[name]
    env = REPO_ROOT / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            key, _, value = line.partition("=")
            if key.strip() == name and value.strip():
                return value.strip().strip('"').strip("'")
    raise MissingKeyError(f"set {name} in the environment or in {env} (never commit it)")


@dataclass(frozen=True)
class Completion:
    text: str
    prompt_tokens: int
    completion_tokens: int
    latency_s: float
    served_model: str = ""  # the model the service says answered (its version, where it gives one)


class ChatClient(Protocol):
    def complete(self, messages: list[dict[str, str]]) -> Completion: ...


MIN_ANSWER_TOKENS = 800


def fit_to_token_limit(error_text: str, max_tokens: int) -> int | None:
    """From a "request too large" answer ("Limit 8000, Requested 9234"), the answer budget
    that fits under the limit, or None if the message has no numbers or too little would be left."""
    m = re.search(r"Limit (\d+), Requested (\d+)", error_text)
    if not m:
        return None
    limit, requested = int(m.group(1)), int(m.group(2))
    fitted = max_tokens - (requested - limit) - 64
    return fitted if MIN_ANSWER_TOKENS <= fitted < max_tokens else None


class OpenAICompatibleClient:
    def __init__(self, settings: LLMSettings, log_path: Path | None = None) -> None:
        self.settings = settings
        self.key = api_key(settings.api_key_env)
        self.log_path = log_path
        self.attempts = 0  # HTTP requests sent, retries included

    def complete(self, messages: list[dict[str, str]]) -> Completion:
        s = self.settings
        body: dict[str, Any] = {
            "model": s.model,
            "messages": messages,
            "temperature": s.temperature,
            "max_tokens": s.max_tokens,
        }
        if s.json_mode:
            body["response_format"] = {"type": "json_object"}
        body.update(s.extra)
        data = json.dumps(body).encode("utf-8")
        delay = 2.0
        last_error = ""
        for attempt in range(s.retries + 1):
            request = urllib.request.Request(
                s.base_url.rstrip("/") + "/chat/completions",
                data=data,
                method="POST",
                headers={
                    "Authorization": f"Bearer {self.key}",
                    "Content-Type": "application/json",
                    "User-Agent": "nshtn/0.1",
                },
            )
            t0 = time.perf_counter()
            self.attempts += 1
            try:
                with urllib.request.urlopen(request, timeout=s.timeout_s) as response:
                    payload = json.loads(response.read().decode("utf-8"))
            except urllib.error.HTTPError as exc:
                text = exc.read().decode("utf-8", "replace")
                last_error = f"HTTP {exc.code}: {text[:300]}"
                self._log_error(exc.code, text, attempt)
                if exc.code == 400 and "json_validate_failed" in text:
                    raise LLMFormatError(last_error) from None
                fitted = fit_to_token_limit(text, int(body["max_tokens"]))
                if exc.code == 413 and fitted is not None:
                    # the prompt plus the answer budget exceed the per-minute token limit:
                    # shrink the answer budget to fit and try again (the prompt is the gap's context)
                    body["max_tokens"] = fitted
                    data = json.dumps(body).encode("utf-8")
                    continue
                if exc.code == 429 and ("per day" in text or "(RPD)" in text or "(TPD)" in text):
                    raise DailyQuotaError(last_error) from None  # the daily quota is spent: no point waiting
                if exc.code == 429 or exc.code >= 500:
                    hint = re.search(r"try again in ([0-9.]+)s", text)
                    wait = float(hint.group(1)) + 1.0 if hint else float(exc.headers.get("retry-after") or delay)
                    time.sleep(min(wait, 90.0))
                    delay = min(delay * 2, 60.0)
                    continue
                raise LLMUnavailableError(last_error) from None
            except (urllib.error.URLError, TimeoutError) as exc:
                last_error = f"{type(exc).__name__}: {exc}"
                time.sleep(delay)
                delay *= 2
                continue
            latency = time.perf_counter() - t0
            usage = payload.get("usage", {})
            text = payload["choices"][0]["message"]["content"] or ""
            completion = Completion(
                text,
                int(usage.get("prompt_tokens", 0)),
                int(usage.get("completion_tokens", 0)),
                latency,
                str(payload.get("model") or ""),
            )
            self._log(messages, completion, attempt)
            return completion
        raise LLMUnavailableError(f"LLM call failed after {s.retries + 1} attempts: {last_error}")

    def _log_error(self, code: int, text: str, attempt: int) -> None:
        """A refused call, logged for diagnosis (the endpoint's message, never the key)."""
        if self.log_path is None:
            return
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        record = {
            "time": datetime.now(UTC).isoformat(timespec="seconds"),
            "provider": self.settings.provider,
            "model": self.settings.model,
            "error": f"HTTP {code}: {re.sub(r'org_[A-Za-z0-9]+', 'org_…', text)[:300]}",
            "retries": attempt,
        }
        with self.log_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record) + "\n")

    def _log(self, messages: list[dict[str, str]], completion: Completion, attempt: int) -> None:
        if self.log_path is None:
            return
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        record = {
            "time": datetime.now(UTC).isoformat(timespec="seconds"),
            "provider": self.settings.provider,
            "model": self.settings.model,
            "messages": messages,
            "answer": completion.text,
            "prompt_tokens": completion.prompt_tokens,
            "completion_tokens": completion.completion_tokens,
            "latency_s": round(completion.latency_s, 3),
            "retries": attempt,
        }
        with self.log_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record) + "\n")
