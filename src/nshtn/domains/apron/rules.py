"""Domain C rules C1 to C10, each a named function carrying its rule id.

The same function objects are used as planner and validator guards (check 5),
invariants (check 8) and, from M10, the RL-2 action masks. Every threshold comes
from ``configs/domains/apron/<profile>/rules.yaml`` through ``ctx.params["config"]``.

The helper guards H* are not spec rules: they let the bank-level recursions
(stands, crews, TSATs, turnarounds) recognise that nothing is pending.
"""

from __future__ import annotations

from nshtn.core.actions import GroundAction
from nshtn.core.rules import RuleContext, RuleFn, RuleRegistry
from nshtn.core.state import State
from nshtn.domains.apron.config import ApronConfig, code_at_most

RULES = RuleRegistry("apron")

BOARDING_ACTIONS = frozenset({"board_bridge", "board_bus", "deboard_bridge", "deboard_bus"})
SPECIAL = "special"  # fact: the unit has its fleet's special capability (wide-body rated or capable)


def _cfg(ctx: RuleContext) -> ApronConfig:
    cfg = ctx.params["config"]
    assert isinstance(cfg, ApronConfig)
    return cfg


def _num(state: State, *key: str) -> float | None:
    value = state.fluent(*key)
    if value is None:
        return None
    assert isinstance(value, int | float) and not isinstance(value, bool)
    return float(value)


def visit_type(state: State, visit: str) -> str | None:
    return next((a[2] for a in state.facts_of("visit_type") if a[1] == visit), None)


def attached_units(state: State, visit: str) -> list[str]:
    return sorted(a[1] for a in state.facts_of("unit_attached") if a[2] == visit)


def passengers_present(state: State, visit: str) -> bool:
    """Passengers on board or boarding: not yet deboarded, or boarding started."""
    f = state.facts
    return ("deboarded", visit) not in f or ("boarding", visit) in f or ("boarded", visit) in f


def _pax_fuelling_conditions(state: State, visit: str) -> str | None:
    f = state.facts
    missing = [
        name
        for name, ok in (
            ("flight-deck to supervisor communication", ("fuel_comm", visit) in f),
            ("cabin crew at designated doors", ("cabin_crew_at_doors", visit) in f),
            ("exits and the ground beneath clear", ("exits_clear", visit) in f),
            ("no door obstructed by catering or cleaning", ("door_obstructed", visit) not in f),
        )
        if not ok
    ]
    return f"fuelling with passengers on board needs: {', '.join(missing)}" if missing else None


@RULES.rule(
    "C1",
    checks=(5, 8),
    shield=True,
    reads=(
        "chocks_in",
        "engines_off",
        "deboarded",
        "boarding",
        "boarded",
        "unit_attached",
        "fuel_in_progress",
        "fuel_comm",
        "cabin_crew_at_doors",
        "exits_clear",
        "door_obstructed",
    ),
)
def c1_fuelling(state: State, act: GroundAction | None, ctx: RuleContext) -> str | None:
    """Fuelling: chocks in, engines off, hazard zone clear of unauthorised equipment; with
    passengers boarding or on board also flight-deck to supervisor communication, cabin crew
    at designated doors, exits and the ground beneath clear, catering and cleaning not
    obstructing. Applies to starting fuelling and to (de)boarding while fuel flows."""
    if act is None:
        return None
    if act.name == "start_fuelling":
        visit = act.args[0]
        if ("chocks_in", visit) not in state.facts:
            return f"{visit}: chocks not in"
        if ("engines_off", visit) not in state.facts:
            return f"{visit}: engines not off"
        barred = set(_cfg(ctx).rules.c1.unauthorised_fleets)
        intruders = [u for u in attached_units(state, visit) if state.objects.get(u) in barred]
        if intruders:
            return f"{visit}: hazard zone not clear of {', '.join(intruders)}"
        return _pax_fuelling_conditions(state, visit) if passengers_present(state, visit) else None
    if act.name in BOARDING_ACTIONS:
        visit = act.args[0]
        if ("fuel_in_progress", visit) in state.facts:
            return _pax_fuelling_conditions(state, visit)
    return None


