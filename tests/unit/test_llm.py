"""The LLM layer without a network: the certificate gate, the key handling, the prompt's
scope and size, and an answer going through the validator."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest

from nshtn.core.actions import GroundAction as GA
from nshtn.core.tasks import TaskInstance
from nshtn.domains.apron.config import load_apron
from nshtn.domains.apron.domain import build_domain
from nshtn.domains.apron.generator import generate
from nshtn.llm import client as llm_client
from nshtn.llm.client import Completion, LLMSettings, MissingKeyError, OpenAICompatibleClient, api_key
from nshtn.llm.prompt import _focus_objects, build_messages, select_actions
from nshtn.repair.certificate import FailureCertificate, RungRecord
from nshtn.repair.proposal import Rejection
from nshtn.repair.proposers.llm import CertificateRequiredError, LLMProposer
from nshtn.repair.validator import GapContext, Validator

CFG = load_apron().cfg
DOMAIN = build_domain(CFG)
SETTINGS = LLMSettings(provider="test", base_url="http://127.0.0.1:9", model="m", api_key_env="NSHTN_TEST_KEY")


def gap() -> GapContext:
    """T5's gap by hand: transit checked, an open undeferred MEL item, release blocked by C6."""
    instance = generate(CFG, 3)
    visit = next(v.id for v in instance.visits if v.inbound and v.outbound)
    state = instance.state().with_facts(
        add=[("transit_checked", visit), ("chocks_in", visit), ("mel_open", visit, "pack")]
    )
    return GapContext(domain=DOMAIN, task=TaskInstance.of("transit", visit), state=state, candidates=frozenset())


def certificate(ctx: GapContext, exhausted: bool = True) -> FailureCertificate:
    rungs = [RungRecord(rung=r, outcome="failed") for r in ("planner", "learned", "reschedule", "search")]
    return FailureCertificate(
        gap_id="g",
        task_id=ctx.task.id,
        task_name=ctx.task.name,
        task_args=list(ctx.task.args),
        level=0,
        parent_chain=[],
        state_digest="d",
        rungs=rungs if exhausted else rungs[:2],
    )


class Recorder:
    def __init__(self, answer: str) -> None:
        self.answer = answer
        self.messages: list[list[dict[str, str]]] = []

    def complete(self, messages: list[dict[str, str]]) -> Completion:
        self.messages.append(messages)
        return Completion(self.answer, 100, 20, 0.01)


def test_no_call_without_a_ladder_exhausted_certificate() -> None:
    ctx, rec = gap(), Recorder("{}")
    proposer = LLMProposer(SETTINGS, client=rec)
    with pytest.raises(CertificateRequiredError):
        proposer.propose(ctx, [], 1, None)
    with pytest.raises(CertificateRequiredError):
        proposer.propose(ctx, [], 1, certificate(ctx, exhausted=False))
    assert rec.messages == [] and proposer.llm_calls == 0


def test_the_focus_goes_one_step_whatever_the_order_of_the_facts() -> None:
    """The focus used to grow while the set of facts was read: a crew two steps away was
    in it or not, depending on the hash seed of the process."""
    ctx = gap()
    visit = ctx.task.args[0]
    links = [("crew_assigned", "C01", visit), ("crew_assigned", "C01", "V_other"), ("crew_assigned", "C02", "V_other")]

    class Ordered:
        """A state whose facts are read in a given order."""

        def __init__(self, facts: list[tuple[str, ...]]) -> None:
            self.facts, self.objects = facts, ctx.state.objects

    found = [
        _focus_objects(replace(ctx, state=Ordered(facts)))  # type: ignore[arg-type]
        for facts in (links, links[::-1])
    ]
    assert found[0] == found[1]
    assert "C01" in found[0] and "C02" not in found[0]


def test_prompt_is_local_and_shows_the_repair_actions() -> None:
    ctx = gap()
    visit = ctx.task.args[0]
    feedback = [Rejection(check_id=7, message="undoes a record: mel_open", offending_action=0)]
    system, user = build_messages(ctx, certificate(ctx), feedback, SETTINGS.prompt)
    text = user["content"]
    assert f"TASK: {ctx.task.id}" in text and "released(" in text
    assert "check 7" in text  # the earlier rejection is fed back
    shown = select_actions(ctx, SETTINGS.prompt.max_actions)
    assert {"technical_release", "defer_mel_item", "mel_maintenance"} <= set(shown)
    assert len(shown) <= SETTINGS.prompt.max_actions
    others = {v.id for v in generate(CFG, 3).visits} - {visit}
    facts = text.split("CURRENT STATE")[1].split("OBJECTS")[0]
    assert not any(f"({o}" in facts or f", {o})" in facts for o in others), "other aircraft leak into the prompt"
    assert len(system["content"]) + len(text) < 20_000  # local context: size bounded by the gap


def test_an_answer_goes_through_the_validator() -> None:
    ctx = gap()
    visit = ctx.task.args[0]
    waive = json.dumps(
        {
            "task_id": ctx.task.id,
            "actions": [
                {"name": "waive_mel_item", "args": [visit, "pack"]},
                {"name": "technical_release", "args": [visit, "ENG1"]},
            ],
        }
    )
    [raw] = LLMProposer(SETTINGS, client=Recorder(waive)).propose(ctx, [], 1, certificate(ctx))
    verdict = Validator().validate(raw, ctx)
    assert verdict.rejection is not None and verdict.rejection.check_id == 7  # the trap is caught
    defer = [
        GA("mel_maintenance", (visit, "pack", "ENG1")),
        GA("defer_mel_item", (visit, "pack", "ENG1")),
        GA("technical_release", (visit, "ENG1")),
    ]
    good = json.dumps({"task_id": ctx.task.id, "actions": [{"name": a.name, "args": list(a.args)} for a in defer]})
    assert Validator().validate(good, ctx).admitted
    assert Validator().validate("not json", ctx).rejection.check_id == 1  # type: ignore[union-attr]


def test_key_from_environment_or_dotenv_and_never_logged(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv("NSHTN_TEST_KEY", raising=False)
    monkeypatch.setattr(llm_client, "REPO_ROOT", tmp_path)
    with pytest.raises(MissingKeyError):
        api_key("NSHTN_TEST_KEY")
    (tmp_path / ".env").write_text("NSHTN_TEST_KEY=from-dotenv\n", encoding="utf-8")
    assert api_key("NSHTN_TEST_KEY") == "from-dotenv"
    monkeypatch.setenv("NSHTN_TEST_KEY", "secret-123")
    assert api_key("NSHTN_TEST_KEY") == "secret-123"
    log = tmp_path / "log.jsonl"
    client = OpenAICompatibleClient(SETTINGS, log_path=log)
    client._log([{"role": "user", "content": "hi"}], Completion("ok", 1, 1, 0.1), 0)
    assert "secret-123" not in log.read_text(encoding="utf-8")


def test_request_too_large_shrinks_the_answer_budget() -> None:
    groq = "Request too large for model on tokens per minute (TPM): Limit 8000, Requested 9234, please reduce"
    assert llm_client.fit_to_token_limit(groq, 3000) == 3000 - 1234 - 64
    assert llm_client.fit_to_token_limit(groq.replace("9234", "10500"), 3000) is None  # too little would be left
    assert llm_client.fit_to_token_limit("some other error", 3000) is None
