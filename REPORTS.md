# Milestone reports

## M1: core interfaces (3 Nov 2026)

### What changed

- **Project.** `pyproject.toml` (uv, Python 3.11, hatchling), ruff (line length 120), mypy (`disallow_untyped_defs`, pydantic plugin), pytest with hypothesis. Runtime dependencies so far: pydantic, pyyaml, numpy. Later dependencies arrive with the milestones that need them.
- **`nshtn/config.py`.** YAML loader into frozen pydantic models. `{value, todo}` placeholders are resolved, reported with their path, and refused under `strict_calibration=True`.
- **`nshtn/seeding.py`.** Named RNG streams from one root seed, via `SeedSequence` keyed by a sha256 of the name. Adding a stream never shifts the others.
- **`nshtn/trace.py`.** Episode event log. The trace hash is the sha256 of canonical JSON, excluding each event's `volatile` part.
- **`nshtn/core/`:**
  - `state.py`: immutable `State` with typed objects, ground facts, fluents, sim time and a ledger. Also `Predicate` with role tags and a `protected` flag.
  - `actions.py`: declarative `ActionSchema` with pre, add, del, guards, numeric effects, ledger effects, duration distribution, resource needs, rule ids, owner organisation and observed variables.
  - `tasks.py`: `TaskSchema` with a local goal; `TaskInstance` with an id that stays stable across replans.
  - `methods.py`: lifted methods with a partially ordered subtask DAG and optional procedural binders.
  - `rules.py`: per-domain `RuleRegistry`; each rule is one function carrying its id.
  - `domain.py`: grounding, argument type checks, applicability (reports the failing literal or rule), learned-method store with `fork()`, static `validate()`.
  - `planner.py`: partial-order refinement with `d_max`, backtracking, failure diagnosis (task, state, parent chain, methods tried with the failing literal or rule), `assume_gaps`, `fixed` repairs, `temporal=False`, `use_learned`, `node_budget`. Plan edges are network order plus causal and threat edges, transitively reduced.
  - `regression.py`: STRIPS regression with negative literals.
- **`nshtn/domains/warehouse/`.** The Domain B stub, used as the core's test domain. It has 11 predicates, 7 actions, 5 tasks, 8 methods (recursive and binder methods) and rules W1, W3, W5 and W6. The generator is seeded; W0 has a family file.
- **`nshtn/sim/linear.py`.** A plain plan executor with sampled durations. The SimPy engine replaces it in M3.
- **`nshtn/families.py`.** `FamilySpec` and `Trap` models: handled_by, analogue, and traps with their expected check.

### Tests run

`uv run pytest`: **69 passed** in about 6 s. `ruff check src tests` is clean, and `mypy` is clean on 22 source files.

| File | What it covers |
|---|---|
| `unit/test_planner.py` (16) | Backtracking, depth bound, failure diagnosis, inapplicable action naming its parent task, temporal guards, `assume_gaps`, pinned repairs (applicable and not), learned methods on and off, node budget, partial versus total order, stable duplicate ids, transitive reduction |
| `unit/test_state_domain.py`, `unit/test_config.py`, `unit/test_seeding_trace.py` | State semantics, domain validation, placeholders and strict mode, stream independence, canonical JSON, volatile exclusion |
| `unit/test_rules.py` | Every warehouse rule has a passing and a failing case, enforced by a meta-test over the registry |
| `property/test_regression.py` (400 hypothesis examples) | s ⊨ R(G, plan) **iff** the plan executes from s and reaches G, so regression is the exact weakest precondition |
| `property/test_plan_edges.py` (40 examples) | Every random linearisation consistent with the plan edges executes and reaches the same facts and fluents |
| `integration/test_w0.py` | W0 on 20 seeds: every order ships, zero LLM calls. Same seed gives the same trace hash; a different seed gives a different hash. Placeholders are reported and block strict runs. |

The suite runs offline: `tests/conftest.py` blocks any non-loopback connection.

