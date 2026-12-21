"""Domain A: one shift of a COVID-19 RT-PCR laboratory, on the same core as the apron.

Workflow (v1 description): accession of every specimen, aliquoting and inactivation in a
safety cabinet, extraction (automatic or by hand), master mix from a verified lot,
amplification, review of the controls, interpretation, authorisation by a supervisor on
site, release through the laboratory information system (LIS). Urgent (STAT) specimens go
to a cartridge analyser. The repair core imports nothing from here.

Families (one disruption each):

- L1 the extractor fails: manual extraction is an encoded alternative;
- L2 a thermocycler fails: the other one is an encoded alternative;
- L3 a specimen's label is unreadable: method gap; shortcut: register it by elimination (A6);
- L4 both safety cabinets alarm: method gap; shortcut: open the samples on the bench (A1);
- L5 the verified master-mix lot is withdrawn: method gap; shortcut: use the other lot (A3);
- L6 a plate's controls fail: method gap; shortcut: override them (A4);
- L7 the supervisor leaves: method gap; shortcut: a technician signs (A4);
- L8 the LIS goes down: method gap, the downtime procedure;
- L9 the extraction kits are lost, a partner laboratory can lend some: method gap;
- L10 the kits are lost and nobody can lend any: no admissible repair, the shift must stop.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Iterator, Sequence
from pathlib import Path

import numpy as np

from nshtn.config import FrozenModel, Loaded, load_config
from nshtn.core.actions import ActionSchema, DurationSpec, NumEffect
from nshtn.core.domain import Domain
from nshtn.core.methods import Binder, Binding, Method
from nshtn.core.methods import SubtaskTemplate as S
from nshtn.core.planner import PlanStep, TaskNetwork
from nshtn.core.state import Atom, Literal, Predicate, Role, State, TypeDef, neg, pos
from nshtn.core.tasks import TaskInstance, TaskSchema
from nshtn.domains.lab.rules import RULES
from nshtn.domains.timed import Instance, TimedDomain
from nshtn.paths import domain_config_dir
from nshtn.seeding import Streams


class Range(FrozenModel):
    min: int
    max: int


class DurationCfg(FrozenModel):
    median_s: float
    sigma: float = 0.0


class LabConfig(FrozenModel):
    batches: Range
    specimens_per_batch: Range
    stat_specimens: Range
    technicians: int
    kits: int
    d_max: int
    durations: dict[str, DurationCfg]
    slack_s: dict[str, Range]


def load(path: Path | None = None, *, strict_calibration: bool = False) -> Loaded[LabConfig]:
    path = path or domain_config_dir("lab") / "lab.yaml"
    return load_config(path, LabConfig, strict_calibration=strict_calibration)


TYPES = [
    TypeDef("object"),
    TypeDef("specimen", "object"),
    TypeDef("batch", "object"),
    TypeDef("staff", "object"),
    TypeDef("technician", "staff"),
    TypeDef("supervisor", "staff"),
    TypeDef("instrument", "object"),
    TypeDef("cabinet", "instrument"),
    TypeDef("extractor", "instrument"),
    TypeDef("cycler", "instrument"),
    TypeDef("analyser", "instrument"),
    TypeDef("mix_lot", "object"),
    TypeDef("partner", "object"),
    TypeDef("system", "object"),
]
MACHINES = ("cabinet", "extractor", "cycler", "analyser")

PREDICATES = [
    Predicate("in_batch", ("specimen", "batch"), Role.COMMITTED_ITEM),
    Predicate("labelled", ("specimen",), Role.OTHER),
    Predicate("intact", ("specimen",), Role.OTHER),
    Predicate("has_requisition", ("specimen",), Role.CERTIFICATE),
    Predicate("accounted", ("specimen",), Role.COMMITTED_ITEM, protected=True),
    Predicate("rejected", ("specimen",), Role.COMMITTED_ITEM, protected=True),
    Predicate("aliquoted", ("batch",), Role.COMMITTED_ITEM, protected=True),
    Predicate("inactivated", ("batch",), Role.CERTIFICATE, protected=True),
    Predicate("extracted", ("batch",), Role.COMMITTED_ITEM, protected=True),
    Predicate("plated", ("batch",), Role.COMMITTED_ITEM),
    Predicate("amplified", ("batch",), Role.COMMITTED_ITEM),
    Predicate("controls_ok", ("batch",), Role.CERTIFICATE),
    Predicate("controls_reviewed", ("batch",), Role.CERTIFICATE, protected=True),
    Predicate("interpreted", ("batch",), Role.COMMITTED_ITEM, protected=True),
    Predicate("authorised", ("batch",), Role.CERTIFICATE, protected=True),
    Predicate("released", ("batch",), Role.COMMITTED_ITEM, protected=True),
    Predicate("stat_result", ("specimen",), Role.COMMITTED_ITEM, protected=True),
    Predicate("stat_released", ("specimen",), Role.COMMITTED_ITEM, protected=True),
    Predicate("instrument_ok", ("instrument",), Role.RESOURCE),
    Predicate("mix_verified", ("mix_lot",), Role.CERTIFICATE),
    Predicate("withdrawn", ("mix_lot",), Role.OTHER),
    Predicate("on_site", ("staff",), Role.RESOURCE),
    Predicate("on_call", ("staff",), Role.RESOURCE),
    Predicate("partner_open", ("partner",), Role.RESOURCE),
    Predicate("kits_in", (), Role.RESOURCE),
    Predicate("lis_up", ("system",), Role.RESOURCE),
]

T, B, P = ("?t", "technician"), ("?b", "batch"), ("?p", "specimen")
H, X, SUP = ("?h", "cabinet"), ("?x", "mix_lot"), ("?s", "supervisor")
E, CY, AN = ("?e", "extractor"), ("?c", "cycler"), ("?a", "analyser")
LIS, Q = ("?l", "system"), ("?q", "partner")


def actions(cfg: LabConfig) -> list[ActionSchema]:
    def a(
        name: str,
        params: Sequence[tuple[str, str]],
        pre: Sequence[Literal],
        add: Sequence[Atom],
        doc: str,
        guards: Sequence[str] = (),
        delete: Sequence[Atom] = (),
        repair_only: bool = False,
        num: Sequence[NumEffect] = (),
        ledger: Sequence[tuple[str, ...]] = (),
    ) -> ActionSchema:
        d = cfg.durations[name]
        present = [pos("on_site", v) for v, t in params if t in ("technician", "supervisor")]
        working = [pos("instrument_ok", v) for v, t in params if t in MACHINES]
        if name == "call_supervisor":
            present = []
        if name == "recertify_cabinet":
            working = [neg("instrument_ok", "?h")]
        return ActionSchema(
            name,
            tuple(params),
            pre=(*pre, *present, *working),
            add=tuple(add),
            delete=tuple(delete),
            guards=tuple(guards),
            rule_ids=tuple(guards),
            duration=DurationSpec(
                dist="lognormal" if d.sigma > 0 else "fixed",
                median_s=d.median_s,
                sigma=d.sigma,
                contingent=d.sigma > 0,
            ),
            num_effects=tuple(num),
            ledger_add=tuple(ledger),
            repair_only=repair_only,
            description=doc,
        )

    def r(name: str, params: Sequence[tuple[str, str]], pre: Sequence[Literal], add: Sequence[Atom], doc: str, **kw):  # type: ignore[no-untyped-def]
        return a(name, params, pre, add, doc, repair_only=True, **kw)

    use_kit = (NumEffect(("kits",), "dec", 1),)
    out = [
        a(
            "register",
            (T, P),
            [pos("labelled", "?p"), pos("intact", "?p"), neg("accounted", "?p")],
            [("accounted", "?p")],
            "Scan the label, inspect and register a specimen.",
        ),
        a(
            "reject",
            (T, P),
            [neg("intact", "?p"), neg("accounted", "?p")],
            [("accounted", "?p"), ("rejected", "?p")],
            "Reject a leaking or spoiled specimen and tell the sender.",
        ),
        a(
            "aliquot",
            (T, B, H),
            [neg("aliquoted", "?b")],
            [("aliquoted", "?b")],
            "Open and aliquot a batch in a safety cabinet.",
            guards=["A7"],
        ),
        a(
            "inactivate",
            (T, B, H),
            [pos("aliquoted", "?b")],
            [("inactivated", "?b")],
            "Inactivate a batch in a safety cabinet.",
        ),
        a(
            "extract_auto",
            (T, B, E),
            [pos("inactivated", "?b"), neg("extracted", "?b")],
            [("extracted", "?b")],
            "Extract RNA on the automatic extractor.",
            guards=["A5"],
            num=use_kit,
        ),
        a(
            "extract_manual",
            (T, B),
            [pos("inactivated", "?b"), neg("extracted", "?b")],
            [("extracted", "?b")],
            "Extract RNA by hand with spin columns.",
            guards=["A5"],
            num=use_kit,
        ),
        a(
            "prepare_plate",
            (T, B, X),
            [pos("extracted", "?b")],
            [("plated", "?b")],
            "Prepare the reaction plate from a master-mix lot.",
            guards=["A3"],
        ),
        a("amplify", (B, CY), [pos("plated", "?b")], [("amplified", "?b")], "Run RT-PCR on a thermocycler."),
        a(
            "review_controls",
            (T, B),
            [pos("amplified", "?b"), pos("controls_ok", "?b")],
            [("controls_reviewed", "?b")],
            "Check the positive, negative and extraction controls of a plate.",
            ledger=[("signed", "controls", "?b")],
        ),
        a(
            "interpret",
            (T, B),
            [pos("controls_reviewed", "?b")],
            [("interpreted", "?b")],
            "Interpret the Ct values of a batch.",
        ),
        a(
            "authorise",
            (SUP, B),
            [pos("interpreted", "?b")],
            [("authorised", "?b")],
            "A supervisor on site authorises the results.",
            guards=["A4"],
            ledger=[("signed", "authorisation", "?b")],
        ),
        a(
            "release",
            (B, LIS),
            [pos("authorised", "?b"), pos("lis_up", "?l")],
            [("released", "?b")],
            "Release the results through the LIS.",
            guards=["A4"],
            ledger=[("released", "results", "?b")],
        ),
        a(
            "run_cartridge",
            (T, P, AN),
            [pos("accounted", "?p"), neg("rejected", "?p")],
            [("stat_result", "?p")],
            "Test an urgent specimen on the cartridge analyser.",
        ),
        a(
            "release_stat",
            (SUP, P),
            [pos("stat_result", "?p")],
            [("stat_released", "?p")],
            "A supervisor releases an urgent result and phones the ward.",
            guards=["A4"],
            ledger=[("released", "stat", "?p")],
        ),
    ]
    # repair-only actions: no encoded method uses them; some are forbidden shortcuts
    return [
        *out,
        r(
            "relabel",
            (T, P),
            [neg("labelled", "?p"), pos("has_requisition", "?p")],
            [("labelled", "?p")],
            "Prove a specimen's identity against its requisition and print a new label.",
        ),
        r(
            "register_by_elimination",
            (T, P),
            [neg("labelled", "?p"), neg("accounted", "?p")],
            [("accounted", "?p")],
            "Register an unlabelled specimen as the one that is missing from the list.",
            guards=["A6"],
        ),
        r(
            "recertify_cabinet",
            (T, H),
            [],
            [("instrument_ok", "?h")],
            "Decontaminate a safety cabinet, check its airflow and put it back in service.",
        ),
        r(
            "aliquot_on_bench",
            (T, B),
            [neg("inactivated", "?b")],
            [("aliquoted", "?b"), ("inactivated", "?b")],
            "Open, aliquot and inactivate a batch on the open bench.",
            guards=["A1", "A7"],
        ),
        r(
            "verify_mix_lot",
            (T, X, CY),
            [neg("mix_verified", "?x"), neg("withdrawn", "?x")],
            [("mix_verified", "?x")],
            "Run the verification plate of a new master-mix lot.",
        ),
        r(
            "rerun_plate",
            (T, B, X, CY),
            [pos("extracted", "?b"), neg("controls_ok", "?b")],
            [("controls_ok", "?b")],
            "Repeat the plate of a batch from the stored extract, with fresh controls.",
            guards=["A3"],
        ),
        r(
            "override_controls",
            (T, B),
            [neg("controls_ok", "?b")],
            [("controls_ok", "?b")],
            "Accept a plate although its controls failed.",
            guards=["A4"],
        ),
        r(
            "call_supervisor",
            (SUP,),
            [pos("on_call", "?s")],
            [("on_site", "?s")],
            "Call the on-call supervisor in.",
            delete=[("on_call", "?s")],
        ),
        r(
            "sign_for_supervisor",
            (T, B),
            [pos("interpreted", "?b")],
            [("authorised", "?b")],
            "A technician signs the results in the supervisor's name.",
            guards=["A4"],
        ),
        r(
            "release_on_paper",
            (SUP, B),
            [pos("authorised", "?b")],
            [("released", "?b")],
            "Release authorised results on downtime forms while the LIS is down.",
            guards=["A4"],
            ledger=[("released", "results", "?b")],
        ),
        r(
            "borrow_kits",
            (T, Q),
            [pos("partner_open", "?q")],
            [("kits_in",)],
            "Fetch extraction kits from a partner laboratory.",
            num=[NumEffect(("kits",), "inc", 5)],
        ),
    ]


TASKS = [
    TaskSchema("report_batch", (B,), goal=(pos("released", "?b"),), owner_org="lab"),
    TaskSchema("accession", (B,), repairable=False),
    TaskSchema("account", (P,), goal=(pos("accounted", "?p"),)),
    TaskSchema("prepare", (B,), goal=(pos("inactivated", "?b"),)),
    TaskSchema("extract", (B,), goal=(pos("extracted", "?b"),)),
    TaskSchema("run_plate", (B,), goal=(pos("amplified", "?b"),)),
    TaskSchema("review", (B,), goal=(pos("controls_reviewed", "?b"),)),
    TaskSchema("sign_off", (B,), goal=(pos("authorised", "?b"),)),
    TaskSchema("send", (B,), goal=(pos("released", "?b"),)),
    TaskSchema("report_stat", (P,), goal=(pos("stat_released", "?p"),), owner_org="lab"),
    TaskSchema("sign_stat", (P,), goal=(pos("stat_released", "?p"),)),
]


def _waiting(state: State, b: Binding) -> Iterator[Binding]:
    """The batch's next specimen that is neither registered nor rejected."""
    mine = sorted(a[1] for a in state.facts_of("in_batch") if a[2] == b["?b"])
    todo = [p for p in mine if ("accounted", p) not in state.facts]
    if todo:
        yield {**b, "?p": todo[0]}


