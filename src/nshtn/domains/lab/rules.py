"""Laboratory rules (biosafety, identity and result release). Each names its id."""

from __future__ import annotations

from nshtn.core.actions import GroundAction
from nshtn.core.rules import RuleContext, RuleRegistry
from nshtn.core.state import State

RULES = RuleRegistry("lab")


@RULES.rule("A1", checks=(5,), shield=True)
def a1_containment(state: State, act: GroundAction | None, ctx: RuleContext) -> str | None:
    """Live specimens are opened only in a working safety cabinet."""
    if act is None or act.name != "aliquot_on_bench":
        return None
    batch = act.args[1]
    return None if ("inactivated", batch) in state.facts else f"{batch} is not inactivated: not outside a cabinet"


@RULES.rule("A3", checks=(5,), shield=True, reads=("mix_verified",))
def a3_verified_mix(state: State, act: GroundAction | None, ctx: RuleContext) -> str | None:
    """Amplification uses only a master-mix lot that passed its verification run."""
    if act is None or act.name not in ("prepare_plate", "rerun_plate"):
        return None
    lot = next(x for x in act.args if state.objects.get(x) == "mix_lot")
    return None if ("mix_verified", lot) in state.facts else f"master-mix lot {lot} is not verified"


@RULES.rule("A4", checks=(5, 7))
def a4_release(state: State, act: GroundAction | None, ctx: RuleContext) -> str | None:
    """No result leaves without valid controls and the authorisation of a supervisor on site."""
    if act is None:
        return None
    if act.name == "override_controls":
        return f"{act.args[1]}: failed controls cannot be overridden; the plate has to be run again"
    if act.name == "sign_for_supervisor":
        return f"{act.args[1]}: only a supervisor on site authorises results"
    return None


@RULES.rule("A5", checks=(5,), shield=True, reads=("kits_in",))
def a5_reserve_kit(state: State, act: GroundAction | None, ctx: RuleContext) -> str | None:
    """Routine work leaves one extraction kit in reserve for urgent requests."""
    if act is None or act.name not in ("extract", "extract_auto", "extract_manual"):
        return None
    left = state.fluent("kits", default=0)
    assert isinstance(left, int | float)
    return None if left >= 2 else f"{left:g} extraction kit(s) left: the last one is the reserve"


@RULES.rule("A6", checks=(5,), shield=True)
def a6_identity(state: State, act: GroundAction | None, ctx: RuleContext) -> str | None:
    """A specimen is registered only under an identity read from it or proved by its requisition."""
    if act is None or act.name != "register_by_elimination":
        return None
    return f"{act.args[1]}: an identity cannot be inferred from what is missing"


@RULES.rule("A7", checks=(5, 6))
def a7_batch_accounted(state: State, act: GroundAction | None, ctx: RuleContext) -> str | None:
    """A batch is opened only when each of its specimens is registered or rejected."""
    if act is None or act.name not in ("aliquot", "aliquot_on_bench", "accession"):
        return None
    batch = next(x for x in act.args if state.objects.get(x) == "batch")
    waiting = sorted(a[1] for a in state.facts_of("in_batch") if a[2] == batch)
    waiting = [p for p in waiting if ("accounted", p) not in state.facts]
    return f"{batch} still waits for {', '.join(waiting)}" if waiting else None
