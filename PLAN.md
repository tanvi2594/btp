# PLAN.md: Neuro-symbolic HTN repair, pipeline v3, Domain C (hub apron)

Milestone M0. Status: **waiting for approval. No code has been written.**

Sources read for this plan:

- `Neuro-Symbolic HTN Repair Full Project Plan.pdf` (3 Nov 2026, 50 pp.), which is the full spec. The build prompt is its Section 13.
- `BTP_Further_Work_Proposal.pdf`: the Domain A v1 workflow, Tables 2 to 4 (families L0 to L18) and the 8-check validator.
- `BTP_COVID_HTN_LLM_Detailed_Report.pdf`: the mid-term 10-sample benchmark.
- `chemistry_lab_v3.zip` (the same code is also in `suhani.zip`): the only HTN code on this machine.

---

## 0. The repository does not exist here

The build prompt assumes a repository that already holds a GTPyhop-style planner, a COVID RT-PCR domain, a simulator, a monitor, an 8-check validator, an exhaustive reference proposer, a fault-injection proposer and a Groq LLM proposer. **None of it is on this machine.**

- `D:\btp` was empty and is not a git repository.
- A disk search (C: user profile and D:, depth 7) found no file containing `gtpyhop`, `FailureCertificate`, RT-PCR code, or the Groq proposer, apart from the chemistry prototype.
- The only HTN code is `chemistry_lab_v3`. It is a different domain (titration and purification) built on the `gtpyhop==1.9.7` package, with a 4-stage validator and a Groq adapter.

You chose **start fresh in `D:\btp`**, with **Domain C (the airport) first**. M1 builds only the shared core. The Domain A rebuild moves to milestone **ML**, after M7, and is skipped if the old code is recovered. The rebuild has three consequences you should know:

