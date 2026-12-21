"""The LLM arms without a network: the answer cache, the quota stop and the ChatHTN-style
gap filler, all with scripted clients."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from nshtn.llm.cache import CachedClient, CacheMissError
from nshtn.llm.client import Completion, DailyQuotaError, LLMFormatError, load_llm_settings

SETTINGS = load_llm_settings()
ASK = [{"role": "user", "content": "repair this"}]


class Scripted:
    def __init__(self, *answers: str | Exception) -> None:
        self.answers = list(answers)
        self.calls = 0

    def complete(self, messages: list[dict[str, str]]) -> Completion:
        self.calls += 1
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return Completion(answer, 10, 5, 0.5)


def test_answers_are_stored_and_replayed_without_a_client(tmp_path: Path) -> None:
    real = Scripted("first", "second")
    live = CachedClient(SETTINGS, tmp_path, lambda: real)
    # the same question twice in one episode is two samples
    assert [live.complete(ASK).text, live.complete(ASK).text] == ["first", "second"]
    replay = CachedClient(SETTINGS, tmp_path, None)
    assert [replay.complete(ASK).text, replay.complete(ASK).text] == ["first", "second"]
    assert real.calls == 2 and replay.hits == 2
    with pytest.raises(CacheMissError):
        replay.complete(ASK)


def test_question_order_is_semantically_significant(tmp_path: Path) -> None:
    facts = ["- at_stand(V01a, S1)", "- crew: C04, C13, C01"]
    asked = [{"role": "user", "content": "\n".join(facts)}]
    listed_differently = [{"role": "user", "content": "- crew: C04, C01, C13\n- at_stand(V01a, S1)"}]
    another = [{"role": "user", "content": "- crew: C04, C01, C12\n- at_stand(V01a, S1)"}]
    CachedClient(SETTINGS, tmp_path, lambda: Scripted("a")).complete(asked)
    with pytest.raises(CacheMissError):
        CachedClient(SETTINGS, tmp_path, None).complete(listed_differently)
    with pytest.raises(CacheMissError):
        CachedClient(SETTINGS, tmp_path, None).complete(another)


def test_another_model_or_setting_is_another_question(tmp_path: Path) -> None:
    CachedClient(SETTINGS, tmp_path, lambda: Scripted("a")).complete(ASK)
    for change in (
        {"model": "other"},
        {"temperature": 0.9},
        {"provider": "other"},
        {"base_url": "https://other.invalid"},
    ):
        with pytest.raises(CacheMissError):
            CachedClient(SETTINGS.model_copy(update=change), tmp_path, None).complete(ASK)


def test_a_spent_quota_is_not_stored_but_a_format_error_is(tmp_path: Path) -> None:
    with pytest.raises(DailyQuotaError):
        CachedClient(SETTINGS, tmp_path, lambda: Scripted(DailyQuotaError("per day"))).complete(ASK)
    assert not list(tmp_path.rglob("*.json"))
    with pytest.raises(LLMFormatError):
        CachedClient(SETTINGS, tmp_path, lambda: Scripted(LLMFormatError("bad"))).complete(ASK)
    with pytest.raises(LLMFormatError):
        CachedClient(SETTINGS, tmp_path, None).complete(ASK)


def test_the_cache_holds_no_key(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(SETTINGS.api_key_env, "secret-456")
    CachedClient(SETTINGS, tmp_path, lambda: Scripted(json.dumps({"x": 1}))).complete(ASK)
    stored = "".join(p.read_text(encoding="utf-8") for p in tmp_path.rglob("*.json"))
    assert "secret-456" not in stored


def test_reversed_argument_order_does_not_reuse_an_answer(tmp_path: Path) -> None:
    before = [{"role": "user", "content": "release A before B"}]
    after = [{"role": "user", "content": "release B before A"}]
    cache = CachedClient(SETTINGS, tmp_path, lambda: Scripted("first", "second"))
    assert cache.complete(before).text == "first"
    assert cache.complete(after).text == "second"
    replay = CachedClient(SETTINGS, tmp_path, None)
    assert replay.complete(before).text == "first"
    assert replay.complete(after).text == "second"


def test_legacy_cache_is_not_silently_read(tmp_path: Path) -> None:
    cache = CachedClient(SETTINGS, tmp_path, None)
    old = tmp_path / SETTINGS.model.replace("/", "_") / f"{cache.key(ASK)}-0.json"
    old.parent.mkdir(parents=True)
    old.write_text('{"text":"old","prompt_tokens":1,"completion_tokens":1,"latency_s":1}')
    with pytest.raises(CacheMissError):
        cache.complete(ASK)
