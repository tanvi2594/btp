"""Simple Temporal Networks with Uncertainty and their dynamic-controllability check.

An STNU has controllable timepoints, requirement edges ``lo <= v - u <= hi`` and
contingent links ``(a, x, y, c)``: once ``a`` is executed, the environment chooses
``c - a`` in ``[x, y]``. It is dynamically controllable (DC) when a dispatcher can
schedule the controllable timepoints, reacting only to contingent events already
observed, so that every requirement holds whatever durations the environment picks.

``dynamically_controllable`` is Morris's O(N^3) algorithm (Morris 2014, "Dynamic
controllability and dispatchability relationships", CPAIOR). It back-propagates from
every node with incoming negative edges along non-negative edges, adding the derived
non-negative edges, and fails on a negative cycle (a recursive call meeting itself).

``dynamically_controllable_reference`` applies the Morris-Muscettola edge-generation
rules (no-case, upper-case, lower-case, cross-case, label removal) to a fixpoint and
then looks for a negative cycle in the AllMax projection (ordinary and upper-case
edges). It is exponential-free but slow; it exists to cross-check the fast algorithm
on small random networks in the tests.

Distance-graph convention: an edge ``u -> v`` with weight ``w`` means ``v - u <= w``.
"""

from __future__ import annotations

import heapq
import itertools
from dataclasses import dataclass, field
from typing import Any

INF = float("inf")


@dataclass(frozen=True)
class ContingentLink:
    start: str
    lo: float
    hi: float
    end: str


@dataclass
class STNU:
    nodes: set[str] = field(default_factory=set)
    requirements: dict[tuple[str, str], float] = field(default_factory=dict)  # (u, v) -> w : v - u <= w
    contingent: list[ContingentLink] = field(default_factory=list)

    def add_node(self, node: str) -> None:
        self.nodes.add(node)

    def add_requirement(self, u: str, v: str, lo: float = -INF, hi: float = INF) -> None:
        """lo <= v - u <= hi."""
        self.nodes |= {u, v}
        if hi < INF:
            self._tighten(u, v, hi)
        if lo > -INF:
            self._tighten(v, u, -lo)

    def _tighten(self, u: str, v: str, w: float) -> None:
        if w < self.requirements.get((u, v), INF):
            self.requirements[(u, v)] = w

    def add_contingent(self, start: str, end: str, lo: float, hi: float) -> None:
        if not 0 <= lo <= hi:
            raise ValueError(f"contingent link {start}->{end} needs 0 <= lo <= hi, got [{lo}, {hi}]")
        if any(c.end == end for c in self.contingent):
            raise ValueError(f"{end} is already the end of a contingent link")
        self.nodes |= {start, end}
        self.contingent.append(ContingentLink(start, lo, hi, end))

    @property
    def contingent_ends(self) -> set[str]:
        return {c.end for c in self.contingent}


@dataclass(frozen=True)
class DCResult:
    controllable: bool
    reason: str = ""
    derived_edges: int = 0


# ---- Morris 2014 -------------------------------------------------------------------------


@dataclass(frozen=True)
class _Edge:
    start: str
    end: str
    weight: float
    kind: str  # "ord" | "lc" | "uc"
    link: int = -1  # contingent link index for "lc"/"uc"


class _Morris:
    def __init__(self, net: STNU) -> None:
        self.in_edges: dict[str, list[_Edge]] = {n: [] for n in net.nodes}
        for (u, v), w in net.requirements.items():
            self._add(_Edge(u, v, w, "ord"))
        for i, c in enumerate(net.contingent):
            self._add(_Edge(c.start, c.end, c.hi, "ord"))
            self._add(_Edge(c.end, c.start, -c.lo, "ord"))
            self._add(_Edge(c.start, c.end, c.lo, "lc", i))
            self._add(_Edge(c.end, c.start, -c.hi, "uc", i))
        self.negative_nodes = sorted(n for n, es in self.in_edges.items() if any(e.weight < 0 for e in es))
        self.finished: set[str] = set()
        self.active: set[str] = set()
        self.derived = 0
        self.failure = ""

    def _add(self, e: _Edge) -> None:
        self.in_edges[e.end].append(e)

    def run(self) -> DCResult:
        for node in self.negative_nodes:
            if not self.backprop(node):
                return DCResult(False, self.failure, self.derived)
        return DCResult(True, derived_edges=self.derived)

    def backprop(self, source: str) -> bool:
        if source in self.active:
            self.failure = f"negative cycle through {source}"
            return False
        if source in self.finished:
            return True
        self.active.add(source)
        initial = [e for e in self.in_edges[source] if e.weight < 0]
        new_edges: dict[str, float] = {}
        for first in initial:
            # one propagation per initial edge, so the lower-case edge of the same
            # contingent link as an initial upper-case edge can be recognised as unusable
            banned_link = first.link if first.kind == "uc" else -1
            distance: dict[str, float] = {source: 0.0, first.start: first.weight}
            queue: list[tuple[float, str]] = [(first.weight, first.start)]
            done: set[str] = set()
            while queue:
                d, u = heapq.heappop(queue)
                if u in done or d > distance.get(u, INF):
                    continue
                done.add(u)
                if d >= 0:
                    if u != source and d < new_edges.get(u, INF):
                        new_edges[u] = d
                    continue
                if u == source:  # negative path back to the source: inconsistent
                    self.failure = f"negative cycle through {source}"
                    self.active.discard(source)
                    return False
                if u in self.in_edges and any(e.weight < 0 for e in self.in_edges[u]) and not self.backprop(u):
                    self.active.discard(source)
                    return False
                for e in self.in_edges[u]:
                    if e.weight < 0:
                        continue
                    if e.kind == "lc" and e.link == banned_link:
                        continue
                    nd = d + e.weight
                    if nd < distance.get(e.start, INF):
                        distance[e.start] = nd
                        heapq.heappush(queue, (nd, e.start))
        for u, w in new_edges.items():
            self._add(_Edge(u, source, w, "ord"))
            self.derived += 1
        self.active.discard(source)
        self.finished.add(source)
        return True