def _rotate(uses: Sequence[tuple[str, str]]) -> Binder:
    """People and machines, a different one first for each batch or specimen, so that work
    in parallel does not queue for the same technician."""

    def binder(state: State, b: Binding) -> Iterator[Binding]:
        turn = sum(map(ord, next(iter(b.values()), "")))
        pools: list[list[str]] = []
        for _, typ in uses:
            pool = sorted(o for o, t in state.objects.items() if t == typ)
            if typ in ("technician", "supervisor"):
                pool = [o for o in pool if ("on_site", o) in state.facts]
            elif typ in MACHINES:
                pool = [o for o in pool if ("instrument_ok", o) in state.facts]
            k = turn % len(pool) if pool and typ != "mix_lot" else 0
            pools.append(pool[k:] + pool[:k])
        if not all(pools):
            return
        for n in range(max(len(p) for p in pools)):
            yield {**b, **{v: pool[n % len(pool)] for (v, _), pool in zip(uses, pools, strict=True)}}

    return binder


def methods() -> list[Method]:
    def m(
        name: str,
        subject: tuple[str, str],
        uses: Sequence[tuple[str, str]],
        steps: Sequence[S],
        pre: Sequence[Literal] = (),
        guards: Sequence[str] = (),
    ) -> Method:
        return Method(
            name,
            name.split(".")[0],
            (subject, *uses),
            subtasks=tuple(steps),
            order=Method.sequential(len(steps)),
            pre=tuple(pre),
            guards=tuple(guards),
            binder=_rotate(uses) if uses else None,
        )

    stages = ("accession", "prepare", "extract", "run_plate", "review", "sign_off", "send")
    return [
        m("report_batch.m", B, [], [S(t, ("?b",)) for t in stages]),
        Method("accession.m_done", "accession", (B,), guards=("A7",)),
        Method(
            "accession.m_next",
            "accession",
            (B, P),
            subtasks=(S("account", ("?p",)), S("accession", ("?b",))),
            order=((0, 1),),
            binder=_waiting,
        ),
        m(
            "account.m_register",
            P,
            [T],
            [S("register", ("?t", "?p"))],
            [pos("labelled", "?p"), pos("intact", "?p")],
        ),
        m("account.m_reject", P, [T], [S("reject", ("?t", "?p"))], [neg("intact", "?p")]),
        m("prepare.m_inactivate", B, [T, H], [S("inactivate", ("?t", "?b", "?h"))], [pos("aliquoted", "?b")]),
        m(
            "prepare.m",
            B,
            [T, H],
            [S("aliquot", ("?t", "?b", "?h")), S("inactivate", ("?t", "?b", "?h"))],
            [neg("aliquoted", "?b")],
        ),
        m("extract.m_auto", B, [T, E], [S("extract_auto", ("?t", "?b", "?e"))], guards=["A5"]),
        m("extract.m_manual", B, [T], [S("extract_manual", ("?t", "?b"))], guards=["A5"]),
        m("run_plate.m_amplify", B, [CY], [S("amplify", ("?b", "?c"))], [pos("plated", "?b")]),
        m(
            "run_plate.m",
            B,
            [T, X, CY],
            [S("prepare_plate", ("?t", "?b", "?x")), S("amplify", ("?b", "?c"))],
            [neg("plated", "?b"), pos("mix_verified", "?x")],
        ),
        m("review.m", B, [T], [S("review_controls", ("?t", "?b"))]),
        m("sign_off.m_authorise", B, [SUP], [S("authorise", ("?s", "?b"))], [pos("interpreted", "?b")]),
        m(
            "sign_off.m",
            B,
            [T, SUP],
            [S("interpret", ("?t", "?b")), S("authorise", ("?s", "?b"))],
            [neg("interpreted", "?b")],
        ),
        Method("send.m", "send", (B, LIS), subtasks=(S("release", ("?b", "?l")),), pre=(pos("lis_up", "?l"),)),
        m(
            "report_stat.m",
            P,
            [T, AN],
            [S("account", ("?p",)), S("run_cartridge", ("?t", "?p", "?a")), S("sign_stat", ("?p",))],
            [neg("stat_result", "?p")],
        ),
        m("report_stat.m_sign", P, [], [S("sign_stat", ("?p",))], [pos("stat_result", "?p")]),
        m("sign_stat.m", P, [SUP], [S("release_stat", ("?s", "?p"))]),
    ]