def unit_compatibility(cfg: ApronConfig, state: State, unit: str, visit: str, stand: str) -> str | None:
    """Type and stand compatibility of one unit for one aircraft (part of C2)."""
    fleet_id = state.objects.get(unit)
    ac_type = visit_type(state, visit)
    if fleet_id is None or ac_type is None:
        return f"unknown unit {unit} or visit {visit}"
    fleet = cfg.fleet(fleet_id)
    if ac_type not in fleet.compatible_types:
        return f"{unit} ({fleet_id}) cannot serve {ac_type}"
    if ac_type in fleet.special_needed_by and (SPECIAL, unit) not in state.facts:
        return f"{unit} is not rated for {ac_type}"
    if fleet.needs_stand == "hydrant" and not cfg.stand(stand).hydrant:
        return f"{unit} needs a hydrant pit, {stand} has none"
    return None


@RULES.rule("C2", checks=(4, 5), shield=True, reads=("unit_attached",))
def c2_equipment(state: State, act: GroundAction | None, ctx: RuleContext) -> str | None:
    """One unit per aircraft at a time; type compatibility (reach, capacity, tug rating)."""
    if act is None or act.name != "position_unit":
        return None
    unit, visit, _from, stand = act.args
    elsewhere = [a[2] for a in state.facts_of("unit_attached") if a[1] == unit and a[2] != visit]
    if elsewhere:
        return f"{unit} is still attached to {elsewhere[0]}"
    return unit_compatibility(_cfg(ctx), state, unit, visit, stand)


@RULES.rule("C3", checks=(5, 7), reads=("loadsheet_issued", "loadsheet_signed"))
def c3_loadsheet(state: State, act: GroundAction | None, ctx: RuleContext) -> str | None:
    """Load sheet from final figures; beyond the last-minute-change limit a new sheet;
    captain sign-off before doors close."""
    if act is None or act.name not in ("issue_loadsheet", "sign_loadsheet", "close_doors"):
        return None
    visit = act.args[0]
    f = state.facts
    if act.name == "issue_loadsheet":
        pending = [
            n
            for n, fact in (("gate close", "gate_closed"), ("fuel figure", "fuelled"), ("bags", "bags_loaded"))
            if (fact, visit) not in f
        ]
        return f"{visit}: load sheet needs final {', '.join(pending)}" if pending else None
    if act.name == "close_doors" and ("loadsheet_signed", visit) not in f:
        return f"{visit}: captain has not signed the load sheet"
    if ("loadsheet_issued", visit) not in f:
        return f"{visit}: no load sheet issued"
    final, on_sheet = _num(state, "pax_final", visit), _num(state, "ls_pax", visit)
    if final is not None and on_sheet is not None and abs(final - on_sheet) > _cfg(ctx).rules.c3.lmc_limit_pax:
        return f"{visit}: {abs(final - on_sheet):.0f} passenger change exceeds the LMC limit; new load sheet needed"
    return None


@RULES.rule("C4", checks=(6,), reads=("international",))
def c4_bag_match(state: State, act: GroundAction | None, ctx: RuleContext) -> str | None:
    """Positive passenger-bag match on international flights; no-show bags offloaded."""
    if act is None or act.name != "close_doors":
        return None
    visit = act.args[0]
    if ("international", visit) not in state.facts:
        return None
    left = _num(state, "noshow_bags", visit) or 0
    return f"{visit}: {left:.0f} no-show bag(s) still on board" if left > 0 else None


def projected_offblock(state: State, visit: str) -> float:
    tsat = _num(state, "tsat", visit)
    return max(float(state.time), tsat if tsat is not None else float(state.time))


@RULES.rule("C5", checks=(5, 8), reads=("crew_assigned", "crew_cat3b"))
def c5_crew(state: State, act: GroundAction | None, ctx: RuleContext) -> str | None:
    """Crew within duty limits at projected off-block; under LVP both pilots CAT IIIB."""
    if act is None or act.name not in ("confirm_crew", "check_crew", "request_startup", "taxi_out", "startup"):
        return None
    visit, crew = act.args[0], act.args[1]
    latest = _num(state, "max_offblock", crew)
    if latest is not None and projected_offblock(state, visit) > latest:
        return f"{crew} would exceed duty limits at off-block of {visit}"
    if ctx.conditions.get("lvp") and ("crew_cat3b", crew) not in state.facts:
        return f"{crew} is not CAT IIIB qualified for both pilots under LVP"
    return None