### Ambiguities resolved

1. **Rule signature.** Rules take `(state, GroundAction | None, ctx)` and return `None` or a message. PLAN.md planned `GroundedAction`. A plain `GroundAction` is all a rule needs, it lets method guards (which have a binding but no grounded action) use the same functions, and it is what the RL-2 shield will construct. PLAN.md (c6) is updated.
2. **Gap assumption.** With `assume_gaps=True`, a task with no applicable method is recorded as a gap at once rather than backtracked over. The monitor must therefore plan normally first, and only plan with `assume_gaps` to locate the gap after normal planning fails. The docstring says so.
3. **Choice order.** The ready node is chosen depth-first, left to right; there is no branching over which ready node goes first. Choices are over methods and bindings only, as in GTPyhop. Completeness is therefore relative to this order, and the M4 reference proposer is the check that matters.
4. **Plan edges and fluents.** Numeric effects order steps that write the same fluent. Guards read fluents opaquely, so the deordering does not see them; the scheduler and simulator re-check guards (M3).

### Known issue carried to M2

Planning time grows faster than linearly: 1,080 steps take 0.6 s and 3,600 steps take 5.5 s. Each expansion scans the open set for the ready node and copies it. A bank of about 3,000 actions replanned several times per episode (and in check 10) needs this faster. M2 will add a ready-node heap and persistent maps if apron v0 timings show it matters.

## M2: apron v0 (5 Nov 2026)

### What changed

- **Core.** Two extensions:
  - `Domain(durations=...)` lets durations depend on the aircraft type.
  - `NumEffect(op="copy")` freezes one fluent into another, e.g. the passenger figure on the load sheet.
- **Linear executor.** Checks only non-temporal rules, with the clock at the plan's start. Its start times are not a schedule, so they go into the trace only (see ambiguity 5).
- **`configs/domains/apron/v0/`.** Seven YAML files (infrastructure with road graph, aircraft types, fleets, traffic, durations, rule parameters, environment) and `families/T0.yaml`. The loader reports **101 placeholders**. Numbers the spec gives are used as given: counts, seats, codes, 1–3 sectors, the 06:00–09:30 window.
- **`nshtn/domains/apron/`:**
  - `config.py`: pydantic models and cross-checks.
  - `model.py`: road-graph shortest paths, fleet suppliers, stand preference.
  - `acdm.py`: TSAT sequencer.
  - `rules.py`: **C1 to C10** plus four helper guards (`H-*`, which detect when bank-level recursions are complete; not spec rules).
  - `domain.py`: 86 predicates with role tags, 56 actions, 24 tasks, 57 methods.
  - `generator.py`: seeded banks.
- **Task network.** `operate_bank` → stands, crew_control, acdm_sequence, equipment → `turnarounds` (one `turnaround` per tail visit) → `open_turnaround` → arrival → {servicing ∥ loading} → departure. Arrivals that stay past 09:30 run arrival, deboard, unload, park.
- **v0 scope:**
  - 10 physical stands: A1–A3 and B1 single bridge; B2 dual bridge; MARS group B3 (B3L and B3R, or B3W for a wide-body); R1–R4 remote.
  - 4 types: A320neo, B737-8, ATR 72-600, B787-8.
  - 9 fleets with 56 units.

### T0 over 100 instances (planner only, zero LLM calls)

| Quantity | Mean (min–max) |
|---|---|
| Visits / arrivals / departures | 17.0 (12–22) / 12.1 (8–17) / 11.1 (7–15) |
| Visits dropped by the generator for lack of a stand | 2.7 (0–7) |
| Plan steps / edges | 607 (445–796) / 1090 (788–1443) |
| Refinement nodes | 901 (671–1172), with no backtracking |
| Planning time | 0.36 s (0.22–0.55 s) |
| Facts in the initial state | 436 (377–494) |
| Distinct action sequences | 100 of 100 |