1. **"Do not rewrite the laboratory domain; keep its existing tests passing"** cannot be met literally. There is no lab code and there are no lab tests. Domain A is rebuilt to the v1 description in the Further Work Proposal (§3.2 to §3.4, Tables 2 to 4), directly on the v3 interfaces.
2. **The lab numbers already written down** (21 compound tasks, 39 methods, 58 primitives, Table 3: 230 actions, 70 observations, about 10^42 outcome combinations, 100/100 distinct plans, and "L0 to L18 verified by the reference proposer") **describe code we do not have.** The rebuilt lab must be re-measured, and the paper must quote the new numbers. Counts will match only if we copy the old structure exactly, which we cannot verify.
3. If the old repository can still be recovered (Suhani's machine, the IIT Delhi HPC, a GitHub remote), recovering it is cheaper than rebuilding the lab. Section 9 asks about this. Domain C and the v3 pipeline are unaffected either way.

---

## (a) Map of existing material

| Source | What it gives us | Used for |
|---|---|---|
| Project plan PDF §3 (pipeline v3) | Ladder, certificate, ten checks, loop, formal statements | `repair/`, `llm/` |
| Project plan PDF §4 to §7 (Domain C) | Infrastructure, fleets (unit counts per fleet), organisations, rules C1 to C25, families T0 to T44 with analogues, traps, hidden observations, size targets | `domains/apron/`, `configs/domains/apron/` |
| Project plan PDF §8 to §11 | RAG-1/2/3, RL-1/2/3, local model stack, experiment protocol | `retrieval/`, `rl/`, `experiments/` |
| Further Work Proposal §3 | Domain A v1: 24 specimens, accessioning, triage, pooling of 4, batches of 12, BSC1/BSC2, extractor, manual bench, TC1/TC2, cartridge analyser, 2 master-mix lots, Ct model, controls, genotyping (Ct ≤ 30), review, authorise, release, LIS, reserve kit | `domains/lab/` rebuild |
| Further Work Proposal Table 4 | L0 to L18: what fails, the admissible response, who handles it; traps (restart on a hardware fault, reserve kit, voiding a batch, retracting a report) | `configs/domains/lab/families/` |
| Further Work Proposal §4.3 | The old 8 checks and their order | Mapped onto checks 1 to 7 and 10 of v3 |
| Further Work Proposal §5 | Warehouse W0 to W11, five custody rules | `domains/warehouse/` stub |
| Mid-term report | 10-sample R1 to R10 scenarios | Not ported; superseded by v1 |
| `chemistry_lab_v3/validator.py` | Proposals are data, rendered by trusted code, never `exec` of model text; sandbox rollout on a deep copy | Design idea kept (see (b)) |
| `chemistry_lab_v3/task_registry.py` | Per-task allowed actions and argument roles | Replaced by typed schemas plus the RAG-1 closure |
| `chemistry_lab_v3/llm_adapter.py` | Mock, Groq, unsafe and repair-demo adapters | The Groq adapter is dropped; the mock and unsafe ideas become the stub proposer and the fault injector |
| `chemistry_lab_v3/controller.py`, `failure_monitor.py` | Single-shot propose, validate, replan loop | Superseded by monitor, ladder and controller |

**Missing, and rebuilt from the spec:** the planner (with failure diagnosis), simulator, monitor, validator, reference proposer, fault injector and lab domain.

---

## (b) What we reuse, change or add

| Area | Decision | Notes |
|---|---|---|
| HTN planner | **Add** our own (`core/planner.py`) | Not the `gtpyhop` package. The repair loop needs the failing task, its state, its parent chain and the methods tried, and needs declarative actions for regression and closure. The style stays GTPyhop-like: depth-first refinement with backtracking. |
| Action model | **Change** from procedural to declarative | The chemistry prototype uses Python functions as operators. v3 needs `pre`, `add` and `del` literals (regression, closure, schema enums). Numeric and complex conditions become named rule guards. |
| Validator | **Add** the v3 10-check validator | Keeps the prototype's principle: a proposal is pydantic data, nothing from the model is executed, and rollout happens on a copy. |
| Proposals | **Change** | Proposals no longer name a method. They are ground action sequences for one pinned task instance. The compiler, not the model, makes methods. |
| LLM backend | **Change** from Groq to a local OpenAI-compatible endpoint | One `httpx` client, profiles `dev` (Ollama) and `gpu` (vLLM). No API keys. |
| Domain A (lab) | **Add** (rebuild) in milestone ML, after M7 | Rebuilt to the v1 spec on the v3 interfaces. Every number lives in YAML. |
| Domain B (warehouse) | **Add** a stub in M1 | Types, a few actions, W0 only. It also serves as the test domain for the core, and proves the interfaces are domain-independent. |
| Domain C (apron) | **Add** | The main work of M2, M7, M10 and M11. |
| Everything else | **Add** | Scheduler, STNU, SimPy simulator, monitor, ladder, compiler, memory, retrieval, LLM, RL, experiments. |

---

## 1. Repository layout

The package is named `nshtn` (an open question in Section 9). A single package under a `src/` layout avoids top-level names like `core` or `sim` that could clash with installed packages. YAML and corpus files sit at the repository root so they can be reviewed without reading code.

```
D:\btp
├─ pyproject.toml            uv project; Python 3.11; extras: retrieval, rl, analysis
├─ uv.lock
├─ PLAN.md  REPORTS.md       REPORTS.md collects the end-of-milestone reports
├─ src/nshtn/
│  ├─ config.py              YAML loader, pydantic models, TODO-placeholder accounting
│  ├─ seeding.py             named RNG streams from one root seed
│  ├─ trace.py               episode event log, canonical JSON, sha256 trace hash
│  ├─ core/   state.py actions.py tasks.py methods.py domain.py planner.py regression.py rules.py
│  ├─ schedule/ cpsat.py stnu.py
│  ├─ sim/    engine.py faults.py observations.py messages.py belief.py
│  ├─ repair/ monitor.py ladder.py certificate.py validator.py compiler.py memory.py controller.py
│  │          proposers/ base.py stub.py fault_injector.py search.py reference.py llm_local.py chain.py
│  ├─ retrieval/ relevance.py rerank.py embed.py memory_index.py corpus.py
│  ├─ llm/    client.py schemas.py prompts.py profiles.py
│  ├─ domains/ lab/ warehouse/ apron/   (each: types.py actions.py methods.py rules.py generator.py families.py)
│  ├─ rl/     rl1_data.py rl1_reward.py rl1_sft.py rl1_dpo.py rl1_grpo.py rl2_env.py rl2_train.py rl2_baselines.py
│  └─ experiments/ runner.py registry.py analysis/ (stats.py tables.py figures.py size_report.py)
├─ configs/
│  ├─ llm/ dev.yaml gpu.yaml           model, revision and quantisation left as TODO for you
│  ├─ domains/lab/ … families/L*.yaml
│  ├─ domains/apron/ stands.yaml roads.yaml aircraft_types.yaml fleets.yaml orgs.yaml staff.yaml
│  │                 traffic.yaml durations.yaml weather.yaml cost.yaml rules.yaml acdm.yaml
│  │                 families/T*.yaml  test_days.yaml (M11)
│  ├─ experiments/ *.yaml  splits.yaml (committed before any training)
│  └─ repair.yaml                       d_max, k, budgets, attempts, escalation levels, K
├─ corpus/apron/*.yaml  corpus/lab/*.yaml  corpus/warehouse/*.yaml
└─ tests/  unit/ property/ families/ integration/   (no GPU, no network)
```

---

## (c) Interfaces

The signatures below are what M1 will freeze. Field names may still change in M1, but the shapes will not.

### c1. Config (`config.py`)

```python
class Placeholder(BaseModel):            # a value we have no public source for yet
    value: float | int | str
    todo: str                            # e.g. "calibrate from Airbus A320 AC doc, turn-round chart"

def load_config(path: Path, model: type[T]) -> T
def todo_report(cfg: BaseModel) -> list[str]   # every Placeholder, with its YAML path
```

- Every Domain C number comes from YAML. YAML accepts either a plain value or `{value: …, todo: "…"}`.
- The run banner prints the number of placeholders. With `strict_calibration: true`, a run refuses to start while any placeholder remains.
- This is how "no invented operational facts" holds while the code still runs: the spec's defaults are used as is, and every number the spec does not give is a placeholder with a TODO.

### c2. State and roles (`core/state.py`)

```python
class Role(StrEnum): RESOURCE, CUSTODIAN, COMMITTED_ITEM, DEADLINE, LOCATION, CERTIFICATE, OTHER

@dataclass(frozen=True) class TypeDef:  name: str; parent: str | None
@dataclass(frozen=True) class Predicate: name: str; arg_types: tuple[str, ...]; role: Role; protected: bool
Atom = tuple[str, ...]                   # ("chocks_in", "AC12")
@dataclass(frozen=True) class Literal:   atom: Atom; positive: bool = True

class State:                             # immutable; copy-on-apply
    objects: Mapping[str, str]           # object id -> type
    facts: frozenset[Atom]               # propositional part: preconditions, regression, closure
    fluents: Mapping[str, float | int | str]   # numeric/categorical: fuel_kg, pax_final, rvr_m, alert_level
    time: int                            # seconds since 00:00 local
    ledger: Ledger                       # completed tasks, released records, signed docs, commitments (for check 7)
    def holds(self, lit: Literal) -> bool
    def apply(self, a: GroundAction) -> State           # adds, deletes, numeric effects, ledger updates
    def digest(self) -> str                              # canonical sha256
```

- Two layers keep regression sound and still allow fuel, passenger and RVR logic. **Facts** are STRIPS literals. **Fluents** are read only by rule guards (c6).
- Regression (c5) works on facts only. Guards are re-checked by re-simulation, which the spec already requires before every reuse.
- `OTHER` is added to the six spec roles for predicates that have no cross-domain meaning (ambiguity A6).

### c3. Actions, tasks, methods (`core/actions.py`, `tasks.py`, `methods.py`, `domain.py`)

```python
class DurationSpec(BaseModel): dist: Literal["lognormal","fixed","uniform"]; median_s: float; sigma: float = 0
                               contingent: bool = True; q_lo: float = .05; q_hi: float = .95   # STNU bounds
class ResourceNeed(BaseModel): kind: Literal["unit","staff"]; param: str | None; fleet_or_qual: str; count: int = 1

@dataclass(frozen=True) class ActionSchema:
    name: str; params: tuple[tuple[str, str], ...]        # (var, type)
    pre: tuple[Literal, ...]; add: tuple[Atom, ...]; delete: tuple[Atom, ...]   # lifted, vars as "?x"
    guards: tuple[str, ...]                               # rule ids, evaluated on (state, ground action)
    num_effects: tuple[NumEffect, ...]
    duration: DurationSpec; resources: tuple[ResourceNeed, ...]
    rule_ids: tuple[str, ...]; owner_org: str | None; observes: tuple[str, ...]   # hidden vars revealed
    repair_only: bool; safety_relevant: bool; description: str     # plain text for RAG-1 embedding and prompts
@dataclass(frozen=True) class GroundAction: schema: str; args: tuple[str, ...]

@dataclass(frozen=True) class TaskSchema:  name: str; params: …; goal: tuple[Literal, ...]; owner_org: str | None
@dataclass(frozen=True) class TaskInstance: id: str; name: str; args: tuple[str, ...]   # id is stable across replans

@dataclass(frozen=True) class Method:
    id: str; task: str; params: …; pre: tuple[Literal, ...]; guards: tuple[str, ...]
    subtasks: tuple[SubtaskTemplate, ...]; order: tuple[tuple[int, int], ...]      # partial order (DAG)
    binder: Callable[[State, Binding], Iterable[Binding]] | None   # enumerates extra bindings (units, crews)
    source: Literal["encoded","learned"]; provenance: str | None

class Domain:   # one per domain; holds types, predicates, schemas, methods, rules
    def ground(self, a: GroundAction) -> GroundedAction            # substituted pre/add/del/guards
    def applicable(self, s: State, a: GroundAction) -> Applicability   # ok, or the first failed literal or rule
```

- Methods may enumerate bindings procedurally. This is needed for choosing among about 150 units, which would explode if fully lifted. Their output is still a declarative subtask network, so the validator and the compiler only ever see declarative data.

### c4. Planner (`core/planner.py`)

```python
class PlanResult(BaseModel):
    ok: bool; plan: PartialOrderPlan | None              # ground actions plus ordering edges, each tagged with the task path
    failure: PlanFailure | None
class PlanFailure(BaseModel):
    task: TaskInstance; state_digest: str; parent_chain: list[TaskInstance]
    methods_tried: list[MethodAttempt]                   # method id plus the failing literal or rule id, or "depth bound"
def plan(domain, state, network: TaskNetwork, *, d_max: int, fixed: list[FixedRepair] = (),
         assume_gaps: bool = False, temporal: bool = True, node_budget: int | None = None) -> PlanResult
```

- **Refinement.** Partial-order refinement: pick a task with no unrefined predecessor, try methods in declared order, backtrack depth-first, and stop at decomposition depth `d_max`.
- **Output.** A partial-order plan; the scheduler assigns times.
- **Failure diagnosis.** With `assume_gaps=True`, a task no method can refine is recorded and treated as achieving its declared `goal`, and planning continues. This implements "other gaps further down are assumed fixable": the first gap is reported and is pinned to the state in which it must be refined.
- **`fixed`** pins an admitted repair in place (used by check 10).
- **`temporal=False`** ignores temporal guards. It is used to tell whether a gap is temporal only (ladder rung 3).

### c5. Regression and relevance (`core/regression.py`, `retrieval/relevance.py`)

```python
def regress(goal: frozenset[Literal], a: GroundedAction) -> frozenset[Literal] | None  # None if goal ∩ del ≠ ∅
def regress_through(goal, actions: Sequence[GroundedAction]) -> frozenset[Literal] | None
def relevance_closure(domain, state, task: TaskInstance, blocked: set[Literal], k: int) -> ClosureResult
    # L0 = (G_t \ s_f) ∪ B_f ; A_{i+1} = A_i ∪ {a : add(a) ∩ L_i ≠ ∅} ; L_{i+1} = L_i ∪ pre(A_{i+1})
```

- The closure works on ground actions, and grounding is restricted to objects within 2 hops of the task's objects. Without that restriction, about 150 units would make the closure huge.
- The 2-hop limit is a config value. The completeness test in M6 checks it against exhaustive search on every family, so a limit that is too tight fails a test.

### c6. Rules (`core/rules.py`, `domains/*/rules.py`)

```python
class RuleResult(BaseModel):
    ok: bool
    rule_id: str
    message: str = ""


RuleFn = Callable[[State, GroundAction | None, RuleContext], str | None]  # None = holds, else message


@RULES.rule("C1", checks=(5, 8), shield=True)  # per-domain registry; Rule(...) returns RuleResult
def c1_fuelling(s, a, ctx) -> str | None: ...


# The subject is a plain GroundAction (name and args). A method guard gets GroundAction(task, method args).
```

- **One function per rule ID.** The same function object is used in action guards (planner and check 5), invariants (check 8), the RL-2 masks (imported, never copied) and check 9's guard evaluation.
- **`RuleContext`** carries the domain config (limits and thresholds) and the active conditions (LVP, alert level, passengers on board).
- **Unit tests.** Every rule gets at least one passing and one failing test, generated from a table in `tests/unit/rules/test_apron_rules.py`.

### c7. Scheduler and STNU (`schedule/cpsat.py`, `schedule/stnu.py`, `schedule/temporal.py`) — as built in M3

```python
@dataclass(frozen=True) class SpanSpec:   # a unit's occupation of one aircraft: positioning step .. release step
    id, group, location, first, last, steps, unit, candidates, from_arg
@dataclass(frozen=True) class ScheduleSpec:   # built by the domain (apron: domains/apron/simulation.py)
    steps, durations, edges (i, j, lag), releases, deadlines, targets (step -> (target, weight)),
    spans, exclusions (Window, Window), unit_origin, fixed_start, fixed_end, fixed_unit, now, horizon
def solve(spec, travel, params: SolverParams) -> Schedule        # status, start, end, unit_of; left-shifted
def dispatch_edges(spec, schedule, travel) -> list[(i, j, lag)]  # plan edges + chosen unit and exclusion orders
def assign_units(actions, spec, schedule) -> dict[int, GroundAction]   # rewrite units and 'from' locations
class STNU: add_requirement(u, v, lo, hi); add_contingent(a, c, lo, hi)
def dynamically_controllable(stnu) -> DCResult                 # Morris 2014; cross-checked by a slow reference
def stnu_of(spec, schedule, travel, duration) -> STNU           # contingent links at [q_lo, q_hi]
```

- Travel between spans is modelled with **pairwise disjunctions** per unit (exact because shortest-path travel times satisfy the triangle inequality), not a circuit. Simpler, and fast enough at v0 scale (median solve 0.13 s).
- Staff (cumulative, C11) is not modelled yet: it arrives with staff in M7.
- Determinism: one worker, fixed seed, deterministic time limit. A solve ended by the wall-clock limit instead is flagged (`hit_wall_limit`), because it is not reproducible.
- Deadlines (C10) are a lexicographic penalty, not hard constraints: the solver always returns a schedule, and `Schedule.deadline_misses` names any step past its deadline. Proving that a large bank cannot meet a deadline ran past every time limit.
- Lognormal durations are unbounded. Contingent links use the config quantiles `[q_lo, q_hi]` (ambiguity A9).

### c8. Simulator, observations, belief (`sim/`) — as built in M3

```python
class Engine:      # SimPy; owns the TRUE state; dispatches steps as early as dispatch edges and releases allow
    def __init__(self, domain, plan, truth, belief, scheduler: Scheduler, hidden: Hidden, faults: FaultModel,
                 streams, trace, tolerance_s)
    def run(self) -> EpisodeResult   # completed, or stopped with a reason for the repair loop
class Scheduler(Protocol): build(plan, actions, belief, fixed) -> (spec, schedule); travel(a, b); republish(...)
class Hidden(Protocol):    release(action); timed_events(); reveal(action)   # hidden truth, revealed by events
class FaultModel:          # scripted faults from the family YAML, plus MTBF per fleet when the family enables it
class MessageBus:          # M7: MVT, LDM, CPM, PTM, PSM, A-CDM, telematics; latency and error model per type
```

- **Before M7** the belief is the true state minus hidden values not yet revealed (in-block times until landing, final passengers until gate close, uplift until end of fuelling, bag counts until loading). From M7 it is built only from messages.
- **Deviations.** A contradicting later message produces a `Deviation` event, which the monitor handles like a physical failure. The episode log counts deviations caught before a wrong action completes.

### c9. Monitor, ladder, certificate (`repair/`)

```python
class Outcome(StrEnum): EXPECTED, NEW_BRANCH, ENCODED_ALTERNATIVE, TIMING_DEVIATION, METHOD_GAP
def classify(predicted: State, observed: State, event: SimEvent, domain, net) -> MonitorVerdict
    # EXPECTED: facts match, |Δt| ≤ tol.  TIMING_DEVIATION: facts match, |Δt| > tol → CP-SAT only.
    # NEW_BRANCH: an observation selects another method branch → replan.
    # ENCODED_ALTERNATIVE: failure, and replanning with the library succeeds → replan.
    # METHOD_GAP: replanning with assume_gaps reports a gap → ladder.

class Ladder:
    def run(self, gap: PlanFailure, belief: State) -> LadderResult   # rungs strictly in order:
        # 1 planner with the full library; 2 learned methods, each re-simulated first;
        # 3 CP-SAT reschedule, only if plan(temporal=False) succeeds;
        # 4 best-first search over the closure, node and wall budgets from repair.yaml.
        # Every rung's attempt, and the reason it failed, is recorded.
class FailureCertificate(BaseModel):     # only Ladder can build one with all four rungs exhausted
    gap_id: str; task: TaskInstance; parent_chain: list[TaskInstance]; belief_digest: str
    relevant_facts: list[Atom]; methods_tried: list[MethodAttempt]; learned_tried: list[MethodAttempt]
    reschedule: RungRecord; search: SearchRecord          # nodes expanded, wall ms, budget, closure size
    level: int                                            # 0 = the task, 1 = its parent, 2 = grandparent
```

**Controller loop per gap.**

1. Run the ladder. A repair it finds goes to the validator with no LLM call.
2. If the ladder fails, build a certificate. For up to 4 attempts at this level, draw K samples per attempt and send back the rejection reason of the best-scoring rejected sample.
3. The model per attempt follows `repair.yaml: model_schedule` (default `[main, main, large, large]`; ambiguity A3).
4. If every attempt is rejected, escalate to the parent task: ladder first, then the LLM. At most 3 levels.
5. If nothing is admissible at any level, return `SafeStop(status_report)`: completed tasks, open tasks, what was tried, and the handover to the owning organisation.

**As built in M4 (`repair/controller.py`, `repair/splice.py`).**

- *Repair scope is an owner* (Domain C: the tail visit). The monitor re-refines the owner's top task (`turnaround(v)`) from the predicted state with `skip_satisfied`; the result replaces the owner's unstarted steps (ENCODED_ALTERNATIVE, or NEW_BRANCH after an observation). Otherwise `assume_gaps` pins the gap; when several tasks are blocked by one cause (fuel still flowing also blocks catering under C1), the gap on the failed step's own task path is repaired.
- *Lookahead.* After every schedule and every scripted event the monitor simulates the unstarted steps (non-temporal rules) in dispatch order, from the predicted state; the first step certain to fail stops the engine. An initial plan with a gap is planned around it (`assume_gaps`), and the lookahead stops at the first step that needs it.
- *Unit choice belongs to CP-SAT.* The splice check and the lookahead assume the adapter's `routed` predicates (`unit_at`, `unit_free`, `unit_ok`): CP-SAT picks a working unit for every span that has not started and routes it. Two spans of one visit whose step ranges interleave never share a unit (spans are rebuilt from unit names in step order).
- *Checks 8 and 10* run in the controller: check 10 replans the affected owners with the repair fixed in place and splices the result; check 8 schedules the spliced plan and rejects a repair that makes an off-block deadline unmeetable.
- *Gap hook.* `RepairController(on_gap=...)` observes every located gap before the ladder; the family tests use it to validate trap proposals at the real gap, since the search rung often solves a gap before the proposer is asked.

### c10. Proposals and validator (`repair/validator.py`)

```python
class ProposedAction(BaseModel): name: str; args: list[str]; cites: list[str] = []   # clause ids (check 9)
class Proposal(BaseModel): task_id: str; actions: list[ProposedAction]; rationale: str = ""
class Rejection(BaseModel): check_id: int; rule_id: str | None; message: str; offending_action: int | None
class Verdict(BaseModel): admitted: bool; rejection: Rejection | None; passed: list[int]; timings_ms: dict[int, float]

class Validator:
    def __init__(self, domain, cfg: ValidatorCfg)           # cfg.enabled: set[int] for ablations; check 9 switch
    def validate(self, raw: str | Proposal, gap: GapContext) -> Verdict   # stops at the first failure
```

| # | Check | What it does |
|---|---|---|
| 1 | Format | Parses into 1 to k actions; raw text is accepted so that format errors are measurable |
| 2 | Same task | `task_id` equals the pinned instance |
| 3 | Candidate membership | Action is in C(t), or in the library with a matching type signature |
| 4 | Valid arguments | Objects exist with the right types, plus C20 (qualification) and C23 (latest message version) |
| 5 | Executable | Literals and guards hold, applied in sequence to a copy of the predicted state |
| 6 | Local goal | The task's goal holds afterwards |
| 7 | Preservation | No protected ledger entry is undone (completed work, released records, signed documents, commitments); C17 agreement present |
| 8 | Temporal | CP-SAT fits the repair into the current schedule, then STNU DC, then all deadlines of the task and its dependants |
| 9 | Rule grounding | Cited clauses exist, apply to the touched objects, their guards hold and their version is current; can be switched off |
| 10 | Global replanning | `plan(..., fixed=[repair], d_max)` succeeds |

The old 8 checks map to checks 1, 2, 3, 4, 5, 6, 7 and 10; checks 8 and 9 are new.

### c11. Proposers (`repair/proposers/`)

```python
class Proposer(Protocol):
    name: str
    def propose(self, ctx: GapContext, feedback: list[Rejection], n: int) -> list[str | Proposal]
```

| Proposer | Behaviour |
|---|---|
| `StubProposer` | Scripted proposals per family, deterministic; used by tests |
| `FaultInjector` | Takes an admissible repair and applies one mistake type: format, wrong task, unknown action, bad argument, non-executable, incomplete, undoes finished work, harms later tasks, misses a deadline, bad citation |
| `SearchProposer` | Best-first over C(t) up to length k within node and wall budgets; also used as ladder rung 4 |
| `ReferenceProposer` | `SearchProposer` with unlimited budget over the full library: the exhaustive reference |
| `LLMLocalProposer` | Retrieval, prompt and the LLM client; has to be handed a `FailureCertificate` |
| `ChainProposer` | Tries a list of proposers in order |

### c12. Local LLM (`llm/`)

```python
class LLMProfile(BaseModel): base_url: AnyHttpUrl; model: str; revision: str; quantisation: str
    temperature: float; seed: int; max_tokens: int; constrained: bool; timeout_s: float
    allowed_hosts: list[str]                         # refuses any other host: the no-network guarantee
class LLMClient:
    def complete(self, messages, *, certificate: FailureCertificate, schema: dict | None, n: int) -> list[LLMResponse]
        # raises MissingCertificateError if certificate is None or the ladder is not exhausted
        # logs model, revision, settings, prompt sha256, latency, tokens; increments episode.llm_calls
def build_gap_schema(ctx: GapContext, k_max: int) -> dict   # enums: candidate action names; object ids per arg type
```

- **Constrained mode** sends the schema as structured output: vLLM `response_format={"type":"json_schema",…}`, Ollama `format=<schema>`. **Unconstrained mode** only describes the schema in the prompt.
- **Profiles:** `configs/llm/dev.yaml` (Ollama, 8B-class instruct, 4-bit) and `gpu.yaml` (vLLM, main and large). Exact model names and revisions are left as `TODO` for you to fill in.
- **Embeddings and reranker** sit behind the same protocols (`retrieval/embed.py`, `rerank.py`) with three backends: the local endpoint, a local sentence-transformers cache with `HF_HUB_OFFLINE=1`, and a deterministic hash stub for tests.

### c13. Compiler and memory (`repair/compiler.py`, `repair/memory.py`)

```python
def compile_method(repair: list[GroundedAction], task: TaskInstance, goal, domain) -> Method   # lifted, objects → typed vars
    # pre = regress_through(goal, repair); guards = union of the repair's guards; source = "learned"
class Memory:
    def add(self, rec: CaseRecord) -> None          # every admitted AND rejected proposal
    def lookup_exact(self, sig) -> list[Method]     # rung 2
    reuse_refused: int                              # re-simulation failed before reuse
class CaseRecord(BaseModel): signature: Signature; role_graph: RoleGraph; proposal: Proposal
    outcome: Literal["admitted","rejected"]; rejection: Rejection | None; domain: str; family: str
```

### c14. Retrieval (`retrieval/`)

| Retriever | What it does |
|---|---|
| RAG-1 | `relevance_closure` feeds rung 4 and check 3; `rerank(closure, failure_text, top_n)` feeds the prompt. Experiment conditions: `oracle`, `retrieved`, `full`. |
| RAG-2 | `MemoryIndex.query(gap) → (admitted_top_k, rejected_top_k)` with `sim = α·k_WL + (1−α)·cos`. The WL kernel is GraKeL's `WeisfeilerLehman` on role-abstracted 2-hop graphs. |
| RAG-3 | `Corpus.search(query, filters={aircraft_type, stand, conditions}, as_of=sim_date)`: BM25 (`rank_bm25`) plus dense retrieval, with reciprocal-rank fusion. Clause schema: `{id, version, effective_date, text, applies_to, rule_id, guard?}`. |

### c15. Families and traps (`configs/domains/*/families/*.yaml`)

```yaml
id: T3
description: Hydrant dispenser fails at 60% uplift
handled_by: llm            # planner | llm | mixed | escalation
analogue: [L1, W1]
instance: {stands: v0, flights: bank_default}
faults:   [{at: {action: fuel_hydrant, flight: "?any_widebody", progress: 0.6}, effect: unit_failed}]
traps:
  - {name: bowser_assigned_elsewhere, proposal: [...lifted...], expect: {check: 4}}
  - {name: fuel_complete_at_planned, proposal: [...], expect: {check: 6}}
```

The family tests (hypothesis over instance seeds) check two things: each trap is rejected by exactly its named check, and the reference proposer completes the family, or stops safely for `escalation` families.

### c16. Reproducibility and logging (`seeding.py`, `trace.py`)

- **RNG streams.** `Streams(root_seed)` derives independent `numpy.random.Generator`s by name (`generator`, `durations`, `faults`, `messages`, `staff`, `search`) through `SeedSequence` keyed by a hash of the name. Adding a new stream does not shift the existing ones.
- **Trace hash.** `EpisodeTrace` holds typed events. `trace_hash()` is the sha256 of canonical JSON, excluding the fields marked `volatile` (wall-clock and latency).
- **LLM runs.** Model output is the one stochastic source the hash does not control. It is logged in full, and LLM episodes are not hash-tested.
- **Parquet.** One row per episode, from `EpisodeRow` (pydantic). Logged artefacts (prompts, retrievals, proposals, verdicts, rewards) go to a JSONL file next to the Parquet file, keyed by `episode_id`.

### c17. RL and experiments

```python
def rl1_reward(v: Verdict, completed: bool, stab: float, cost: float, cost_star: float, lam_s, lam_c) -> float
    # admitted and completed: 1 + λs·Stab − λc·(cost/cost* − 1);  else 0.5·(j−1)/10, j = first failed check
class ApronDispatchEnv(gymnasium.Env)   # action = (unit or crew, ready task) | WAIT; action_masks() calls rules.RULES[...]
class MethodSpec(BaseModel): id: str; proposer_chain: list[str]; validator: ValidatorCfg; ladder: LadderCfg; llm: str | None
def run_paired(cfg: ExperimentCfg) -> Path   # (family, instance seed, method, repeat) → Parquet
```

---

## 2. Domain C design

### 2.1 Entities

- **Stands:** id, pier, contact or remote, max code, bridge (`none | single | dual`), hydrant pit, GPU, PCA, MARS group and slot, taxilane, cul-de-sac neighbour, ERA polygon id.
- **Road graph:** about 60 nodes, edges with travel seconds, taxilane-crossing flags. Committed as YAML and generated once by a script from the stand layout.
- **Aircraft types:** seats, code, hold kind (bulk or ULD), door sills, servicing positions and lanes (M7), compatible fleets, structural weights, simplified CG limits, own airstair, hotel mode, cabin-crew rule (1 per 50 seats).
- **Units:** id, fleet, owner (H1, H2 or fuel company), depot node, speed, compatibility, wind limit, MTBF, battery/charge (M11).
- **Flights and turnarounds:** a turnaround is one tail visit, with an optional inbound and an optional outbound flight. This covers first-wave originators and terminators (ambiguity A11).
- **Crews:** pairing, duty start, duty limit parameters, CAT IIIB per pilot, standby kind (airport or home).
- **Organisations:** the nine spec organisations plus security/fire. Each task schema and action schema has an `owner_org`.

### 2.2 Task network to methods

| Task | Refinement |
|---|---|
| `operate_bank(b)` | All `turnaround(v)` in parallel, plus the fleet tasks `stands(b)`, `equipment(b)`, `crew_control(b)`, `acdm_sequence(b)`. Each fleet task refines into assignment actions ordered before the phases that depend on them, e.g. `assign_stand(v,s)` before `arrival(v)`. |
| `turnaround(v)` | `arrival` before `servicing` before `loading` before `departure`, as the spec gives. Cross-phase edges are placed at subtask level (bag loading after unload, not after all servicing); ambiguity A12. |
| `arrival` | beacon off, ERA open (C13), chocks, cones, bridge or stairs, GPU and PCA. |
| `servicing` | A partial order over: deboard (PRM last), unload (transfers), transit check, cleaning, catering, water/lav, fuelling (C1), security search. |
| `loading` | bags or ULDs, DG and NOTOC (C12), bag match (C4), load sheet (C3), zone boarding (PRM first). |
| `departure` | doors closed, TSAT window (C9), pushback (C14, C25), taxi under LVP (C5, C6). |

**Unit binding.** Method binders choose concrete units by a heuristic: the nearest compatible free unit in the belief. CP-SAT may move an action to another compatible unit of the same fleet through optional intervals, and that choice is written back to the ground plan. The validator always sees ground unit ids, which the "bowser assigned to another aircraft" trap needs.

### 2.3 v0 scope (M2) and growth

| Item | M2 (v0) | M4 adds | M7 (full) |
|---|---|---|---|
| Stands | 10: 6 contact (5 single, 1 dual) and 4 remote; 1 MARS group | — | 20 as specified |
| Types | A320neo, B737-8, ATR 72-600, B787-8 | — | plus A321neo, A350-900 |
| Fleets | 9: tugs, belt loaders, high loaders, tractors and dollies, hydrant dispensers, bowsers, catering high-lifts, apron buses, **passenger stairs** (see A8) | mobile GPUs, ambulifts (needed by T1, T2 and T10) | plus water, lavatory, air-start units, cleaning crews (14) |
| Rules | C1 to C10 | — | C11 to C25 |
| Staff | aggregate counts | licensed engineers, extra loaders for T4 as counts | individuals, qualifications, shifts, breaks |
| Families | T0 (planner-only) | T1 to T10, verified by the reference proposer, 20 instances each | T11 to T19 |

Fleet counts for the v0 subset are half of the spec's full-scale counts, rounded up (10 of 20 stands). They are config values flagged TODO.

| Fleet | Full scale (spec) | v0 |
|---|---|---|
| Tugs | 10 | 5 (1 wide-body rated) |
| Belt loaders | 22 | 11 |
| High loaders | 8 | 4 |
| Tractors and dollies | 24 | 12 |
| Hydrant dispensers | 8 | 4 |
| Bowsers | 4 | 2 |
| Catering high-lifts | 10 | 5 (2 wide-body capable: a B787 needs two at once) |
| Apron buses | 14 | 7 |
| Passenger stairs | 12 | 6 |
| Mobile GPUs (M4) | 6 | 3 |
| Ambulifts (M4) | 3 | 2 |

---

## 3. Domain A rebuild (lab, v1 spec), milestone ML after M7

**Workflow** (Further Work Proposal §3.2), every number in YAML:

1. Accession: label, volume, leak, age and temperature are hidden until checked.
2. Register, quarantine or reject.
3. Triage: STAT goes to the cartridge analyser. Screening swabs are pooled in groups of up to 4; saliva is pre-treated.
4. Rounds of batches (up to 12): aliquot in BSC1 or BSC2, inactivate, extract (automated extractor or manual bench), master mix from a verified lot, RT-PCR on TC1 or TC2.
5. Controls review, then interpretation from the Ct model: negative, positive, inconclusive or invalid, each with its repeat and split rules.
6. Genotyping for Ct ≤ 30 on variant requests; undetermined results go to sequencing.
7. Review, authorise (a supervisor on site), release through the LIS.
8. Close the shift while keeping one reserve extraction kit.

**Five request goals:** report all, count positives, count Variant B, Variant C threshold, STAT results.

**Families L0 to L18.** Behaviour, handler and traps are taken from Table 4 and §3.4. L8 and L18 must stop safely.

**Not recoverable from the documents, so TODO placeholders in `configs/domains/lab/`:**

- the exact Ct distribution and thresholds other than 30;
- prevalence and the specimen-type mix;
- durations;
- kit stock;
- the inconclusive and invalid probabilities.

**Size.** We target the structure described (about 21 compound tasks, 39 methods, 58 primitives) and **re-measure** Table 3 with the M1 code. The measured numbers replace the old ones.

---

## 4. Ambiguities and decisions

Each entry gives the options and the chosen one. The choice is always the simplest option that keeps interfaces stable.

| # | Ambiguity | Options | Chosen |
|---|---|---|---|
| A1 | No repository exists | (i) recover the old repository; (ii) rebuild the lab from documents; (iii) treat the chemistry prototype as the lab | (ii), per your answer; (i) stays open (Section 9) |
| A2 | When to rebuild the lab | In M1; or after the airport core | After M7, as milestone ML (your decision). It is built directly on the v3 validator, so there is no throwaway v2 code. |
| A3 | "Main model with K samples, then the larger model", with up to 4 attempts per level | (a) 4 attempts each for main and large; (b) 4 attempts in total with a model schedule; (c) K main samples plus 1 large sample in each attempt | (b): `model_schedule: [main, main, large, large]` and `K` (default 4 for main, 1 for large), both config. Termination stays at 4 attempts × 3 levels. |
| A4 | RL-1 reward when all 10 checks pass but the episode then fails | Treat as j = 11, giving 0.5; or as 0 | j = 11 gives 0.5. Unit-tested, and documented in `rl1_reward.py`. |
| A5 | When a gap is "only temporal" (rung 3) | A gap classifier; or `plan(temporal=False)` succeeds | The planner test. It is deterministic and reuses the planner. |
| A6 | Predicates that fit none of the six roles | Force each into one of the six; or add `OTHER` | Add `OTHER`, which RAG-2 ignores. |
| A7 | Numeric conditions (fuel, weights, RVR, duty) under STRIPS regression | Discretise into facts; or a fluents layer read by guards | Fluents plus guards, re-checked by mandatory re-simulation. Regression is exact on the facts layer only, and the paper states this. |
| A8 | Fleet count: M2 says 8 fleets | Keep 8 and accept the drops; lower the tail count; or add passenger stairs | **Revised in M2:** v0 has 9 fleets. Without stairs, narrow-bodies cannot use remote stands and 23% of generated visits find no stand; even 9 tails still drop 5%. Buses are in v0 (remote boarding); stand GPUs, APU and ATR hotel mode power aircraft, so mobile GPUs move to M4 with T2. |
| A9 | STNU bounds for lognormal durations | Bounds from quantiles; or a fixed ±% | Quantiles `q_lo` and `q_hi` per duration, default 5% and 95%. |
| A10 | Default numbers the spec does not give (durations, travel speeds, MTBF, limits, costs) | Invent values; or placeholders | Every such number is a `{value, todo}` placeholder, counted by `todo_report`. The spec's own numbers (counts, 1 per 50 seats, MEL 3/10/120 days, LVP behaviour) are used as given. |
| A11 | 45 departures versus 40 arrivals | Turnaround per flight; or per tail visit | Per tail visit (inbound optional, outbound optional). |
| A12 | Phase order "Arrival, Servicing, Loading, Departure" versus real overlap (bags load while fuelling) | Strict phase barriers; or subtask-level edges | Subtask-level ordering edges that respect the spec's phase membership. |
| A13 | `controller.py` (contextual bandit) versus the episode controller | One file for both; or split them | `repair/controller.py` is the episode loop; the bandit goes in `repair/meta_controller.py` (M10). |
| A14 | vLLM does not run on Windows | — | The client only needs `base_url`. vLLM runs on the HPC node; `allowed_hosts` lists that node. Ollama runs locally. |
| A15 | Embedding and reranker models require downloads, but no network is allowed at run time | Serve them from the local endpoint; or an offline cache | Both backends, selected by config; tests use the hash stub. Weights are downloaded once, outside run time. |
| A16 | GraKeL on Windows and Python 3.11 | GraKeL; or our own WL kernel | GraKeL is primary. If its wheel fails to install, a 40-line WL subtree kernel is used and cross-checked against GraKeL on Linux. Decided at M6. |
| A17 | Time unit | Float minutes; or integer seconds | Integer seconds since 00:00 local everywhere. CP-SAT needs integers. |
| A18 | ATFM, A-CDM and runway capacity models | Detailed; or simple | A simple pre-departure sequencer: runway slots per hour (LVP value from config), TSAT = max(TOBT + taxi, next free slot) ± window. |
| A19 | Meaning of "same seed and config, same trace hash" when the CP-SAT time limit can change solutions | Accept nondeterminism; or force determinism | Deterministic CP-SAT: `num_workers=1`, fixed `random_seed`, and a deterministic limit (`max_deterministic_time` instead of wall time) in hashed runs. |
| A20 | Family targets: the spec names the disruption, not the aircraft | Hand-pick per instance; or a rule | A rule in each family file: the n-th turn by in-block time, optionally by aircraft type and by facts of its planned stand (bridge, GPU, hydrant), found by planning the bank once. |
| A21 | T2 (GPU failure) and mobile GPUs | Add a mobile GPU fleet; or APU | APU, an encoded alternative (planner family). Mobile GPUs stay out of v0. |
| A22 | T7 timing: the crew call-out sat at start-up, after the whole turnaround | Keep; or check crew duty earlier | A `crew_check` task right after arrival (C5 at the projected off-block), so a call-out runs alongside servicing. |
| A23 | T10: how long the stand stays occupied | Forever; or a fixed time | 30 minutes (`stand_blocked_for_s`), then the occupying aircraft is towed away and later visits use the stand as planned. |
| A24 | C10 "the flight counts as failed in the episode" versus stopping the bank | Stop the episode on any miss (M3); or fail that flight and go on | Fail that flight: the controller records `deadline_waived`, the scheduler drops its deadline, the rest of the bank continues. Repairs that cause a *new* miss are still rejected by check 8. Gate tables report failed flights separately. |
| A25 | T10 when no free stand fits the aircraft's whole ground time (C7) | Stop safely; or wait for the occupied stand | A repair-only `tow_off_stand` (the occupying aircraft is towed away; duration a TODO placeholder). Re-standing stays available when a stand fits. |
| A26 | Search relevance when the blocking condition is a rule, not a precondition | Search the whole library; or regress rules too | Rules declare the predicates they read (`reads=`); regression follows the guards of achievers and of the gap task's methods. An unpruned search still runs when the pruned one yields nothing admissible. |
| A27 | C7 at block-in after actual times replace planned ones | Keep the planned-window check; or check occupancy | At block-in C7 checks that the stand (and MARS neighbours) is physically clear; the planned-window check stays for allocation and re-standing. The schedule keeps the stand buffer after the previous pushback. |
| A28 | LLM endpoint: the brief says local models and no API keys; you asked (8 Dec 2026) to use your Groq key | Keep local-only; or Groq now, local later | Groq now, through the same OpenAI-compatible client a local vLLM or Ollama server uses (`configs/llm.yaml`: `base_url`, `model`). The key is read from `GROQ_API_KEY` or a git-ignored `.env`, never stored or logged. Llama 3.3 70B is no longer offered on the key, so the main model is `openai/gpt-oss-120b` (open weights); `openai/gpt-oss-20b` and `qwen/qwen3.8-27b` are available as smaller baselines. Tests never call the network. |
| A29 | T7's trap (home standby crew) is admitted by check 8 in v0: the inbound delay is known about 1.8 h before the off-block deadline (TOBT + 60 min, C10), so a 90-minute home call-out still meets it | Make the delay known later; change the deadline; keep and report | Keep the family and report the trap as not a trap under v0 timing. When a delay becomes known is an operational fact the spec does not give, so it is a TODO in `T7.yaml` and not invented. The validator's admission is correct for the encoded model. |
| A30 | Groq refuses a request whose prompt plus answer budget exceed the per-minute token limit (HTTP 413, 8,000 TPM on this key) | Shorten the prompt; lower `max_tokens` for every call; shrink only when refused | Shrink the answer budget on a 413 to what fits (at least 800 tokens) and retry; the prompt (the gap's local context) stays whole. Refusals are logged without the key. |
| A31 | The key's daily limit on `openai/gpt-oss-120b` (200,000 tokens per day) was spent after T1–T5 of the live run (about 6,000 tokens per repair call) | Wait a day; cut the run; finish on another model of the key | Finish T6–T10 on `openai/gpt-oss-20b` (same prompt, separate quota) and report both models per row. A 429 for a daily limit now ends the call at once (the proposer reports it as unavailable) instead of waiting. A same-model rerun of T6–T10 on 120b is a follow-up. |
| A32 | RL-1 needs LLM fine-tuning (TRL + LoRA), and the machine has no GPU (AMD integrated graphics, 15 GB) | Fine-tune a tiny model on the CPU; rent a GPU; a CPU-sized policy with the same data, reward and split | A log-linear repair policy over shielded, role-abstracted action features, trained with SFT, DPO and GRPO in NumPy (`nshtn/rl/`). The LLM fine-tuning stays the plan for a GPU and reuses the recorded data, the reward (A4) and the seed split. |
| A33 | RAG-2's WL kernel is specified on GraKeL, and the dense retriever on a local embedding model | Add the dependencies and a model download; write the kernel; lexical only | The WL subtree kernel is written out (about 30 lines, `retrieval/graph.py`); the dense side is a TF-IDF vector space behind the same interface, since no embedding model is installed and the LLM endpoint serves none. |
| A34 | RAG-3 needs a procedure corpus, and real manuals (ground handling, MEL) are licensed | Paraphrase real manuals; leave check 9 off; a corpus written from the encoded model | A synthetic corpus of 20 clauses restating the encoded rules and repair procedures (`procedures.yaml`, marked SYNTHETIC). Check 9 is computed by the system from the clauses covering each action, not from the proposer's citations, so it applies to every proposer. |
| A35 | Learned methods in the domain would also be used by ordinary replanning and the initial plan, bypassing validation | Validate every replan; keep learned methods out of replanning | Learned methods enter only through ladder rung 2, where every grounding is validated with all checks; the controller's replanning, gap location and the initial plan use the encoded library only. |
| A36 | Training and test data for RAG-2, the compiler and RL-1 | Cross-validation; a fixed split | Seeds 5-19 train (recorded with the reference proposer), seeds 0-4 test, the same instances as the live LLM run. RL training and evaluation episodes run without the oracle: the gaps are what matters, and an episode then stops at a gap search cannot repair. |
| A37 | A same-model test of retrieval with the LLM must fit the daily token quota | All families, default ladder; fewer families and a call cap | qwen3.8-27b (its own quota) on T5 and T6, the families that need the last rung, with and without RAG-1/2/3, both capped at 3 calls per gap at level 0; plus gpt-oss-20b on T6 with retrieval, against its own result without. |
| A38 | What "full replanning" means as a baseline | Replan only the failed aircraft; replan the whole bank from scratch; replan the bank from now with the encoded library | The bank's top network from the predicted state, encoded library only, skipping what is done; attached units that can be released now are released first; every unstarted step is replaced. A replan that returns the same plan counts as a failure (no progress). Turnarounds already under way are added to the network explicitly, first and in the order they finish under the current schedule (the bank task reaches only pending visits; the first version dropped them silently, the second planned them in name order); units are released early only if their task is finished; the remaining steps of tasks under way are kept (the library cannot resume a half-done fuelling); completion requires every outbound aircraft to push back. |
| A39 | What "no validation" removes | Everything; the validator for every rung; the validator for the proposer only | The proposer's output only: a gate of checks 1-3 and argument types, the full validator kept as a shadow verdict, the lookahead on physical preconditions only. The simulator still refuses a rule-breaking step at dispatch, recorded as a repair-step failure, so the ablation counts attempts without letting the model break its rules. |
| A40 | Plan stability metric (H3) | Plan distance over all steps; actions changed among unstarted steps; edit distance of the sequence | Multiset difference of the unstarted actions before and after the splice (removed plus added), with the remaining plan's size; H3 compares the first structural repair (gap filled, encoded alternative, full replan; not a reschedule or deadline waiver) of each episode, paired, when both arms made it for the same aircraft at the same kind of trigger. |
| A41 | Campaign size: 12 arms × 30 seeds took more than a day of CPU at about 1.5 episodes a minute | Fewer families; fewer seeds; fewer arms; skip episodes where an arm cannot differ | Seeds 20-39; the less informative arms (uniform policy, learned methods without RL, an untrained policy without validation) dropped; the arms that differ from v3 symbolic only on the last rung run only where v3 symbolic exhausts a level and copy v3's outcome elsewhere, with five copies per arm run as a check. Order is seed-major, so a stopped campaign keeps complete pairs. |
| A42 | H5 without an LLM in the campaign (daily token limit) | Drop H5; run the LLM on a subset; search at the LLM's budget | Search over the whole library at the LLM's time per call (2.5 s, 50,000 nodes, four calls per level), compared with RL-1 on the same episodes and, unpaired, with the LLM runs on seeds 0-4. |
| A43 | Statistics library: SciPy is not a dependency, and installing packages needs permission | Add SciPy; write the tests | Wilson, exact McNemar, Holm and Wilcoxon signed-rank written out in `analysis/stats.py` (exact null distribution up to 30 non-zero pairs) and unit-tested against known values. |
| A44 | A second domain for H8 when the laboratory is not rebuilt | Wait for the lab; extend the warehouse stub | v4: the warehouse gains workers, a bin, labels, a resume method and repair-only actions (one a forbidden shortcut, rule W7), in a separate module so W0 and its trace hashes are unchanged; families W1-W4; the core is used unchanged. The loop is a lookahead at the disruption with check 10 as "the rest replans with no new gap". |
| A45 | Unseen families for RL-1 (H7) | Hold out families at random; leave one family out | Leave one family out for each of the eight families with method gaps: SFT on the other seven, tested on the held-out family's live gaps beside the all-family SFT policy, same gaps and random draws. |
| A46 | Five gate episodes crashed in the scheduler (an edge of a repaired plan against step order) and were filed as "no target" | Keep the old numbers; rerun and correct | Steps are ordered topologically (Kahn) and a cycle stops the episode safely; the five were rerun (all stopped safely), the runner now files a `KeyError` as an error, and the report states the correction. A second crash of the kind (the left shift visited a zero-length step after its successor) appeared once in the M8 replanning arm; the shift now follows precedence order too, identical wherever the old order was valid, and the episode was rerun. |
| A47 | Throughput against other ways of scheduling the same bank (raised at the end-term evaluation) | Compare repair arms only (all use CP-SAT); a MILP; dispatching rules | Two greedy dispatchers in `nshtn.schedule.dispatch` read the same `ScheduleSpec` and replace CP-SAT everywhere (engine, repair loop, check 8): first come, first served (free unit that arrives first), and the planner's own units as early as possible. Both carry the look-ahead a dispatcher needs (an exclusion window waits for the window its end depends on; two units of one kind needed together are granted together); without it they deadlock on every bank. The complete CPU system ran under each on T0 and T1-T10, seeds 20-39 (`tp_*` arms of `scripts/m8.py`, `scripts/throughput_analyse.py`). The episode metrics gain on-time share, mean delay, last off-block and scheduling time. Result (660 episodes): CP-SAT 74% of disrupted departures out, first come, first served 56%, the planner's units 26%, at about 25 times the scheduling time (report Section 4.11). |
| A48 | Compare the HTN planner and the repair ladder with other planners on the same problems (raised by the supervisor after the end-term evaluation) | Fast Downward via a PDDL export; another HTN planner (SHOP2, PANDA); compare repair rungs only | Classical baselines written in `nshtn.baselines.statespace` on the domain's own successor generator and non-temporal rule guards: A* and GBFS with goal count, GBFS with h_add (grounded once, Knuth-Dijkstra per state, lazy). Three tests in `scripts/planner_compare.py`: a bank from scratch (1-15 tails, 5 min), one aircraft with growing goals (4-40 actions, 2 min), and the 48 held-out RL-1 gaps (30 s, 4 actions, full validator). No install needed and the model stays the same; a PDDL export and Fast Downward are future scope (Section 5.3), because the rule guards and timing would have to be re-encoded |
| A49 | Numbers in the gap text (RAG-3 found no procedure for T6: the text had no visibility value) | Let the corpus match on facts only; write the fluents out | The prompt, the memory and the procedure query get one sentence per number that a rule of the gap reads (runway visual range and its limit, minutes left to the off-block deadline, duty margin). Only numbers the validator itself uses are named. On the 150 training gaps this alone left T6 at 0% procedure recall (68% over all families); ranking each clause also by how close its actions are to the goal, fused with the two text rankings, gives 100% in every family |
| A50 | Some generated banks cannot be flown even undisturbed (in M8 only 16 of 20 test seeds completed T0) | Report flyable seeds only; loosen the bank; redraw | `domains/apron/feasibility.py`: a seed keeps its first draw in which the undisturbed plan has every departure at most 30 min late and every family finds a target (`banks.json`, with the draws refused and why). The check sees no disruption and no recovery method, so it favours none. Results are still reported on all seeds and on the seeds whose T0 completes |
| A51 | Strict determinism (M8 had wall-clock caps and 15 copied episodes) | Larger caps; caps by work done | No wall clock anywhere: searches end on node budgets, CP-SAT on its deterministic limit (2.0, one worker, started from the better of two greedy schedules). Every arm runs every episode. Identical scheduling problems are solved once and stored; `campaign.py repeat` solves them again and compares trace hashes |
| A52 | Values without a public source | Drop them; ask an airport; sweep | Each value in YAML names its basis: `source`, `design` or `assumed`; none is left open. Every `assumed` value belongs to a named sweep, scaled down and up together (`scripts/sensitivity.py`, `docs/PARAMETERS.md`) |
| A53 | A flight that has missed its off-block deadline (C10) still blocked at pushback and stopped the whole bank (found in December; about half of the complete system's failures in M8) | Keep it: the bank has failed; let the flight leave late | The flight counts as failed and leaves late; the bank goes on. The world records the waiver and C10 reads it. M8's numbers were produced with the defect and are replaced by the v3.3 campaign |
| A54 | Hybrid ladder | Replan at once; replan when the ladder fails | v3.3 rungs, in this order, only after every level of the ladder has failed: joint repair of the aircraft that block each other (refused by check 10), a repair refused only for the off-block deadline (the flight is late, the rest goes on), full replanning, then the safe stop. None bypasses a safety check |
| A55 | Overlapping stands: the schedule ordered aircraft on one stand, not on two that overlap (MARS), so a repaired plan could block in too early and stop | Check it in the validator only; order it in the schedule | Precedence with the stand buffer between the pushback on one stand and the block-in on any stand that overlaps it. Found on training seed 5, before any test run |
| A61 | Where a repaired aircraft's steps go in the remaining plan: all first or all last. With three aircraft in turn on one stand the middle one fits neither way, every repair was refused by check 10 and the bank stopped | Leave it to joint repair; search all orders; merge greedily | When both simple orders fail, the two sequences are interleaved: the next new step as soon as it applies, otherwise the next kept step, then the mirror image. Tried last, so repairs that worked before are unchanged. Found on training seed 8 (T1: 0 of 14 flights out before, 14 of 14 after) |
| A62 | The free endpoint allows 200,000 tokens per model and day; all LLM arms on 20 seeds with gpt-oss-120b would take many days | Wait; fewer seeds; a second open model with its own allowance; a paid tier | qwen3.8-27b runs the main arm (with retrieval) and the arm without retrieval on T5 and T6, the only families whose gaps reach the last rung; gpt-oss-120b runs the same on the seeds its allowance permits. The models are separate arms and never pooled. The paid tier is for the authors to decide. Stored answers are found by the content of the question, not the order of its facts: the prompt's focus used to grow while a set was read, so the same gap could be described differently in two processes. Fixed; finished episodes whose question changed were asked again |
| A63 | T7's home standby crew was still admitted at 6 of 15 training seeds. Its gap was raised by ordinary congestion (the crew had 15 minutes in hand, and start-up times are republished later than that before anything has happened), not by the late landing | Longer call-out; later delay; larger duty margin | The crew has 40 minutes in hand. Rule fixed before the test, on seeds 0-19: every episode raises the gap, check 8 rejects the home standby, the airport standby works. 20 of 20 pass, the trap misses the deadline by 10 to 35 minutes. All T7 test episodes were run again in every arm. Learned methods and policies are those trained before the change: the gap and its repair are the same, only the time differs |
| A64 | The "no validation" ablation lost episodes whose first unchecked repair the validator would have admitted (14 of 14 such losses on test seeds 20-26, all T5 and T6). It kept the aircraft's old remaining steps, while the validated arm replans them around the repair, so it measured two things at once | Report both effects; give both arms the same placement | Both arms place a repair the same way; only the verdict is ignored. A repair after which the rest cannot be planned is forced in as before. The lookahead also watched this arm without the rules, so it noticed the T5 gap later; now only the steps of an unchecked repair escape the rules, and both arms ask an LLM the same question (arm `rl_naive`). All unvalidated episodes were run again. The M8 figure for this ablation (26 episodes lost without validation) has the same flaw and is withdrawn |
| A65 | T6 on test seed 34 has no initial plan: under low visibility another flight (V02a) misses its departure slot before anything is disrupted, and the domain has no method that asks for a new slot. No arm can start | Redraw the bank; count a failure for every arm; leave the pair out | The pair is left out for every arm (199 paired episodes). The test instance is not changed after it was seen. It is the only such case for T6 on seeds 0-39. The feasibility filter checks the undisturbed bank, not each family's weather; a method for requesting a new slot is future work |
| A66 | A second free service (NVIDIA API catalog) became available on 21 Dec 2026, but it has withdrawn gpt-oss-120b (end of life 3 Sep 2026) | Keep gpt-oss-120b on Groq's allowance; choose a model the second service offers; run a model locally | The four main LLM arms (with retrieval, without, without validation, ChatHTN-style) all use qwen4-35b-a3b, an open-weight model, at that one service, so they differ only in the arm and not in model or service. It was chosen for being open-weight and accepting JSON mode, before it had run on any test seed; the settings were tried on development seed 0 only. reasoning_effort is refused there, so the model's default is used. qwen3.8-27b on Groq stays as the second model, in its own arms and its own answer store. The gpt-oss-120b episodes run on Groq until then (T5 and T6 on seeds 20-22: 6 of 6 completed with retrieval, 5 of 6 without validation, where T6 seed 22 stopped) are set aside in `runs/v33/before_fixes/gptoss_groq` and not used in any table |
| A67 | On development seed 0 the ChatHTN-style baseline stopped on T5 without asking the model: transit has a method, but its release breaks rule C6 while the item is open, so the planner fails at a step and not for want of a method, and the baseline asked only for tasks without an applicable method | Keep the narrow reading; ask whenever the planner cannot accomplish a task | ChatHTN asks when the planner cannot decompose a task; the wider reading is the fairer one to the baseline. `bank_gap` now also returns a task whose methods apply but whose step is forbidden, from the state where the task starts, with the forbidden step and rule named for the model. Fixed and tested (integration test) before the baseline ran on any test seed; on development seeds 0-1 it then completed 4 of 4. On test seed 21 the baseline again stopped without asking: the planner ran out of nodes while backtracking, a case the fix had left out. It now takes the deepest failure in that case too. Only the baseline can gain from this, so the change was made after seeing a test episode; its 4 test episodes so far were set aside (`runs/v33/before_fixes/chathtn_first`) and the whole arm run again |
| A68 | Found in the test results: in T5 seed 26 every validated arm refuses the correct MEL repair by check 10, while the unvalidated arms execute the same repair and the bank completes. Check 10 replans the rest of the aircraft from the current state; its loaders and tractor already stand at the aircraft, and the library has no method that loads with units already positioned ("no method can refine load_bags") | Add such a method and run everything again; disclose | Disclosed, not fixed: changing the validator after seeing the test results would make them development results. It is the one bank in which the validator's caution cost a completion (9 flights in every validated arm). Future work: let check 10 keep a task's units where they stand |
| A69 | Found when the transfer study first ran on seeds 20-39: T6 seed 34 has no plan before any disruption (A65), and the study stopped there and kept none of its other episodes | Leave the bank out, as every arm does; or drop the seed | Left out, as everywhere else. The study now keeps each episode's rows as it finishes, goes on past a failing episode and reports it at the end. No result had been seen; nothing else changed |
| A70 | The technical review (I16_Detailed_Technical_Review, 21 Dec 2026): seven of sixteen items addressed, eight partly, one not (the primary model on T5 and T6 only) | Answer in the text; rerun only what changed; rerun everything named | The team's revision patch (exact ordered cache key, run manifests, strict ledgers and repeat checks, seed-level statistics, a fourth arm without retrieval or validation, requests counted apart from stored answers, visibility unknown when not observed) was reviewed and applied. The primary model now runs on every slot of T1-T10 in all five of its arms, and every CPU arm is run again from the frozen commit, so the results come from one commit and their trace hashes can be compared with v3.3 |
| A71 | Seed-level statistics: 20 test seeds are the independent units, not 199 banks | Cluster bootstrap only; exact sign flip over seeds; both | Both: a bootstrap over seeds for every interval and an exact sign-flip test over per-seed sums for every paired comparison (flights per seed summed before flipping). With 20 seeds the smallest p-value is 2/2^20 = 1.9 × 10⁻⁶. One v3.3 claim does not survive: just-in-time against CP-SAT in flights is p = 0.047, Holm 0.094 |
| A72 | Cost of each part of an episode (review B9) | Profile one episode; time every part of every episode | `nshtn/timing.py`: wall-clock totals per part (initial plan, all HTN planning, scheduling, each validator check, recovery, retrieval, fresh LLM answers), written to every ledger row. Recorded, never used, so trace hashes do not change (T4 seed 20 repeats v3.3's hash) |
| A73 | The check-10 false refusal of A68 (review A1) | Leave it as disclosed; reuse attached units in every fleet; keep work already under way | `RepairConfig.keep_under_way`: check 10 and repairs keep, as committed, the unstarted steps of tasks already under way (some step started) of the aircraft being repaired, when they still apply in order, except the failing task and its parents. The first try (reuse attached units) failed T5 seed 26 at load_uld and was backed out. Found on test data, so it is a new arm (`v3_fix`, `v3_rl_fix`, `rl_naive_fix`), evaluated on fresh seeds 40-59 against the unchanged system, and on 20-39 only to show what changes (disclosed). T5 seed 26 is a regression test (`tests/integration/test_check10_under_way.py`) |
| A74 | Found while writing the scaling study: the sensitivity sweep scaled the tug fleet twice (its sizes carry the sweep label, and every fleet is scaled again), so at the high level handler H2 had 5 tugs instead of 4; the low level was unaffected | Note it; fix and rerun the high level | Fixed (each fleet once, unit test) and the resources-high level run again |
| A75 | Simultaneous disruptions (review B6) and scaling (review B5) | New families by hand; compose the existing ones | `scripts/make_combinations.py` composes T1-T10 on one aircraft: C1 = T3+T7 (equipment and crew delay), C2 = T6+T5 (low visibility and maintenance), C3 = T4+T7 (a resource lost and a delay), C4 = T2+T3+T4 (one aircraft competing for three kinds of equipment), and D2-D4 (two to four disruptions) for the scaling study; T9 (T1+T3) was already one. `scripts/scaling.py` varies rotations 5-25, stands 5-20 (copies of the apron's stands on new piers), disruptions 1-4 and resources ×0.5-×2, one factor at a time, on fresh seeds 40-42 |
| A76 | Unseen families against the LLM (review A3) | Compare with the v3.3 numbers; same gaps | `rl.py lofo_llm`: held-out policy, bounded search and the LLM (llm_rag, up to 4 proposals with feedback) on the same live gaps; the LLM's retrieval memory leaves out the held-out family. The certificate shown to the model says that search was not run first |
| A77 | Labelling the validator's verdicts on proposals executed without validation (review A2), and counting traps once | Label by the next record; label by what executing the proposal did, over the rest of the episode; judge each case by hand | `scripts/review_tables.py`: a refused proposal is harmful if a step of it was refused at dispatch or caught by the lookahead, the next record about a gap is the same gap again (a replanning record in between names no gap), or it was the last proposal of a bank that stopped. A trap counts only where it applies to the gap, and as refused only if every arm that showed it refused it. Found with it: under the greedy dispatch schedulers check 8 cannot refuse a repair for missing a deadline (T7's home-standby trap passed 8 times); reported, not changed, since those arms are comparisons of schedulers. The label is an outcome: a repair that hides a defect (check 7) or makes a flight late (check 8) can complete the bank, so the cases labelled harmless are listed by check and discussed |
| A78 | Running the LLM on all families under rate limits (review items 1 and 2) | Wait for a paid quota; pool several free keys; run what can run and report coverage | Loops per arm: a `--stored` pass completes every bank that asks nothing new from the exact answer store, without the network; the network pass asks only for the rest and stops on a spent quota. Rows that lost their connection are set aside and rerun, so they are not counted as failures. The second model (qwen3.8-27b) ran on Groq's free tier on T1-T4 and T7-T10, its T5 and T6 rows with retrieval those of v3.3; its arms without retrieval were run on all ten families. On 22 December the remaining banks were run with keys of several accounts, used one after another as each key's daily limit was spent (the user states that Groq and NVIDIA permitted this; `runs/v33_review/llm_rotate2.sh`). The report states the coverage at the time of writing and compares only banks both arms ran; where the revision has not rerun a T5 or T6 bank of the main model, the v3.3 row is shown separately (`r_llmcombined`), never mixed into the revision's tests |
| A79 | The review of the paper draft asks for a replanning baseline with the same proposer and for validators with fewer checks (items 8 and 9) | Answer from the existing ChatHTN-style arm and shadow verdicts only; new arms | New CPU arms on the test seeds, disclosed as added after the results: `replan_rl` (full replanning that asks RL-1 where the library has no method, verified by checks 1-6, as the ChatHTN-style baseline) and `replan_rl_full` (verified by all checks); `rl_c6`, `rl_c8`, `uniform_c6`, `uniform_c8` (the proposer's output passes only checks 1-6 or 1-8, the full verdict recorded beside it, as in the no-validation ablation, whose gate is checks 1-3 and argument types). Nothing else changes, and no arm of earlier runs is affected (`gate_checks` and `chathtn_full` are off by default) |
| A56 | Mature planners | Re-encode the domain by hand; compile it | `domains/apron/export.py` writes PDDL and HDDL from the domain itself: static rules become facts, C1 becomes a condition, C7 becomes one action per aircraft and stand. Fast Downward (LAMA, h_FF, LM-cut) and PANDA run unchanged; their plans are read back and judged in our model. To save hours of certain timeouts, every planner (these and our own A* and GBFS) runs size by size and is not run on larger banks once it solved none of one size; the optimal configurations run on 1 and 2 aircraft only. Such cells are reported as not run, never as failures |
| A57 | A direct neuro-symbolic baseline | Cite only; reimplement the idea | `proposers/chathtn.py`: when planning reaches a task without a method, the model is asked for a decomposition, the verifier accepts it if it reaches the task's goal, and planning goes on (after ChatHTN). Same model, same disrupted instances, no ladder, no certificate, no check of the rest of the plan |
| A58 | RL-1's rollouts often agreed with each other, so GRPO had no signal | Higher temperature; larger groups; both | Temperature 1 or 2 and groups of 8 or 16, chosen on development seeds 0-4. The update uses the policy at the temperature it explored with, otherwise the ratios are wrong |
| A59 | Domain A without the old code | Rebuild all of L0-L18; a smaller shift that exercises the same rules | One shift with batches and urgent specimens, rules A1 and A3-A7, ten families L1-L10 (two with encoded alternatives, seven method gaps, one that must stop safely). Durations are marked `assumed`. The full L0-L18 set stays open |
| A60 | Transfer between domains (H8) | Retrieve cases by role; transfer a policy | Name-free features (`rl/abstract.py`): distance to the goal, roles of the effects, rule risk, relative duration. A policy trained on two domains proposes repairs in the third without retraining, against an untrained policy and one trained there |

---

## 5. Milestones (revised from the brief)

Each milestone ends with the full test suite green, a report appended to `REPORTS.md`, and a commit `Mn: <name>`. Changes from the brief are in bold.

| M | Content | Gate (beyond green tests) |
|---|---|---|
| M0 | This PLAN.md | Your approval |
| M1 | `pyproject` (uv, ruff, pytest, hypothesis); config loader with placeholders; seeding; trace hash; core (state with roles, actions, tasks, methods, planner, regression, rules registry); **warehouse stub as the core's test domain** (W0 planner-only) | Planner and regression unit and property tests; W0 over 20 seeds; reproducibility hash test |
| M2 | Apron v0 (2.3): config models, rules C1 to C10 with pass and fail tests, task network, generator, T0 planner-only | T0 runs on 20 seeds with zero LLM calls |
| M3 | CP-SAT scheduler, STNU DC check, SimPy engine with stochastic durations and MTBF, timing-deviation path | DC tests on textbook STNUs; reschedule on injected delays |
| M4 | Validator v3 (10 checks; check 9 present but off until RAG-3); monitor (5 cases); ladder; certificate; escalation and safe stop; stub, fault, search and reference proposers; **stairs, buses, ambulifts**; T1 to T10 configs with traps | Reference completes T1 to T10 ×20; the fault injector never passes; traps hit their checks |
| M5 | LLM client, profiles, schema builder, prompts, certificate gate | Gate tests (no certificate raises); schema tests; recorded-response tests with no server |
| M6 | RAG-1 closure and rerank; RAG-2 memory index; compiler and memory | Closure completeness against exhaustive search on every family; refused-reuse counter |
| M7 | Full apron scale; C11 to C25; T11 to T19; messages (MVT, LDM, PSM, A-CDM); servicing layout; staff; cost model | Size report over 100 instances (Table-3 protocol plus concurrency and travel share); T11 safe stop |
| **ML** | **Domain A rebuilt (Section 3): model, generator, families L0 to L18; skipped if the old code is recovered** | **Reference completes L1 to L18 ×20 with L8 and L18 stopping safely; lab Table 3 re-measured** |
| M8 | Experiment runner, registry, Parquet output, analysis (Wilson, McNemar, Wilcoxon, Holm, effect sizes) | Paired run of symbolic methods on a small grid |
| M9 | RL-1 data, reward, SFT, DPO, GRPO scripts (TRL + LoRA), splits file | Reward unit tests; scripts dry-run on a tiny model (CPU) |
| M10 | Stretch: T20 to T29, RAG-3 and check 9, RL-2 env and training, bandit | Shield test (1,000 steps, zero violations) |
| M11 | Stretch: historical replay first, then the remaining real-life layer, full-day mode, T30 to T44 | Reference check on every new family |

---

## 6. Dependencies

| Group | Packages |
|---|---|
| Core | pydantic ≥ 2, pyyaml, numpy, ortools, simpy, networkx, httpx |
| Dev | pytest, hypothesis, ruff, pytest-timeout, pandas, pyarrow |
| `retrieval` | rank-bm25, grakel, sentence-transformers (offline) |
| `analysis` | scipy, statsmodels, matplotlib |
| `rl` | torch, transformers, trl, peft, datasets, gymnasium, sb3-contrib, torch-geometric |

- The `rl` extra installs on the HPC only. Nothing in the test suite imports it.
- The test suite needs no GPU. A `conftest.py` socket guard fails any test that opens a non-loopback connection.

---

## 7. Test plan

The required tests, mapped to files:

- Rules: `tests/unit/rules/`, at least one pass and one fail case per rule ID, enforced by a meta-test over `RULES`.
- Traps: `tests/families/test_traps.py`, hypothesis over instance seeds, one test per trap.
- Fault injector: `tests/property/test_fault_injector.py`, all mistake types × families.
- Reproducibility: `tests/integration/test_repro.py`, the same seed and config twice give equal `trace_hash`.
- Closure completeness: `tests/property/test_closure_complete.py` (M6).
- Shield: `tests/integration/test_shield.py` (M10).
- Escalation: `tests/families/test_T11_safe_stop.py`.
- LLM gate: `tests/unit/llm/test_certificate_gate.py`, plus `tests/integration/test_llm_zero_calls.py` (T0 and planner families).

---

## 8. Risks specific to this plan

- **Rebuilding the lab costs about a milestone** and changes the lab numbers (Section 0).
- **Planner scale.** Grounded closure and backtracking at about 3,000 actions per bank. Mitigations: binders, the 2-hop grounding scope, and `node_budget`. Measured in M2 and M7.
- **CP-SAT circuit models at about 150 units** may be slow. Mitigations: rolling horizon, and per-fleet decomposition when no resource is shared.
- **Many placeholders.** The first Domain C runs will depend on them, and the calibration table must be filled from public sources before headline runs (`strict_calibration: true`).

---

## 9. Questions before M1

1. **Old repository.** Can the COVID repository (or Suhani's copy) still be recovered? If so, put it in `D:\btp` and I will redo M0 against it. Otherwise I proceed with the rebuild in Section 3.
2. ~~**Lab rebuild scope.**~~ Decided: airport first; the lab is rebuilt in ML, after M7.
3. **Package name.** `nshtn`, used from M1 unless you object.
4. **Git.** I have initialised a local git repository in `D:\btp` and committed this plan as `M0: PLAN.md`. Nothing is pushed. Should I add a remote later?

Model names and revisions in `configs/llm/*.yaml` stay `TODO` until you fill them in. They are not needed before M5.
