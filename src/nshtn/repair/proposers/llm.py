"""The LLM proposer: the last rung of the ladder.

It is called only with a failure certificate showing that the four symbolic rungs ran
and failed (the certificate gate); without one it raises. Each call sends only the local
context of the gap (``nshtn.llm.prompt``) to an OpenAI-compatible endpoint and returns the
raw answer, which the validator parses (check 1) and checks. Calls, tokens and latency
are counted, so the share of gaps that reach the LLM is a measured quantity.
"""

from __future__ import annotations

from pathlib import Path

from nshtn.llm.client import ChatClient, LLMFormatError, LLMSettings, LLMUnavailableError, OpenAICompatibleClient
from nshtn.llm.prompt import build_messages
from nshtn.llm.rag import RagSettings, Retrieval
from nshtn.repair.certificate import FailureCertificate
from nshtn.repair.proposal import Rejection
from nshtn.repair.proposers.base import RawProposal
from nshtn.repair.validator import GapContext
from nshtn.timing import timed


class CertificateRequiredError(RuntimeError):
    """The LLM may be asked only after the symbolic ladder has failed on the gap."""


class LLMProposer:
    name = "llm"

    def __init__(self, settings: LLMSettings, client: ChatClient | None = None, log_path: Path | None = None):
        self.settings = settings
        self.client = client or OpenAICompatibleClient(settings, log_path)
        self.llm_calls = 0
        self.prompt_tokens = 0
        self.completion_tokens = 0
        self.latency_s = 0.0
        self.format_errors = 0
        self.unavailable = 0
        rag = settings.rag
        self.rag = rag if isinstance(rag, RagSettings) else RagSettings.model_validate(rag or {})
        self._retrieval: Retrieval | None = None

    def propose(
        self, ctx: GapContext, feedback: list[Rejection], n: int, certificate: FailureCertificate | None
    ) -> list[RawProposal]:
        if certificate is None or not certificate.ladder_exhausted:
            raise CertificateRequiredError(f"no ladder-exhausted failure certificate for {ctx.task.id}")
        if self.rag.any and self._retrieval is None:
            with timed("retrieval_load"):
                self._retrieval = Retrieval.load(self.rag, ctx.domain)
        with timed("prompt_and_retrieval"):
            messages = build_messages(ctx, certificate, feedback, self.settings.prompt, self._retrieval)
        return self.ask(messages, n)

    def ask(self, messages: list[dict[str, str]], n: int) -> list[RawProposal]:
        answers: list[RawProposal] = []
        for _ in range(n):
            self.llm_calls += 1
            try:
                completion = self.client.complete(messages)
            except LLMFormatError as exc:
                self.format_errors += 1
                answers.append(f"(no valid JSON from the model: {exc})")  # check 1 rejects it, with feedback
                continue
            except LLMUnavailableError:
                self.unavailable += 1
                return answers  # no proposal: the ladder escalates or stops safely
            self.prompt_tokens += completion.prompt_tokens
            self.completion_tokens += completion.completion_tokens
            self.latency_s += completion.latency_s
            answers.append(completion.text)
        return answers