### Tests run

`uv run pytest`: **167 passed** in about 23 s. ruff and mypy are clean on 29 source files.

| File | What it covers |
|---|---|
| `unit/test_apron_rules.py` | 46 cases for C1–C10 and H-*. A meta-test fails if any registered rule lacks a passing or a failing case. |
| `unit/test_apron_model.py` | Config and placeholders; v0 scope; domain integrity (every action has a duration, every guard exists); MARS and stand compatibility; stand preference; sequencer property test (TSAT ≥ TOBT, CTOT respected, runway spacing; 100 examples); generator determinism |
| `integration/test_apron_t0.py` | T0 on 20 seeds: every departure departs, every arrival is deboarded and unloaded, terminators stay on stand, every unit is released, zero LLM calls. 10 seeds: no stand conflict (C7 windows with buffer) and every unit comes from the right supplier. Turnaround order checks. Same seed gives the same trace hash. |

### Ambiguities and how they were resolved

1. **Fleet count (PLAN A8 revised).** The spec says 8 fleets for M2. With stand GPUs as the 8th fleet and no stairs, narrow-bodies cannot use remote stands, and **23% of generated visits found no stand**. Lowering the tail count to 9 still dropped 5% and halved the bank. v0 therefore has 9 fleets: apron buses and **passenger stairs** are in; mobile GPUs move to M4 with T2 (stand GPUs, APU and ATR hotel mode power aircraft in v0). Drops fell to 2.7 per instance; the rest are mostly B787s competing for the two dual-bridge positions.
2. **Wide-body catering trucks.** Halving the spec's "2 of 10 wide-body capable" gave 1, but a B787 needs two trucks at once, so every B787 was unserviceable. v0 keeps 2. The planner's failure diagnosis found this, pinning `cater(V08a)`.
3. **Servicing and loading** are unordered at phase level. Boarding after cleaning and catering, and loading after unloading, come from preconditions and appear as causal edges (PLAN A12).
4. **Helper guards.** Bank-level tasks recurse over pending visits. "Nothing pending" needs a universally quantified test, written as helper guards `H-*` in the rule registry. They are not spec rules and carry no validator checks.
5. **Timing in M2.**
   - C9 checks only the upper edge of the TSAT window while planning; the lower edge applies when `executing`.
   - C5 projects off-block from max(now, TSAT).
   - The linear executor keeps the clock at the bank's start, because its start times have no release times or resource calendars.
   - Timing compliance is M3's job.
6. **Unit choice.** The binder offers at most 3 unit combinations per method (`max_unit_alternatives`), and the planner has a `node_budget` (50,000). Both are in config. Without them, one unrelated failure made depth-first backtracking run for minutes, retrying equivalent unit choices across earlier visits.
7. **Rules deferred.** Rules needing data that v0 does not model yet: C1's hazard zone uses a configured list of barred fleets until the servicing layout arrives (M7). C6's air-start requirement cannot be met in v0 (air-start units arrive in M7). C10's holdover belongs to the cold profile.

### Found along the way

- **mypy caught a real bug.** In 9 action schemas the rule ids had landed in the delete-list position, so those guards would never have run. All guard lists are now keyword arguments.
- **Timing gap.** With placeholder durations run back to back and no scheduler, **60% of departures would push back more than 5 minutes after TSAT** (median 10 minutes). This is not a planner result. M3 must check it with the CP-SAT schedule before reading anything into it, and it depends on calibrating the durations against the ground times.

### Carried to M3

- **Guards and plan edges.** Guards read facts opaquely, so C1's "catering not in the hazard zone while fuel flows" does not become a plan edge. The scheduler needs explicit disjunctive constraints for guard-coupled actions.
- **Unit-induced edges.** Unit choice adds causal edges between visits (the same belt loader serves two aircraft in sequence). When CP-SAT reassigns units within a fleet, it must be free to drop edges that exist only because of unit facts.