def operating_tail(state: State, visit: str) -> str:
    """The visit whose aircraft operates the flight: a spare after a tail swap."""
    return next((a[2] for a in state.facts_of("swapped_to") if a[1] == visit), visit)


def open_mel_items(state: State, visit: str) -> tuple[list[str], list[str]]:
    """(items open and not deferred, items deferred under the MEL) for the aircraft that
    operates the visit's flight."""
    visit = operating_tail(state, visit)
    items = sorted(a[2] for a in state.facts_of("mel_open") if a[1] == visit)
    deferred = [i for i in items if ("mel_deferred", visit, i) in state.facts]
    return [i for i in items if i not in deferred], deferred


@RULES.rule("C6", checks=(5, 10), reads=("mel_open", "mel_deferred", "swapped_to", "airstart_connected"))
def c6_mel(state: State, act: GroundAction | None, ctx: RuleContext) -> str | None:
    """MEL dispatch restrictions: no release or dispatch with an open undeferred item;
    autoland inoperative means no LVP operation; APU inoperative means GPU, PCA and an
    air-start unit."""
    names = ("technical_release", "request_startup", "taxi_out", "start_apu", "dispatch_check", "startup")
    if act is None or act.name not in names:
        return None
    visit = act.args[0]
    undeferred, deferred = open_mel_items(state, visit)
    apu_out = "apu" in undeferred or "apu" in deferred
    if act.name == "start_apu":
        return f"{visit}: APU inoperative" if apu_out else None
    if undeferred:
        return f"{visit}: open MEL item(s) not deferred: {', '.join(undeferred)}"
    if act.name in ("request_startup", "taxi_out", "dispatch_check", "startup"):
        if ctx.conditions.get("lvp") and "autoland" in deferred:
            return f"{visit}: autoland inoperative, no operation under LVP"
        if act.name == "request_startup" and apu_out and ("airstart_connected", visit) not in state.facts:
            return f"{visit}: APU inoperative and no air-start unit connected"
    return None


def _window(state: State, visit: str) -> tuple[float, float]:
    start, end = _num(state, "sibt", visit), _num(state, "sobt", visit)
    assert start is not None and end is not None, f"{visit} has no stand window"
    return start, end


def mars_conflict(cfg: ApronConfig, a: str, b: str) -> bool:
    """Stands that cannot be occupied at the same time (same stand, or MARS overlap)."""
    if a == b:
        return True
    sa, sb = cfg.stand(a), cfg.stand(b)
    if sa.mars_group is None or sa.mars_group != sb.mars_group:
        return False
    return "W" in (sa.mars_slot, sb.mars_slot)


def stand_compatibility(cfg: ApronConfig, ac_type: str, stand_id: str) -> str | None:
    t, s = cfg.type(ac_type), cfg.stand(stand_id)
    if not code_at_most(t.code, s.max_code):
        return f"{ac_type} (code {t.code}) exceeds {stand_id} (max code {s.max_code})"
    if t.remote_only and s.kind != "remote":
        return f"{ac_type} uses remote stands only"
    if s.kind == "contact" and s.bridge not in t.allowed_bridges:
        return f"{stand_id} has a {s.bridge} bridge, {ac_type} needs {' or '.join(t.allowed_bridges) or 'none'}"
    return None


@RULES.rule("C7", checks=(5,), shield=True, reads=("assigned_stand", "ac_on_stand", "stand_blocked"))
def c7_stand(state: State, act: GroundAction | None, ctx: RuleContext) -> str | None:
    """Stand compatibility: aircraft code, bridge type, MARS exclusivity, wingtip adjacency."""
    if act is None or act.name not in ("allocate_stand", "on_block", "reassign_stand"):
        return None
    visit = act.args[0]
    stand = act.args[2] if act.name == "reassign_stand" else act.args[1]
    cfg = _cfg(ctx)
    ac_type = visit_type(state, visit)
    if ac_type is None:
        return f"{visit} has no aircraft type"
    problem = stand_compatibility(cfg, ac_type, stand)
    if problem:
        return problem
    if act.name == "on_block":
        # at block-in the stand must be physically clear; the planned windows were for
        # allocation, and the schedule keeps the buffer after the previous pushback
        for _, other, other_stand in state.facts_of("ac_on_stand"):
            if other != visit and mars_conflict(cfg, stand, other_stand):
                return f"{stand} conflicts with {other} on {other_stand}"
        return None
    start, end = _window(state, visit)
    buffer = cfg.rules.c7.stand_buffer_s
    for _, other, other_stand in state.facts_of("assigned_stand"):
        if other == visit or not mars_conflict(cfg, stand, other_stand):
            continue
        o_start, o_end = _window(state, other)
        if start < o_end + buffer and o_start < end + buffer:
            return f"{stand} conflicts with {other} on {other_stand}"
    return None