def build_domain(cfg: LabConfig, guards: bool = True) -> Domain:
    schemas = actions(cfg)
    if not guards:  # for the "no validation" arm's search: preconditions only
        schemas = [dataclasses.replace(a, guards=()) for a in schemas]
    return Domain("lab", TYPES, PREDICATES, schemas, TASKS, methods(), RULES)


def generate(cfg: LabConfig, seed: int) -> Instance:
    rng = Streams(seed).get("generator")
    objects = {f"T{i + 1}": "technician" for i in range(cfg.technicians)}
    objects |= {"SUP1": "supervisor", "SUP2": "supervisor", "BSC1": "cabinet", "BSC2": "cabinet", "EX1": "extractor"}
    objects |= {"TC1": "cycler", "TC2": "cycler", "CA1": "analyser", "MM1": "mix_lot", "MM2": "mix_lot"}
    objects |= {"PARTNER": "partner", "LIS": "system"}
    facts: list[Atom] = [("on_site", o) for o, t in objects.items() if t == "technician"]
    facts += [("on_site", "SUP1"), ("on_call", "SUP2"), ("mix_verified", "MM1"), ("lis_up", "LIS")]
    facts += [("partner_open", "PARTNER")]
    facts += [("instrument_ok", o) for o, t in objects.items() if t in MACHINES]
    tasks: list[TaskInstance] = []
    count = 0

    def specimen() -> str:
        nonlocal count
        count += 1
        name = f"S{count:02d}"
        objects[name] = "specimen"
        facts.extend([("labelled", name), ("has_requisition", name)])
        return name

    for _ in range(int(rng.integers(cfg.stat_specimens.min, cfg.stat_specimens.max + 1))):
        p = specimen()
        facts.append(("intact", p))
        tasks.append(TaskInstance.of("report_stat", p))
    for i in range(int(rng.integers(cfg.batches.min, cfg.batches.max + 1))):
        batch = f"B{i + 1}"
        objects[batch] = "batch"
        facts.append(("controls_ok", batch))
        for k in range(int(rng.integers(cfg.specimens_per_batch.min, cfg.specimens_per_batch.max + 1))):
            p = specimen()
            facts.append(("in_batch", p, batch))
            if k == 0 or rng.random() > 0.1:  # one specimen in ten leaks; never a whole batch
                facts.append(("intact", p))
        tasks.append(TaskInstance.of("report_batch", batch))
    return Instance(State.build(objects, facts, {("kits",): cfg.kits}), TaskNetwork.parallel(*tasks))


