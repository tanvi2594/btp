"""Lexical retrieval primitives: tokenizer, BM25, TF-IDF cosine and reciprocal-rank fusion.

No embedding model is installed locally and the LLM endpoint serves none, so the
"dense" side of the design (PLAN.md c14) is a TF-IDF vector space here; a neural
embedder can replace ``TfIdf`` behind the same two methods (fit, vector).
"""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Iterable, Sequence

STOP = frozenset(
    [
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "for",
        "from",
        "has",
        "have",
        "if",
        "in",
        "into",
        "is",
        "it",
        "its",
        "may",
        "of",
        "on",
        "or",
        "the",
        "this",
        "to",
        "was",
        "with",
        "after",
        "before",
        "then",
        "than",
        "when",
        "while",
        "which",
        "who",
        "will",
        "can",
        "must",
        "only",
        "all",
        "any",
        "each",
        "one",
    ]
)


def tokenize(text: str) -> list[str]:
    """Lower-case word pieces; snake_case and camelCase are split, numbers kept."""
    text = re.sub(r"([a-z])([A-Z])", r"\1 \2", text)
    return [t for t in re.split(r"[^a-z0-9]+", text.lower()) if t and t not in STOP]


class BM25:
    def __init__(self, docs: Sequence[Sequence[str]], k1: float = 1.5, b: float = 0.75) -> None:
        self.k1, self.b = k1, b
        self.tf = [Counter(d) for d in docs]
        self.len = [len(d) for d in docs]
        self.avg = (sum(self.len) / len(self.len)) if self.len else 0.0
        df: Counter[str] = Counter()
        for d in docs:
            df.update(set(d))
        n = len(docs)
        self.idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}

    def scores(self, query: Iterable[str]) -> list[float]:
        q = list(query)
        out = []
        for tf, n in zip(self.tf, self.len, strict=True):
            s = 0.0
            for t in q:
                f = tf.get(t, 0)
                if f:
                    s += self.idf.get(t, 0.0) * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * n / self.avg))
            out.append(s)
        return out


class TfIdf:
    def __init__(self, docs: Sequence[Sequence[str]]) -> None:
        df: Counter[str] = Counter()
        for d in docs:
            df.update(set(d))
        n = max(len(docs), 1)
        self.idf = {t: math.log((1 + n) / (1 + f)) + 1.0 for t, f in df.items()}
        self.vectors = [self.vector(d) for d in docs]

    def vector(self, tokens: Iterable[str]) -> dict[str, float]:
        tf = Counter(tokens)
        v = {t: (1 + math.log(c)) * self.idf.get(t, 1.0) for t, c in tf.items()}
        norm = math.sqrt(sum(x * x for x in v.values())) or 1.0
        return {t: x / norm for t, x in v.items()}

    @staticmethod
    def cosine(a: dict[str, float], b: dict[str, float]) -> float:
        if len(a) > len(b):
            a, b = b, a
        return sum(x * b.get(t, 0.0) for t, x in a.items())

    def scores(self, query: Iterable[str]) -> list[float]:
        q = self.vector(query)
        return [self.cosine(q, v) for v in self.vectors]


def ranking(scores: Sequence[float]) -> list[int]:
    """Indices by descending score (stable)."""
    return sorted(range(len(scores)), key=lambda i: (-scores[i], i))


def rrf(rankings: Sequence[Sequence[int]], k: int = 60) -> dict[int, float]:
    """Reciprocal-rank fusion: sum over rankings of 1 / (k + rank)."""
    fused: dict[int, float] = {}
    for r in rankings:
        for pos, i in enumerate(r):
            fused[i] = fused.get(i, 0.0) + 1.0 / (k + pos + 1)
    return fused