def dynamically_controllable(net: STNU) -> DCResult:
    """Morris (2014) cubic-time DC check."""
    return _Morris(net).run()


# ---- reference: Morris-Muscettola reductions to a fixpoint ----------------------------------


def dynamically_controllable_reference(net: STNU, max_rounds: int = 10_000) -> DCResult:
    """Slow reference DC check by edge generation to a fixpoint (small networks only)."""
    links = net.contingent
    lo_of = {c.end: c.lo for c in links}
    ordinary: dict[tuple[str, str], float] = {}
    upper: dict[tuple[str, str, str], float] = {}  # (from, to, label=contingent end) -> weight

    def tighten(table: dict[Any, float], key: tuple[str, ...], w: float) -> bool:
        if w < table.get(key, INF):
            table[key] = w
            return True
        return False

    for edge, weight in net.requirements.items():
        tighten(ordinary, edge, weight)
    for c in links:
        tighten(ordinary, (c.start, c.end), c.hi)
        tighten(ordinary, (c.end, c.start), -c.lo)
        tighten(upper, (c.end, c.start, c.end), -c.hi)
    lower = [(c.start, c.end, c.lo) for c in links]  # (from, to=end, weight); label = end

    for _ in range(max_rounds):
        changed = False
        ord_items = list(ordinary.items())
        up_items = list(upper.items())
        # no-case: x -u-> y -v-> z (self-loops kept: a negative one is the inconsistency)
        for (x, y), u in ord_items:
            for (y2, z), v in ord_items:
                if y == y2:
                    changed |= tighten(ordinary, (x, z), u + v)
        # upper-case: x -u-> y -C:v-> a  =>  x -C:u+v-> a
        for (x, y), u in ord_items:
            for (y2, a, label), uv in up_items:
                if y == y2:
                    changed |= tighten(upper, (x, a, label), u + uv)
        # lower-case: a -c:x-> c -v-> d (v < 0)  =>  a -x+v-> d
        # cross-case: a -c:x-> c -B:v-> d (v < 0, B != c)  =>  a -B:x+v-> d
        for act, end, lo in lower:
            for (src, dst), w in ord_items:
                if src == end and w < 0:
                    changed |= tighten(ordinary, (act, dst), lo + w)
            for (src, dst, lbl), w in up_items:
                if src == end and w < 0 and lbl != end:
                    changed |= tighten(upper, (act, dst, lbl), lo + w)
        # label removal: b -C:v-> a with v >= -lo(C)  =>  b -v-> a
        for (src, dst, lbl), w in up_items:
            if w >= -lo_of[lbl]:
                changed |= tighten(ordinary, (src, dst), w)
        if _negative_cycle(net.nodes, list(ordinary.items()) + [((b, a), v) for (b, a, _), v in upper.items()]):
            return DCResult(False, "negative cycle in the AllMax projection")
        if not changed:
            return DCResult(True)
    raise RuntimeError("reference DC check did not converge")


def _negative_cycle(nodes: set[str], edges: list[tuple[tuple[str, str], float]]) -> bool:
    dist = dict.fromkeys(nodes, 0.0)
    for _ in itertools.repeat(None, len(nodes)):
        changed = False
        for (u, v), w in edges:
            if dist[u] + w < dist[v] - 1e-9:
                dist[v] = dist[u] + w
                changed = True
        if not changed:
            return False
    return True
