"""Domain B with random durations and shipping deadlines (v3.3).

The model is v4's (``repair.py``): the same actions, rules, repair-only actions and families
W1 to W4. New: durations are drawn from the configured distributions, a robot, a station or a
worker does one thing at a time, every order has a truck to catch, and the disruption comes
at a moment of the running schedule instead of at a position in the plan.
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np

from nshtn.core.planner import PlanStep
from nshtn.core.state import Atom, State
from nshtn.core.tasks import TaskInstance
from nshtn.domains.timed import Instance, TimedDomain
from nshtn.domains.warehouse.domain import WarehouseConfig
from nshtn.domains.warehouse.generator import load
from nshtn.domains.warehouse.repair import BIN, FAMILIES, build_domain_v4, initial_state


def _instance(cfg: WarehouseConfig, seed: int) -> Instance:
    state, network, _ = initial_state(cfg, seed)
    return Instance(state, network)


def deliverables(state: State) -> dict[Atom, str]:
    return {("dispatched", o): "truck" for o, t in state.objects.items() if t == "order"}


def disrupt(
    family: str, done: Sequence[PlanStep], later: Sequence[PlanStep], state: State, rng: np.random.Generator
) -> tuple[State, str] | None:
    def one(options: Sequence[str]) -> str:
        return options[int(rng.integers(len(options)))]

    if family == "W1":  # the item of a line not yet started is found in the overflow bin
        started = {s.action.args[0] for s in done if s.action.name == "reserve"}
        started |= {s.action.args[1] for s in done if s.action.name in ("pick", "drop")}
        items = sorted({s.action.args[1] for s in later if s.action.name == "pick"} - started)
        if items:
            item = one(items)
            shelf = next(a[2] for a in state.facts_of("item_at") if a[1] == item)
            return state.with_facts(delete=[("item_at", item, shelf)], add=[("item_at", item, BIN)]), item
    if family == "W2":  # the label of an order that is verified and not yet dispatched
        waiting = {s.action.args[0] for s in later if s.action.name == "dispatch"}
        orders = sorted(waiting & {s.action.args[0] for s in done if s.action.name == "verify"})
        if orders:
            order = one(orders)
            return state.with_facts(delete=[("label_ok", order)]), order
    if family == "W3" and any(s.action.name in ("move", "pick", "drop") for s in later):
        return state.with_facts(delete=state.facts_of("robot_ok")), "fleet"
    if family == "W4":
        stations = sorted({s.action.args[1] for s in later if s.action.name in ("pack", "verify")})
        if stations:
            station = one(stations)
            return state.with_facts(delete=[("station_up", station)]), station
    return None


def focus(task: TaskInstance, state: State) -> dict[str, frozenset[str]]:
    orders = {x for x in task.args if state.objects.get(x) == "order"}
    items = {x for x in task.args if state.objects.get(x) == "item"}
    items |= {a[1] for a in state.facts_of("for_order") if a[2] in orders and not items}
    return {"order": frozenset(orders), "item": frozenset(items)}


def timed(cfg: WarehouseConfig | None = None) -> TimedDomain:
    wh = cfg or load().cfg
    return TimedDomain(
        name="warehouse",
        domain=build_domain_v4(wh),
        unguarded=build_domain_v4(wh, guards=False),
        instance=lambda seed: _instance(wh, seed),
        deliverables=deliverables,
        slack_s={k: (r.min, r.max) for k, r in wh.slack_s.items()},
        disrupt=disrupt,
        families=FAMILIES,
        must_stop=frozenset(),
        exclusive=frozenset({"robot", "station", "worker"}),
        symmetric=("worker",),
        focus=focus,
        d_max=wh.d_max,
    )
