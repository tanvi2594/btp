"""Minimum ground times implied by the task network and the median durations.

The generator schedules each departure no earlier than the larger of the configured
minimum turnaround and this critical path, so that a nominal bank is feasible on paper
and lateness comes from inbound delays and equipment contention, not from the two
placeholders disagreeing (REPORTS.md, M3). Both values are reported by the generator.

For each aircraft type, one visit is planned alone on its preferred stand, and the
longest path through the plan (network and causal edges, unit bookkeeping ignored,
median durations) is measured:
- ``turn``: from on-block to pushback for an arriving aircraft;
- ``originate``: from the start of the bank to pushback for an aircraft parked overnight.
"""

from __future__ import annotations

from dataclasses import dataclass

from nshtn.core.planner import deorder, plan
from nshtn.core.state import State
from nshtn.domains.apron.config import ApronConfig
from nshtn.domains.apron.domain import build_domain
from nshtn.domains.apron.model import ApronModel

UNIT_FACTS = frozenset({"unit_at", "unit_free", "unit_attached", "unit_uses"})
FAR = 10**7  # a time no constraint reaches


@dataclass(frozen=True)
class GroundTimes:
    turn_s: int
    originate_s: int


_CACHE: dict[int, dict[str, GroundTimes]] = {}


def _visit_state(cfg: ApronConfig, type_id: str, overnight: bool) -> State:
    from nshtn.domains.apron.generator import _static  # the generator imports this module lazily

    objects, facts, fluents = _static(cfg)
    stand = ApronModel(cfg).stand_preference(type_id)[0]
    handler = next(a.handler for a in cfg.traffic.airlines if type_id in a.type_mix)
    v, c = "VMIN", "CMIN"
    objects |= {v: "visit", c: "crew"}
    facts += [
        ("visit_type", v, type_id),
        ("handled_by", v, handler),
        ("has_outbound", v),
        ("paired", v, c),
        ("crew_cat3b", c),
        ("pending_turn", v),
        ("pending_crew", v),
        ("pending_tsat", v),
        ("hold_door_clear", v),
        ("prm_ok", v),
    ]
    start = cfg.traffic.start_s
    lf = cfg.traffic.load_factor
    pax = round(cfg.type(type_id).seats * (lf.min + lf.max) / 2)  # a typical load: rate-based durations need it
    fluents |= {
        ("sibt", v): start,
        ("sobt", v): FAR,
        ("start", v): start,
        ("tobt", v): FAR,
        ("tsat", v): FAR,
        ("offblock_deadline", v): FAR,
        ("max_offblock", c): FAR,
        ("pax", v): pax,
        ("pax_final", v): pax,
        ("noshow_bags", v): 0,
    }
    if overnight:
        facts += [
            ("assigned_stand", v, stand),
            ("ac_on_stand", v, stand),
            ("on_blocks", v),
            ("engines_off", v),
            ("beacon_off", v),
            ("chocks_in", v),
            ("cones_placed", v),
            ("deboarded", v),
            ("unloaded", v),
        ]
        facts.remove(("stand_free", stand))
    else:
        facts.append(("pending_stand", v))
    return State.build(objects, facts, fluents, time=start)


def _critical_path(cfg: ApronConfig, type_id: str, overnight: bool) -> int:
    from nshtn.domains.apron.generator import network

    domain = build_domain(cfg)
    state = _visit_state(cfg, type_id, overnight)
    result = plan(
        domain, state, network(), d_max=cfg.environment.planner.d_max, node_budget=cfg.environment.planner.node_budget
    )
    if not result.ok or result.plan is None:
        raise RuntimeError(f"cannot plan a lone {type_id} turnaround: {result.failure}")
    steps = result.plan.steps
    edges = {(i, s.index) for s in steps for i in s.after} | deorder(domain, [s.action for s in steps], UNIT_FACTS)
    preds: dict[int, list[int]] = {s.index: [] for s in steps}
    for i, j in edges:
        preds[j].append(i)
    start: dict[int, int] = {}
    end: dict[int, int] = {}
    for s in steps:
        start[s.index] = max((end[i] for i in preds[s.index]), default=0)
        end[s.index] = start[s.index] + round(domain.duration(s.action, state).median_s)
    push = next(s.index for s in steps if s.action.name == "pushback")
    if overnight:
        return start[push]
    on_block = next(s.index for s in steps if s.action.name == "on_block")
    return start[push] - start[on_block]


def ground_times(cfg: ApronConfig) -> dict[str, GroundTimes]:
    """Critical-path ground times per aircraft type (cached per config object)."""
    key = id(cfg)
    if key not in _CACHE:
        _CACHE[key] = {
            t.id: GroundTimes(_critical_path(cfg, t.id, False), _critical_path(cfg, t.id, True))
            for t in cfg.aircraft_types.types
        }
    return _CACHE[key]
