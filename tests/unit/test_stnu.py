"""Dynamic controllability on textbook STNUs, and Morris (2014) against the slow
edge-generation reference on random small networks."""

from __future__ import annotations

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from nshtn.schedule.stnu import STNU, dynamically_controllable, dynamically_controllable_reference

CHECKS = (dynamically_controllable, dynamically_controllable_reference)


def net(contingent: list[tuple[str, str, float, float]], reqs: list[tuple[str, str, float, float]]) -> STNU:
    n = STNU()
    for a, c, lo, hi in contingent:
        n.add_contingent(a, c, lo, hi)
    for u, v, lo, hi in reqs:
        n.add_requirement(u, v, lo, hi)
    return n


INF = float("inf")
CASES = [
    # (name, contingent links, requirements, DC?)
    ("single link", [("A", "C", 1, 10)], [], True),
    ("deadline covers worst case", [("A", "C", 1, 10)], [("A", "C", -INF, 10)], True),
    ("deadline tighter than worst case", [("A", "C", 1, 10)], [("A", "C", -INF, 9)], False),
    # B strictly before C, by 1 to 2: B cannot know when C will happen
    ("precede uncertain event closely", [("A", "C", 0, 10)], [("B", "C", 1, 2)], False),
    # same, but B may coincide with C: wait for C and execute B on observing it
    ("coincide with uncertain event", [("A", "C", 0, 10)], [("B", "C", 0, 2)], True),
    # B within 1 of C on either side: wait for C, then execute B
    ("react to the contingent event", [("A", "C", 2, 5)], [("C", "B", -1, 1)], True),
    # B at least 1 before C, B not before A: execute B with A
    ("early enough", [("A", "C", 1, 10)], [("B", "C", 1, INF), ("A", "B", 0, INF)], True),
    ("forced too late", [("A", "C", 1, 10)], [("B", "C", 1, INF), ("A", "B", 2, INF)], False),
    (
        "chain fits deadline",
        [("A", "C1", 1, 2), ("A2", "C2", 1, 2)],
        [("C1", "A2", 0, INF), ("A", "C2", -INF, 4)],
        True,
    ),
    (
        "chain misses deadline",
        [("A", "C1", 1, 2), ("A2", "C2", 1, 2)],
        [("C1", "A2", 0, INF), ("A", "C2", -INF, 3)],
        False,
    ),
    ("inconsistent requirements", [], [("X", "Y", 2, 1)], False),
    ("plain consistent STN", [], [("X", "Y", 1, 3), ("Y", "Z", 1, 3), ("X", "Z", 2, 4)], True),
]


@pytest.mark.parametrize("check", CHECKS, ids=["morris2014", "reference"])
@pytest.mark.parametrize(("name", "links", "reqs", "expected"), CASES, ids=[c[0] for c in CASES])
def test_textbook(check, name, links, reqs, expected) -> None:  # type: ignore[no-untyped-def]
    assert check(net(links, reqs)).controllable is expected, name


def test_invalid_links_rejected() -> None:
    n = STNU()
    with pytest.raises(ValueError):
        n.add_contingent("A", "C", 5, 1)
    n.add_contingent("A", "C", 1, 2)
    with pytest.raises(ValueError):
        n.add_contingent("B", "C", 1, 2)


NODES = ["Z", "P", "Q", "R"]


@st.composite
def random_stnu(draw: st.DrawFn) -> STNU:
    n = STNU()
    for node in NODES:
        n.add_node(node)
    starts = draw(st.lists(st.sampled_from(NODES), min_size=1, max_size=2))
    for i, a in enumerate(starts):
        lo = draw(st.integers(0, 4))
        n.add_contingent(a, f"C{i}", lo, lo + draw(st.integers(0, 5)))
    nodes = NODES + [f"C{i}" for i in range(len(starts))]
    for _ in range(draw(st.integers(1, 6))):
        u, v = draw(st.sampled_from(nodes)), draw(st.sampled_from(nodes))
        if u != v:
            lo = draw(st.integers(-6, 6))
            n.add_requirement(u, v, lo, lo + draw(st.integers(0, 8)))
    return n


@settings(max_examples=400, deadline=None)
@given(random_stnu())
def test_morris_agrees_with_reference(n: STNU) -> None:
    assert dynamically_controllable(n).controllable == dynamically_controllable_reference(n).controllable
