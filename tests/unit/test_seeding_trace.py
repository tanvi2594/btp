from __future__ import annotations

import pytest

from nshtn.seeding import Streams, stable_hash
from nshtn.trace import EpisodeTrace, canonical_json, sha256_of


def test_same_seed_same_draws_regardless_of_creation_order() -> None:
    a, b = Streams(7), Streams(7)
    a.get("faults")
    x = a.get("durations").random(5)
    y = b.get("durations").random(5)  # created without touching "faults" first
    assert (x == y).all()


def test_streams_differ_by_name_seed_and_namespace() -> None:
    first = Streams(7).get("durations").random()
    assert first != Streams(7).get("faults").random()
    assert first != Streams(8).get("durations").random()
    assert first != Streams(7).child("inst1").get("durations").random()
    assert Streams(7).int_seed("cpsat") == Streams(7).int_seed("cpsat") < 2**31


def test_stable_hash_and_seed_validation() -> None:
    assert stable_hash("durations") == stable_hash("durations") != stable_hash("faults")
    with pytest.raises(ValueError):
        Streams(-1)


def test_canonical_json_ignores_ordering() -> None:
    assert canonical_json({"b": {3, 1}, "a": (1, 2)}) == canonical_json({"a": [1, 2], "b": frozenset({1, 3})})
    assert sha256_of({"x": 0.1 + 0.2}) == sha256_of({"x": 0.3})


def test_trace_hash_excludes_volatile_fields() -> None:
    one, two = EpisodeTrace(episode_id="e"), EpisodeTrace(episode_id="e")
    one.emit("action", 10, volatile={"wall_ms": 1.5}, step=0)
    two.emit("action", 10, volatile={"wall_ms": 9.0}, step=0)
    assert one.trace_hash() == two.trace_hash()
    two.emit("action", 20, step=1)
    assert one.trace_hash() != two.trace_hash()
    assert two.count("action") == 2