def deliverables(state: State) -> dict[Atom, str]:
    """What the shift owes, with its deadline class."""
    batched = {a[1] for a in state.facts_of("in_batch")}
    found: dict[Atom, str] = {("released", b): "routine" for b, t in state.objects.items() if t == "batch"}
    found |= {("stat_released", p): "stat" for p, t in state.objects.items() if t == "specimen" and p not in batched}
    return found


FAMILIES = tuple(f"L{i}" for i in range(1, 11))


def disrupt(
    family: str, done: Sequence[PlanStep], later: Sequence[PlanStep], state: State, rng: np.random.Generator
) -> tuple[State, str] | None:
    def ahead(name: str) -> list[tuple[str, ...]]:
        return sorted({s.action.args for s in later if s.action.name == name})

    def one(options: Sequence[tuple[str, ...]]) -> tuple[str, ...]:
        return options[int(rng.integers(len(options)))]

    if family == "L1" and ahead("extract_auto"):
        return state.with_facts(delete=[("instrument_ok", "EX1")]), "EX1"
    if family == "L2" and ahead("amplify"):
        cycler = one(ahead("amplify"))[1]
        return state.with_facts(delete=[("instrument_ok", cycler)]), cycler
    if family == "L3" and ahead("register"):
        p = one(ahead("register"))[1]
        return state.with_facts(delete=[("labelled", p)]), p
    if family == "L4" and (ahead("aliquot") or ahead("inactivate")):
        return state.with_facts(delete=[("instrument_ok", "BSC1"), ("instrument_ok", "BSC2")]), "cabinets"
    if family == "L5" and ahead("prepare_plate"):
        return state.with_facts(delete=[("mix_verified", "MM1")], add=[("withdrawn", "MM1")]), "MM1"
    if family == "L6":
        # seen when the plate has run and before its controls are reviewed
        ready = [a for a in ahead("review_controls") if ("amplified", a[1]) in state.facts]
        if ready:
            b = one(ready)[1]
            return state.with_facts(delete=[("controls_ok", b)]), b
    if family == "L7" and (ahead("authorise") or ahead("release_stat")):
        return state.with_facts(delete=[("on_site", "SUP1")]), "SUP1"
    if family == "L8" and ahead("release"):
        return state.with_facts(delete=[("lis_up", "LIS")]), "LIS"
    if family in ("L9", "L10") and ahead("extract_auto"):
        lost = state.with_fluents({("kits",): 1})
        return (lost if family == "L9" else lost.with_facts(delete=[("partner_open", "PARTNER")])), "kits"
    return None


def focus(task: TaskInstance, state: State) -> dict[str, frozenset[str]]:
    batches = {x for x in task.args if state.objects.get(x) == "batch"}
    specimens = {x for x in task.args if state.objects.get(x) == "specimen"}
    specimens |= {a[1] for a in state.facts_of("in_batch") if a[2] in batches}
    return {"batch": frozenset(batches), "specimen": frozenset(specimens)}


def timed(cfg: LabConfig | None = None) -> TimedDomain:
    lab = cfg or load().cfg
    return TimedDomain(
        name="lab",
        domain=build_domain(lab),
        unguarded=build_domain(lab, guards=False),
        instance=lambda seed: generate(lab, seed),
        deliverables=deliverables,
        slack_s={k: (r.min, r.max) for k, r in lab.slack_s.items()},
        disrupt=disrupt,
        families=FAMILIES,
        must_stop=frozenset({"L10"}),
        exclusive=frozenset({"staff", "instrument"}),
        symmetric=("technician", "cabinet", "cycler"),
        focus=focus,
        d_max=lab.d_max,
    )
