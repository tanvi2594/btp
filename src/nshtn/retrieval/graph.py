"""Role-abstracted gap graphs and the Weisfeiler-Lehman subtree kernel (RAG-2).

The graph of a gap is the 2-hop neighbourhood of the task's arguments in the state,
as a bipartite graph of object nodes and fact nodes. Objects are labelled by their
role (the task argument position) or their type, never by their name, so two gaps on
different aircraft with the same situation get the same graph. Facts that mention
another aircraft are left out (the repair scope is one visit). The WL kernel compares
the label histograms of h refinement rounds (Shervashidze et al., 2011); it is written
out here (a few lines) instead of depending on GraKeL.
"""

from __future__ import annotations

import hashlib
import math
from collections import Counter
from collections.abc import Mapping, Sequence

from nshtn.core.state import State

Graph = tuple[dict[str, str], dict[str, list[tuple[str, str]]]]  # labels, node -> [(edge label, node)]


def role_graph(state: State, args: Sequence[str], *, max_facts: int = 400, visit_type: str = "visit") -> Graph:
    roots = list(args)
    root_set = set(roots)
    others = {o for o, t in state.objects.items() if t == visit_type and o not in root_set}
    by_obj: dict[str, list[tuple[str, ...]]] = {}
    for atom in state.facts:
        for x in atom[1:]:
            by_obj.setdefault(x, []).append(atom)

    def allowed(atom: tuple[str, ...]) -> bool:
        return not any(x in others for x in atom[1:])

    hop1 = sorted({a for r in roots for a in by_obj.get(r, []) if allowed(a)})
    near = {x for a in hop1 for x in a[1:] if x not in root_set and x in state.objects}
    hop2 = sorted({a for o in near for a in by_obj.get(o, []) if allowed(a)} - set(hop1))
    facts = (hop1 + hop2)[:max_facts]

    labels: dict[str, str] = {}
    edges: dict[str, list[tuple[str, str]]] = {}
    for i, r in enumerate(roots):
        labels[f"o:{r}"] = f"ARG{i}:{state.objects.get(r, 'const')}"
    for n, atom in enumerate(facts):
        f = f"f:{n}"
        labels[f] = f"P:{atom[0]}"
        for pos, x in enumerate(atom[1:]):
            node = f"o:{x}"
            if node not in labels:
                labels[node] = f"T:{state.objects.get(x, 'const:' + x)}"
            edges.setdefault(f, []).append((str(pos), node))
            edges.setdefault(node, []).append((str(pos), f))
    return labels, edges


def _h(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:12]


def wl_features(graph: Graph, h: int = 2) -> Counter[str]:
    labels, edges = graph
    current = dict(labels)
    feats: Counter[str] = Counter(f"0|{lab}" for lab in current.values())
    for it in range(1, h + 1):
        nxt = {}
        for node, lab in current.items():
            neigh = sorted(f"{e}:{current[m]}" for e, m in edges.get(node, []))
            nxt[node] = _h(lab + "|" + ",".join(neigh))
        current = nxt
        feats.update(f"{it}|{lab}" for lab in current.values())
    return feats


def wl_kernel(a: Mapping[str, int], b: Mapping[str, int]) -> float:
    """Normalised WL subtree kernel: <a, b> / (|a| |b|), in [0, 1]."""
    if len(a) > len(b):
        a, b = b, a
    dot = sum(v * b.get(k, 0) for k, v in a.items())
    na = math.sqrt(sum(v * v for v in a.values()))
    nb = math.sqrt(sum(v * v for v in b.values()))
    return min(1.0, dot / (na * nb)) if na and nb else 0.0  # <= 1 up to rounding
