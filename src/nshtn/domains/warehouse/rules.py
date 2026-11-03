"""Warehouse custody and safety rules (stub subset).

W1, W3 and W5 are three of the five rules in the Further Work Proposal (§5.1);
W6 is a stub-only consolidation rule. Each is a named function carrying its id.
"""

from __future__ import annotations

from nshtn.core.actions import GroundAction
from nshtn.core.rules import RuleContext, RuleRegistry
from nshtn.core.state import State

RULES = RuleRegistry("warehouse")


@RULES.rule("W1", checks=(5,), shield=True)
def w1_reservation(state: State, act: GroundAction | None, ctx: RuleContext) -> str | None:
    """Stock reserved for one order is not used for another unless released first."""
    if act is None or act.name not in ("reserve", "pick"):
        return None
    item, order = (act.args[0], act.args[1]) if act.name == "reserve" else (act.args[1], act.args[3])
    others = sorted(a[2] for a in state.facts_of("reserved") if a[1] == item and a[2] != order)
    return f"{item} is reserved for {others[0]}, not {order}" if others else None


@RULES.rule("W3", checks=(5,), shield=True)
def w3_payload(state: State, act: GroundAction | None, ctx: RuleContext) -> str | None:
    """A robot never carries more items than its payload limit."""
    if act is None or act.name != "pick":
        return None
    robot = act.args[0]
    load = state.fluent("load", robot, default=0)
    capacity = state.fluent("capacity", robot, default=ctx.params.get("robot_capacity", 1))
    assert isinstance(load, int | float) and isinstance(capacity, int | float)
    return f"{robot} is full ({load}/{capacity})" if load + 1 > capacity else None


@RULES.rule("W5", checks=(5, 7))
def w5_ship_verified(state: State, act: GroundAction | None, ctx: RuleContext) -> str | None:
    """An order ships only after scan and weight verification."""
    if act is None or act.name != "dispatch":
        return None
    order = act.args[0]
    return None if ("verified", order) in state.facts else f"{order} is not verified"


@RULES.rule("W6", checks=(5, 6))
def w6_order_complete(state: State, act: GroundAction | None, ctx: RuleContext) -> str | None:
    """An order is packed only when every line has been delivered to the station."""
    if act is None or act.name not in ("pack", "fetch_all"):
        return None
    order = act.args[0]
    missing = sorted(
        a[1] for a in state.facts_of("for_order") if a[2] == order and ("delivered", a[1], order) not in state.facts
    )
    return f"{order} still misses {', '.join(missing)}" if missing else None