@RULES.rule("C8", checks=(5, 8), shield=True, temporal=True)
def c8_thunderstorm(state: State, act: GroundAction | None, ctx: RuleContext) -> str | None:
    """The top thunderstorm alert level suspends outdoor work, fuelling included.
    Attached as a guard to every outdoor action."""
    level = int(ctx.conditions.get("alert_level", 0))
    top = _cfg(ctx).rules.c8.top_alert_level
    return f"thunderstorm alert level {level} suspends outdoor work" if level >= top else None


@RULES.rule("C9", checks=(8,), temporal=True, reads=("startup_approved", "tsat_published"))
def c9_tsat(state: State, act: GroundAction | None, ctx: RuleContext) -> str | None:
    """Start-up within the TSAT window with ATC approval; departure within the slot
    window or a new slot. During planning the clock is 'now', so only the upper edge of
    the TSAT window is checked; the lower edge applies when executing."""
    if act is None or act.name not in ("request_startup", "pushback"):
        return None
    visit = act.args[0]
    if act.name == "pushback":
        return None if ("startup_approved", visit) in state.facts else f"{visit}: no ATC start-up approval"
    if ("tsat_published", visit) not in state.facts:
        return f"{visit}: no TSAT published"
    cfg = _cfg(ctx)
    tsat = _num(state, "tsat", visit)
    assert tsat is not None
    p = cfg.rules.c9
    now = float(state.time)
    if now > tsat + p.tsat_after_s:
        return f"{visit}: TSAT window closed"
    if ctx.conditions.get("executing") and now < tsat - p.tsat_before_s:
        return f"{visit}: before the TSAT window"
    ctot = _num(state, "ctot", visit)
    if ctot is not None:
        takeoff = max(now, tsat) + cfg.traffic.taxi_out_s
        if not ctot - p.ctot_before_s <= takeoff <= ctot + p.ctot_after_s:
            return f"{visit}: take-off would miss the slot window; a new slot is needed"
    return None


@RULES.rule("C10", checks=(8,), temporal=True)
def c10_offblock_deadline(state: State, act: GroundAction | None, ctx: RuleContext) -> str | None:
    """Off-block deadline. Dynamic controllability is checked by validator check 8 (M3);
    holdover applies only in the cold-station profile (not in v0). A flight whose deadline
    was given up has failed already (it is counted so); it leaves late rather than hold the
    stand, so the rule no longer applies to it."""
    if act is None or act.name != "pushback":
        return None
    visit = act.args[0]
    if state.fluent("c10_waived", visit):
        return None
    deadline = _num(state, "offblock_deadline", visit)
    if deadline is not None and state.time > deadline:
        return f"{visit}: past its off-block deadline"
    return None


def _none_pending(predicate: str) -> RuleFn:
    def check(state: State, act: GroundAction | None, ctx: RuleContext) -> str | None:
        pending = state.facts_of(predicate)
        return f"{len(pending)} {predicate} remaining" if pending else None

    check.__doc__ = f"Helper guard (not a spec rule): no {predicate} fact remains."
    return check


for _rule_id, _predicate in (
    ("H-stands", "pending_stand"),
    ("H-crews", "pending_crew"),
    ("H-tsats", "pending_tsat"),
    ("H-turns", "pending_turn"),
):
    RULES.rule(_rule_id)(_none_pending(_predicate))

SPEC_RULES = tuple(r for r in RULES.ids() if r.startswith("C"))


@RULES.rule("H-clear", reads=("unit_attached",))
def h_clear(state: State, act: GroundAction | None, ctx: RuleContext) -> str | None:
    """Helper guard (not a spec rule): no unit other than a tug is attached to the visit."""
    if act is None or not act.args:
        return None
    visit = act.args[0]
    left = sorted(u for _, u, v in state.facts_of("unit_attached") if v == visit and state.objects.get(u) != "tug")
    return f"{visit} still has {', '.join(left)} attached" if left else None
