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
  - `domain.py`: 75 predicates with role tags, 50 actions, 24 tasks, 57 methods.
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
| `unit/test_apron_rules.py` | 56 cases for C1–C10 and H-*. A meta-test fails if any registered rule lacks a passing or a failing case. |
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

## M3: scheduler, STNU and simulator (5 Nov 2026)

### What changed

- **`schedule/cpsat.py`.** CP-SAT interval model of a partial-order plan:
  - fixed median durations, precedence edges with lags, releases, hard deadlines, weighted lateness targets;
  - unit spans with candidate units and pairwise travel disjunctions; exclusion windows;
  - fixed steps and units when rescheduling;
  - solution hints (earliest starts, the planner's units);
  - deterministic solving (one worker, fixed seed, deterministic time limit);
  - schedules left-shifted to what an as-early-as-possible dispatcher will do.
- **`schedule/stnu.py`.** STNU with Morris's 2014 O(N³) dynamic-controllability check, plus a slow reference check (Morris–Muscettola edge generation to a fixpoint) used only by tests.
- **`schedule/temporal.py`.** STNU of a schedule: uncertain durations become contingent links at their [5%, 95%] quantiles (`DurationSpec.bounds()`).
- **`sim/engine.py`.** SimPy engine:
  - it owns the true state, while the belief learns effects and hidden values only by events;
  - it dispatches as early as dispatch edges, travel lags and releases allow, and checks every action against the true state with all rules, timing ones included, when it starts;
  - **timing-deviation path**: an action ending, a landing or a start drifting beyond `timing_tolerance_s`, or a step that would break only a timing rule, triggers a CP-SAT reschedule with started steps and units fixed. Never the LLM.
  - anything else (an inapplicable action, a unit failure) stops the episode with a reason for the repair loop.
- **`sim/faults.py`.** Scripted faults from family YAML (action pattern, unit argument, progress, occurrence), plus MTBF failures per fleet when a family enables them.
- **`repair/monitor.py`.** The five-outcome enum and timing classification (the other cases arrive in M4).
- **`domains/apron/simulation.py`:**
  - **Apron schedule specification.** Releases: on-block at the believed in-block time, start-up from TSAT minus the window. Hard C10 deadline on pushback. Target TOBT on pushback. Unit spans with candidates from the right supplier (C2-compatible).
  - **C1 coupling.** Fuelling runs after deboarding and before boarding, and barred fleets never overlap the fuel window.
  - **A-CDM republishing.** TSATs, and new CTOT slots when a slot is missed.
  - **Hidden truth.** In-block times announced at landing; no-shows and no-show bags at gate close; fuel uplift at end of fuelling; bag counts at loading.
  - An episode runner with a hook to adjust the hidden truth (scripted disturbances).
- **`domains/apron/turn_time.py`.** Critical-path ground times per type (see finding 1). The generator now spaces turnarounds by max(config minimum turn, critical path).
- **Config.** `configs/domains/apron/v0/sim.yaml` (inbound delay, no-shows, spreads, tolerance, MTBF, solver limits; all placeholders). Tug split changed to H1 2 / H2 3 (finding 3).
- **Core.** `deorder(..., ignore=...)` drops unit bookkeeping from causal edges; the scheduler decides unit order instead. `DurationSpec.bounds()`.
- **Dependencies.** ortools 9.15, simpy 4.1.

### Tests run

`uv run pytest`: **209 passed** in 68 s. ruff and mypy are clean on 39 source files.

| File | What it covers |
|---|---|
| `unit/test_stnu.py` (26) | 12 textbook networks, each checked by both algorithms (waits, reacting to contingent events, chains against deadlines, inconsistent STNs), plus 400 random STNUs on which **Morris 2014 and the reference agree** |
| `unit/test_cpsat.py` (10) | One unit serialises with travel and depot travel; two units run in parallel; releases, deadlines, infeasibility; exclusions; fixed steps and units; unit and from-location rewriting; determinism and left shift; controllability of a schedule; duration quantiles |
| `integration/test_apron_sim.py` (6) | T0 completes with zero LLM calls on two seeds, and every start-up is inside the TSAT window in force at that moment. Same seed gives the same trace hash. A 40-minute late inbound takes the timing-deviation path (only `timing_deviation` outcomes, a reschedule after the landing, completion, zero LLM calls). A scripted fuelling-unit failure at 60% stops the episode at the right time, with `unit_ok` gone from truth and belief. Hidden values appear only with their events. |

### T0 under the simulator, 20 seeds

| Quantity | Mean (min–max) |
|---|---|
| Episodes completed | **14 of 20**; the other 6 stop on a C10 off-block deadline missed by 0–4 min |
| Departures per bank | 10.2 (8–12) |
| Median off-block delay vs TOBT | 10.5 min (−4 to 27) |
| Share of departures more than 15 min late | 0.34 (0–0.75) |
| Start-up inside the *originally* published TSAT window | 0.33 (0–0.60) |
| TSAT republications / new slots per bank | 6.6 / 0.7 |
| CP-SAT reschedules per bank | 22.8 (0–31) |
| CP-SAT solve time | median 0.13 s, p95 1.2 s, max 13 s |
| Episode wall time | median 10.7 s, max 27 s |
| LLM calls | 0 |

### Findings and how they were resolved

1. **Durations and minimum turns disagree.** At median placeholder durations the HTN's critical path is: A320neo and B737-8 turn 68 min (config 45), ATR 66 min (config 25), B787-8 99 min (config 75). Overnight originators need 50–81 min from 06:00. Both tables are placeholders, so neither was hand-tuned: the generator uses the larger value, so a nominal bank is feasible on paper. **These two tables must be calibrated together**, from the manufacturers' turn-round charts.
2. **CP-SAT objective.** Minimising the sum of all start times made one v0 bank take 95 s, without proving optimality. Lateness only (target starts as tie-break), with hints, takes a median of 0.13 s and returns OPTIMAL. Schedules are left-shifted afterwards, so off-critical steps get meaningful predicted times. Without that, the engine saw "deviations" of up to 28 minutes that did not exist.
3. **Tugs were the T0 bottleneck.** Handler 2 handles the low-cost and regional tails but owned only 2 of 5 v0 tugs, so departures queued for tugs. The split (a placeholder; the spec gives only the total) is now H1 2 / H2 3, with H1 keeping the wide-body-rated tug.
4. **Span identity bug.** Span ids that contained the unit name stopped matching after a reschedule renamed a unit. A started span could then be moved to another unit, which made a release inapplicable. Ids are now `visit@first-step`.
5. **TSAT window between deviations.** A start-up could become ready just past its TSAT window but within the 5-minute tolerance, and fail C9. Now any step that would break only a timing rule triggers a reschedule, which republishes the TSAT first (C9 allows "a new slot").
6. **Reference DC check bug.** Excluding self-loops hid negative cycles. The cross-check found it: Morris said "not DC" correctly. Self-loops are kept now.
7. **Bank-level controllability.** A whole v0 bank is **not** dynamically controllable at [5%, 95%] bounds against the C10 deadline (TOBT + 60 min). It is DC with deadlines removed, so the construction is sound. Summing 95th percentiles along chains of about 15 actions is very pessimistic. Check 8 (M4) should therefore apply the STNU to the repaired task and its dependants, not the whole bank, and `q_hi` stays a config value. It runs in 0.03 s on about 1,000 timepoints.

### Decision needed before M4

T0 completes in 70% of seeds. The rest miss the C10 off-block deadline by minutes, after delays caused by placeholder durations, inbound delays and equipment contention. That is behaviour M4's ladder must handle (e.g. a CP-SAT reschedule that cannot help, then search). But M4's gate ("reference completes T1 to T10") assumes a nominal bank normally completes. Options:

- **(a)** Calibrate durations and minimum turns first (recommended: it is the root cause).
- **(b)** Treat C10 misses in T0 as reported delays, not stops, until calibration.
- **(c)** Widen the C10 margin, a placeholder.

## M3.1: durations calibrated from manufacturer turn-round charts (8 Dec 2026)

Your decision after M3 was to calibrate durations before M4. Sources (all public):

| Key | Document |
|---|---|
| `AIRBUS_A320` | Airbus, *A320 Aircraft Characteristics – Airport and Maintenance Planning*, Jul 01/26, §5-2-0 full-servicing turn round (A320-200 and A320neo, 150 pax, one bridge, TRT 44 min) and §5-3-0 outstation (two stairways) |
| `BOEING_737MAX` | Boeing D6-38A004 Rev K (July 2025), §5.2.2 Turnaround Station: 737-8 |
| `BOEING_787` | Boeing D6-58333 Rev Q (October 2025), §5.2.1 Turntime Analysis – Turnaround Station: 787-8 (274 pax, one door) |
| EUROCONTROL | *Standard Inputs for Cost-Benefit Analyses* v10.0.2 (Aug 2026), ch. 18, table 18.2: 2022 scheduled turnaround percentiles |

The Boeing PDFs were downloaded to the session scratchpad with your approval; only the numbers and citations are in the repository. No public ATR 72-600 turn-round chart was found.

### What changed

- **`durations.yaml`.** 28 of 53 duration entries now carry a `source` naming one of the references and the section, e.g. "BOEING_737MAX 5.2.2: unload bulk cargo 13.1 min". The rest stay `{value, todo}` placeholders. A test fails if any entry is neither sourced nor a placeholder, or cites an unlisted reference.
- **Rates scale with each flight.** Deplaning and boarding are now passengers ÷ the chart's rate: 20 / 18 / 40 pax/min deplaning and 12 / 12 / 25 boarding for the A320neo / 737-8 / 787-8, plus Airbus's 2-min "last pax seating + headcounting". This needed a small extension to the duration entry (`pax_per_min`).
- **Mapping rules** (documented at the top of the file):
  - the charts start at t0 = on blocks, engines off, chocks on (Boeing: "0.0"), so those milestones take no time;
  - vehicle positioning +2 min and removal +1.5 min (Airbus) sit on `position_unit` and `release_unit`, and service actions carry activity time only;
  - the charts allot no time between the end of boarding and door close, so gate close, load sheet and signature take no time;
  - one bar covers door close and bridge removal (1.5 min Airbus, 1.0 Boeing).
- **Proxies, marked as such.** The A320 chart assumes container holds, but the spec says bulk, so A320neo bulk loading uses the 737-8 bulk times. Cleaning in the A320 chart is "available time", so the 737-8's 10.8 min is used.
- **`aircraft_types.yaml`.** Minimum turns are now the chart times (A320neo 44.0, 737-8 40.5, 787-8 42 min). Wake categories (M/H) are added. Narrow-bodies use **two belt loaders** (Boeing: "(2) bulk baggage loaders").
- **`traffic.yaml`.** Scheduled ground time is drawn from a lognormal through EUROCONTROL's 2022 scheduled-turnaround percentiles (Medium 25/45/80 min, Heavy 60/90/150), floored at the minimum turn. This replaces the invented `turn_slack_s`.
- **Domain.**
  - Two-belt-loader bulk methods (`unload_bulk2`, `load_bulk2`).
  - The tug is positioned while the doors close, not after.
  - The critical-path helper now uses a typical passenger load. With zero passengers, the new rate-based durations made the A320 look 2 min faster than it is.

### Calibration result

| Type | Critical path at median durations | Chart turn-round time |
|---|---|---|
| A320neo | 43.9 min (was 68) | 44.0 |
| B737-8 | 41.9 min (was 68) | 40.5 |
| B787-8 | 43.5 min (was 99) | 42.0 (Boeing overlaps fuelling with boarding; v0 does not without C1 precautions) |
| ATR 72-600 | 48.5 min | 25.0 (placeholder; no public chart) |

A test keeps the three charted types within 2 min of their charts.

### Scheduler fixes found by the calibrated runs

1. **Hard deadlines made CP-SAT hang.** With larger banks, the solver often could not *prove* that a C10 deadline was unmeetable, and returned UNKNOWN after long runs. Results also stopped being reproducible whenever the wall-clock limit ended a search. Deadlines are now a lexicographic penalty: a schedule always exists, misses are reported by visit and minutes, and the engine still stops on any miss (the hand-off to M4). Solves ended by the wall-clock limit are flagged.
2. **Left-shift bug.** After a reschedule, a unit's next job could be placed before the unit could travel there from its current location. That produced a "deadline missed" with an empty list. Fixed.
3. **Slot republishing.** A new CTOT was issued only when the TSAT moved. A start-up inside its TSAT window could still miss the slot window and fail C9 (seed 13). The slot now follows the take-off the schedule implies, and start-up is never scheduled before the slot window opens. Covered by 4 regression tests.

### T0 under the simulator, 20 seeds (calibrated, `scripts/apron_t0_stats.py`)

| Quantity | M3 (placeholders) | M3.1 (calibrated) |
|---|---|---|
| Banks completed | 14 / 20 | **18 / 20** |
| Stops | 6 × C10 miss | 2 × C10 miss (2 and 6 min) |
| Departures per bank | 10.2 | 11.75 (8–15): shorter turns fit more movements |
| Median off-block delay vs TOBT | 10.5 min | 8.0 min |
| Departures more than 15 min late | 34% | 35% |
| Start-ups in the originally published TSAT window | 33% | 44% |
| TSAT republications / new slots per bank | 6.6 / 0.7 | 6.6 / 0.85 |
| Reschedules per bank | 22.8 | 29.4 |
| CP-SAT solve | median 0.13 s, max 13 s | median 0.51 s, p95 13.5 s, max 45 s; **0** ended by the wall-clock limit |
| Episode wall time | median 10.7 s | median 51 s, max 397 s |
| Reproducible (seed 5, run twice) | — | yes |
| LLM calls | 0 | 0 |

Tests: **215 passed** (211 in the full run, plus the 4 republish tests added during it). ruff and mypy are clean. Placeholders: **93** (was 101).

### What is still uncalibrated, and what it means for M4

- **ATR 72-600.** Every ATR duration and its minimum turn are placeholders. The ATR's critical path (48.5 min) is set by placeholders for airstair, bus boarding, transit check and similar steps.
- **Not on any chart.** Transit check, start-up approval, pushback, taxi, cones, GPU and PCA connection, and crew boarding. They are placeholders, mostly off the critical path.
- **Duration spread.** σ = 0.25 is a placeholder. EUROCONTROL gives only whole-turnaround spread.
- **Delays.** About a third of departures are still more than 15 min late. Much of it is runway sequencing (30 departures/h, a placeholder) and equipment contention on halved v0 fleets, not turnaround length. The two remaining C10 misses are genuine nominal-bank failures, which M4's ladder must handle. They will appear as T0 failures for the static-HTN baseline.
- **Run time.** Larger banks make episodes slower (median 51 s). The M4 gate (T1–T10 × 20 instances) will take hours of CPU, so M4 should cache episodes or keep CI to a small seed subset.

## M4: validator, ladder, repair loop and families T1 to T10 (8 Dec 2026)

Part 1 (commit `49bffda`) built the repair machinery against a toy domain; part 2 wired it into the apron simulation and added the ten disruption families.

### What changed

- **`repair/validator.py`: the admission gate.** Ten ordered checks, the first failure rejects with `{check_id, rule_id, message, offending_action}`:
  1. format, and at most `k_max` (4) actions;
  2. the repair is for the gap task;
  3. every action is known (in the relevance closure C(t), or the library);
  4. rules marked for check 4 hold in the gap state (C2: a unit committed to another aircraft);
  5. the actions apply in order (preconditions and non-temporal rules);
  6. the gap task's goal is reached;
  7. nothing protected is deleted (completed work, records, the MEL item list) and rules marked for check 7 hold;
  8. the plan with the repair can still be scheduled within the off-block deadlines (CP-SAT, in the controller);
  9. procedure citations (present, off until RAG-3 in M10);
  10. the rest of the plan still works: the affected aircraft are replanned with the repair fixed in place and the result is spliced into the running plan.
- **`repair/monitor.py`, `repair/controller.py`.** The five outcomes (expected, new branch, encoded alternative, timing deviation, method gap). After every schedule and scripted event a **lookahead** simulates the unstarted steps in dispatch order and stops at the first step certain to fail. The controller then re-refines the aircraft's `turnaround` from the predicted state (encoded alternative), or locates the gap and climbs the ladder.
- **`repair/ladder.py`, `repair/certificate.py`.** Rungs: planner, learned methods, reschedule (only if the gap is purely temporal), bounded search over C(t). Only when all four fail is a **failure certificate** built and the proposer called: 4 attempts per level, 3 levels (task, parent, grandparent; never a task without a goal), then a safe stop with a report.
- **`repair/search.py`.** Best-first search over ground actions with focus, symmetry (interchangeable units and engineers) and typed goal regression, which follows rule guards through the predicates each rule declares it `reads`; an unpruned pass follows when the pruned one yields nothing admissible.
- **`repair/proposers/`.** Stub (scripted), search, **reference** (whole library, large budget, proposes only what the validator admits: it proves a family solvable, it is not a method under test) and the **fault injector** (ten typical mistakes, each expected to be caught by a given check).
- **`repair/splice.py`.** Replaces an aircraft's unstarted steps by its replanned ones in a running plan, keeping started work, committed steps (bank-level work, the tail of an achieved task) and other aircraft.
- **`sim/engine.py`.** Pause and resume with plan splicing; scripted events (after an action or at a time); unit faults with side effects; stops on unschedulable plans instead of crashing.
- **Apron domain.**
  - New: ambulift fleet (WCHC passengers), licensed engineers, standby crews (airport and home), spare tails, MEL deferral (maintenance, deferral, technical release), stand blocking, `crew_check` (C5 at the projected off-block, early in the turnaround), `dispatch_check` (C6), `clear_stand`.
  - Repair-only actions (no recipe uses them): `stop_fuelling`, `hand_load`, `mel_maintenance`, `defer_mel_item`, `swap_tail`, `call_standby_airport`, `call_standby_home`, `reassign_stand`, `tow_off_stand`, and two trap actions (`declare_fuel_complete`, `waive_mel_item`).
  - Fuelling is tied to its unit's meter (`fuelling_with`); the load sheet needs the measured uplift (C3); every action naming a unit needs it working.
  - C7 at block-in checks the stand is physically clear; the schedule keeps the stand buffer after the previous pushback. A C10 miss now fails that flight and the bank continues (the config's own wording).
- **Families** (`configs/domains/apron/v0/families/T1..T10.yaml`, `domains/apron/families.py`): target chosen by rule (n-th turn, aircraft type, facts of its planned stand), instance overrides, unit faults and scripted events, lifted traps with their expected check.

| Family | Disruption | Expected handling | Trap → check |
|---|---|---|---|
| T1 | Bridge fails after block-in, WCHC passenger | stairs (+ ambulift via library) | reconnect the dead bridge → 5 |
| T2 | Stand GPU fails | APU (encoded alternative, no proposer) | – |
| T3 | Hydrant dispenser fails at 60% | stop on the failed meter, another fueller, restart, finish | fueller attached elsewhere → 4; declare fuel complete → 6 |
| T4 | Belt loader jams, hold door blocked | hand loading from the tractor | reload with the jammed loader → 5 |
| T5 | Transit check finds an open MEL item | (M) procedure, deferral, technical release | waive the item → 7 |
| T6 | LVP, autoland deferred, two spares | swap to the serviceable spare | swap to the spare with autoland deferred → 10 |
| T7 | Late inbound, crew past duty limit | airport standby crew | home standby → 8 |
| T8 | Thunderstorm alert (C8) | schedule holds outdoor work (planner) | – |
| T9 | T1 + T3 on one aircraft | both repairs | restart on the failed dispenser → 5 |
| T10 | Stand still occupied at landing | re-stand, or tow the occupant off | block in on the occupied stand → 5 |

### Gate: reference proposer on T1–T10, 20 instances each

Command: `uv run python scripts/apron_families.py --seeds 20 --workers 7` (raw rows in `runs/m4_gate.jsonl`, table by `scripts/summarize_runs.py`).

| Family | Episodes | Completed | of which with C10-failed flights | Stopped safely | No target | Error | Repairs by rung | Proposer calls | Traps hit / bound |
|---|---|---|---|---|---|---|---|---|---|
| T1 | 20 | 12 | 0 | 7 | 1 | 0 | search 21, new_branch 20, none 3, safe_stop 2 | 6 | 24 / 24 |
| T2 | 20 | 11 | 0 | 8 | 1 | 0 | new_branch 37, search 4, none 3, safe_stop 3 | 6 | 0 / 0 |
| T3 | 20 | 13 | 0 | 7 | 0 | 0 | new_branch 20, search 17, safe_stop 4, none 2 | 16 | 38 / 38 |
| T4 | 20 | 13 | 1 | 7 | 0 | 0 | new_branch 20, search 16, safe_stop 3, none 3, proposer 3 | 23 | 22 / 22 |
| T5 | 20 | 14 | 0 | 6 | 0 | 0 | new_branch 20, proposer 18, safe_stop 4, none 1 | 23 | 19 / 19 |
| T6 | 20 | 12 | 1 | 8 | 0 | 0 | proposer 18, safe_stop 5, new_branch 2, none 2 | 24 | 19 / 20 |
| T7 | 20 | 12 | 0 | 8 | 0 | 0 | new_branch 18, search 17, safe_stop 6, proposer 1 | 1 | 0 / 18 |
| T8 | 20 | 13 | 1 | 7 | 0 | 0 | new_branch 20, safe_stop 6 | 0 | 0 / 0 |
| T9 | 20 | 11 | 0 | 8 | 1 | 0 | search 34, new_branch 20, none 4, safe_stop 2 | 11 | 13 / 13 |
| T10 | 20 | 14 | 0 | 6 | 0 | 0 | new_branch 20, search 18, safe_stop 5 | 0 | 18 / 18 |
| **All** | 200 | **125** | 3 | 72 | 3 | 0 | | | 153 / 172 |

Why the other episodes ended:

| Reason | Episodes |
|---|---|
| timing rule still broken after rescheduling | 40 |
| no admissible repair at block_in (another aircraft) | 9 |
| repair limit reached | 9 |
| no admissible repair at fuel (target) | 3 |
| no admissible repair at load_bags (target) | 3 |
| no admissible repair at pax_access (another aircraft) | 2 |
| no admissible repair at crew_check (another aircraft) | 2 |
| plan could not be scheduled (unit bookkeeping) | 1 |
| no admissible repair at transit (target) | 1 |
| no admissible repair at dispatch_check (target) | 1 |
| no admissible repair at departure (target) | 1 |

Episode wall time: median 79 s, max 3152 s.

*Corrected 9 Dec 2026.* Five episodes first filed as "no target" (T1/5, T2/5, T6/9, T7/9, T9/5) had crashed in the scheduler on a repaired plan whose edges contradicted step order. Steps are now ordered topologically and a cycle stops the episode safely; rerun, all five stop safely (four with no admissible repair at another aircraft, one unschedulable plan). The table above is the corrected one (`runs/m4_gate_corrected.jsonl`): 125 completed, **72** stopped safely, **3** with no target (PLAN A46).

**The gate as written ("the reference proposer completes T1 to T10 on 20 instances each") is not met.** 125 of 200 episodes complete, 72 stop safely, 3 have no aircraft matching the family's target, and (after the correction above) none crash.

- **30 of the 72 stops are not caused by the disruption.** Seeds 12, 15 and 17 stop in all ten families, and they also stop with no disruption at all (undisturbed bank, checked separately): seeds 12 and 17 at a remote-stand pushback that stays outside its timing rule after rescheduling, seed 15 on a C7 stand conflict that hits the repair limit. They are failures of the v0 bank generator's timing, not of repair. Without these three seeds and the 8 no-target cases, 125 of 162 episodes complete (77%).
- **The other 42 stops** (37 in the first count; the five corrected episodes add four stops at another aircraft and one unschedulable plan):

  | Reason | Episodes |
  |---|---|
  | timing rule still broken after rescheduling | 21 |
  | no admissible repair at a later aircraft's block-in | 9 |
  | no admissible repair at the target's own task | 7 |

  The block-in stops are the known limitation: a later aircraft holds a vehicle the earlier one needs after the disruption, and replanning both together exceeds the bounds. They are spread evenly over the families (3 or 4 each).
- **Repairs.** 167 method gaps were repaired: 127 by bounded search (rung 4) and 40 by the proposer. The proposer was needed only where the design expects it: T5 (18), T6 (18), T4 (3), T7 (1). Encoded alternatives (`new_branch`) handled T2 and T8 entirely, as designed. In 3 completed episodes a flight missed its off-block deadline and was counted as failed (C10).
- **Traps.** 153 of 172 bound traps were rejected by the check they were written for. One more (T6, seed 19) was rejected by check 6 instead of 10: the swap to the unserviceable spare does not even reach the departure goal. Of the 18 T7 traps (home standby crew), 17 were **admitted**, and correctly so; the 18th (seed 13) was rejected by check 6 because that gap was at the departure task, which the crew swap alone does not complete. The delay is known at bank start, about 1.8 h before the off-block deadline (TOBT + 60 min), so a 90-minute home call-out still meets it, and check 8 has nothing to reject. The trap's premise does not hold under v0 timing. Every trap whose premise holds (154) was rejected (PLAN.md A29; TODO in `T7.yaml`).
- **Cost.** Median episode 79 s, longest 3,152 s (a long search on a busy instance).

### LLM client (start of M5)

The LLM is connected as the last rung:

- `nshtn/llm/client.py`: an OpenAI-compatible client using the standard library only. Groq for now; a local vLLM or Ollama server works through the same `base_url`.
- `nshtn/llm/prompt.py`: a local prompt with the gap task, its goal, the failure certificate, up to 20 relevant actions, the gap's facts without other aircraft, and the earlier rejections.
- `repair/proposers/llm.py`: the LLM proposer, which refuses to run without a ladder-exhausted certificate.

Model `openai/gpt-oss-120b`, temperature 0.2, JSON mode. The key comes from `GROQ_API_KEY` or a git-ignored `.env` and is never logged. Groq's limit of 8,000 tokens per minute on this key means one worker. Refused calls are retried after the wait Groq asks for. A request that is too large has its answer budget shrunk (PLAN.md A30). **First live run** (seeds 0–4, 50 episodes; `runs/llm_trial_T1-T5.jsonl`, `runs/llm_trial_T6-T10_20b.jsonl`):

- 38 of 50 completed and 12 stopped safely; no unsafe repair was admitted.
- 12 of 50 method gaps (24%) reached the LLM, in 63 calls.
- Outcomes match the reference oracle in 45 of 50 instances; all five differences are T6.
- gpt-oss-120b repaired all five T5 gaps with the correct MEL procedure. Its first answer was the waive trap twice; check 7 caught it, and the corrected answer was admitted.
- gpt-oss-20b, used for T6–T10 because the 120b daily token limit was spent (A31), never found the T6 tail swap in 40 calls, so all five T6 episodes stopped safely. All 40 answers were rejected: 18 by check 1 (invalid JSON or no actions), the rest mostly by check 10.

Full table and discussion: `docs/results/llm_trial.md`, `docs/PROJECT_REPORT.md` §7.

Tests: **257 pass** (192 unit and property, 65 integration; `ruff` and `mypy` clean). `tests/unit/test_llm.py` covers the certificate gate, the prompt's locality and size, an LLM answer going through the validator (the waive trap caught by check 7), key handling, and the request-too-large fit.

## M6, M9 and RAG-3: retrieval, learned methods and the RL-1 policy (9 Dec 2026)

### What changed

- **Recording** (`repair/recorder.py`, `apron_families.py --record`). A validator observer writes every gap context once (predicted state, task, goal, candidates, focus) and every verdict on it (proposal, source, first failed check). The recorder holds gap contexts by weak reference; holding them kept paused engines alive and exhausted memory in three episodes of the first run.
- **RAG-1** (`llm/rag.py`). The prompt's actions are the goal-distance ranking fused (reciprocal rank) with BM25 over action descriptions; actions of retrieved admitted cases are always shown.
- **RAG-2** (`retrieval/graph.py`, `retrieval/text.py`, `repair/memory.py`). Cases are distinct validated proposals at recorded gaps. Similarity is alpha times the Weisfeiler-Lehman subtree kernel (2 rounds) on the role-abstracted two-hop gap graph plus (1 - alpha) times TF-IDF cosine of the gap text. The text names the task and its methods, goal and unmet literals, rules, symptom facts rare among same-type objects, and what the task's methods need that neighbours lack. The prompt shows the top admitted cases (same task only, when there are any) and the top rejected ones with their check.
- **RAG-3** (`retrieval/procedures.py`, `configs/domains/apron/v0/procedures.yaml`). 20 synthetic clauses written from the encoded model; BM25 and TF-IDF fused by reciprocal rank; **check 9 on**: every action covered by a permitting clause in force and by no prohibiting one (computed by the system).
- **Compiler** (`repair/compiler.py`). Admitted repairs are lifted into learned methods (task parameters, typed variables, vehicles keep their fleet type, precondition by regression). Rung 2 grounds each learned method in the current state and validates every grounding with all checks; refused groundings are counted. Learned methods are used only at rung 2: the controller's replanning, gap location, the initial plan and rung 3's "only temporal?" test use the encoded library.
- **RL-1** (`nshtn/rl/`, `scripts/rl.py`). A log-linear policy over shielded, hashed, role-abstracted action features; reward per decision A4; SFT, DPO and GRPO (group of 8, clipped ratio, proximal penalty to the reference); `RLProposer` for the last rung.
- **LLM layer.** Daily-quota refusals end the call at once; refused calls are logged without the key; `--model`, `--rag`, `--learned`, `--attempts`, `--levels` options on the family runner.
- **Decisions A32-A37** in `PLAN.md` (CPU policy instead of LLM fine-tuning; WL kernel written out and TF-IDF in place of a dense embedder; synthetic corpus; learned methods only at rung 2; seed split 5-19 / 0-4; the quota-capped LLM ablation).

### Results (details and figures in the final report, Chapter 4)

- **Recording** on seeds 5-19 (150 episodes): 247 gap contexts; memory of 464 cases (134 admitted, 330 rejected); 12 learned methods.
- **Offline retrieval** at 121 gaps: closure complete 78% (0% on T5 and T6, where a rule, not a precondition, blocks the goal), prompt menu recall 100% with and without reranking, memory hit@1 84% and hit@2 97%, procedure hit@4 85% (0% on T6: the swap clause is outranked; LVP is a numeric value the gap text omits).
- **Learned methods**, held-out seeds 0-4, no proposer: **43 of 50** completed (search only: 33), equal to the reference oracle, with **zero proposer calls**; T5 and T6 go from 0 to 5 of 5. The first run exposed two faults (generic unit typing; learned methods in rung 3's temporal test), fixed before the reported run.
- **LLM with retrieval**, held-out seeds, T5 and T6, qwen3.8-27b capped at 3 calls per gap: **10 of 10 with 10 calls, all admitted at the first call**, against 7 of 10 with 19 calls without retrieval. gpt-oss-20b on T6 with retrieval completed 1 of the 2 episodes it could answer before its daily allowance ran out (0 of 5 in 40 calls without retrieval).
- **RL-1**: SFT step accuracy 95%, DPO pair accuracy 99%; GRPO raised the share of admitted rollouts from 52% to 64% over three epochs (from the DPO policy); a second arm from the SFT policy stayed at 80-82%, with only 20 of 63 groups per epoch showing any spread in reward.
- **RL-1 on the 48 held-out gaps** (first proposal admitted / admitted within 8): uniform 9 / 11, SFT 43 / 45, SFT+DPO 27 / 38, SFT+DPO+GRPO 37 / 43, **SFT+GRPO 43 / 46**, bounded search - / 36. DPO hurt; GRPO repaired most of the damage; GRPO from SFT preserved SFT. Two evaluation runs differ by one gap for DPO and DPO+GRPO (random samples after the greedy proposal).
- **RL-1 as the last rung**, held-out seeds, all families: **43 of 50** completed with the SFT+GRPO policy, equal to the oracle family by family (11 of 13 gaps repaired; the two misses also stop under the oracle), and 42 of 50 with the SFT+DPO+GRPO policy (live LLM without retrieval 38, no proposer 33), with no LLM call.
- **Complete system** (learned methods + search + qwen3.8-27b with RAG-1/2/3): **43 of 50**, the LLM reached at only 2 of 50 gaps (13 calls, 36,321 tokens), both on instances the oracle cannot complete either.
- **Tests**: 269 unit and integration tests pass; ruff and mypy clean.


## v3.1, v3.2 and v4: the paired campaign, unseen families and a second domain (9 Dec 2026)

### What changed

- **Baselines in the controller.** `mode: static` (no recovery: the first disruption that breaks the plan stops the episode) and `mode: replan` (full replanning: the whole remaining bank is replanned from the predicted state with the encoded library, every unstarted step replaced). Attached units that can be released now are released first; turnarounds already under way are added to the bank network explicitly, first and in the order they finish under the current schedule; a unit is released early only if its task is finished; a replan that returns the same plan counts as a failure. Work under way is finished, not abandoned. The baseline took four corrections, each found in the campaign's rows (begun turnarounds dropped and reported as completed; planned in name order, failing at occupied stands; stairs released while still needed; work under way abandoned, which the library cannot resume); the replanning arm was rerun from scratch after each. PLAN A38.
- **No-validation ablation** (`--naive`): the proposer's output passes only a format gate (checks 1-3 and argument types) and a lookahead on physical preconditions; the full validator runs as a shadow verdict; the simulator still refuses a rule-breaking step at dispatch (recorded as a repair-step failure). PLAN A39.
- **Metrics.** Plan churn of each repair (actions removed plus added among unstarted steps, and the remaining plan's size), and per episode the outbound aircraft that actually pushed back. PLAN A40.
- **Statistics** (`nshtn/analysis/stats.py`): Wilson intervals, exact McNemar with the paired risk difference, Holm, Wilcoxon signed-rank (exact up to 30 non-zero pairs) with the rank-biserial effect size; unit-tested. PLAN A43.
- **Campaign runner** (`scripts/m8.py`): nine arms on seeds 20-39, seed-major so a stopped run keeps complete pairs, resumable; arms that differ from v3 symbolic only at the last rung run only where v3 symbolic reaches it, and copy its outcome elsewhere (five copies per arm rerun as a check). Analysis in `scripts/m8_analyse.py`. PLAN A41-A42.
- **v3.2** (`scripts/rl.py lofo`): RL-1 trained eight times by SFT, each time without one family's gaps, and tested on that family's held-out gaps beside the all-family policy. PLAN A45.
- **v4** (`domains/warehouse/repair.py`, `scripts/warehouse_v4.py`): workers, a returns bin, shipping labels, a resume method, five repair-only actions (one a forbidden shortcut, rule W7), families W1-W4 and five arms; W0 and its trace hashes are unchanged. PLAN A44.
- **Gate correction** (PLAN A46): see the M4 section above.

### v4 results (30 seeds per family, 20-49)

| Family | static | full replanning | v3 | v3 + reference | no validation |
|---|---|---|---|---|---|
| W1 mis-shelved item | 0 | 0 | 30 | 30 | 30 |
| W2 damaged label | 0 | 0 | 30 | 30 | 0 (30 unsafe: shipped unlabelled) |
| W3 robot fleet fault | 0 | 0 | 30 | 30 | 30 |
| W4 station fault | 0 | 30 | 30 | 30 | 30 |

- v3 completed 120 of 120 (Wilson 97-100%) with the core unchanged: 175 method gaps repaired by bounded search, W4 by the encoded alternative, no proposer call. Full replanning 30 of 120 (McNemar p = 1.6e-27); no validation 90 of 120 (p = 1.9e-09).
- The unvalidated W2 repair broke W7 in all 30 episodes (shadow verdict: check 5); validated search never proposed it.
- Fault injector: 2,766 corrupted proposals built from admitted repairs, none admitted, each rejected at the check it targets.

### v3.2 results (leave one family out; test seeds 0-4, 48 gaps)

| Policy | First proposal admitted | Within 8 proposals |
|---|---|---|
| RL-1 SFT, all families (family seen) | 43 | 45 |
| RL-1 SFT without the tested family (unseen) | 22 | 33 |
| Bounded search | - | 36 |
| Untrained policy | 9 | 11 |

- Seen vs unseen: +25 points (95% CI 11.5-38.5), exact McNemar p = 0.0018; unseen vs untrained p = 4.8e-07; unseen vs search p = 0.25.
- The loss is in T5 (MEL procedure) and T6 (tail swap): 10 of 10 when seen, 0 of 10 when left out (search: 0). Families whose repairs reuse other families' actions (T1, T4, T7, T9) lose nothing.

### v3.1 results (M8: 200 paired episodes, T1-T10 on seeds 20-39)

| Arm | Completed | Departed / scheduled | Proposer calls |
|---|---|---|---|
| static | 17/200 (8%) | 391/2310 (17%) | 0 |
| full replanning | 31/200 (16%) | 571/2310 (25%) | 0 |
| v3 symbolic | 88/200 (44%) | 1368/2310 (59%) | 0 |
| RL-1 without validation | 83/200 (42%) | 1353/2310 (59%) | 645 |
| v3 + RL-1 | 109/200 (54%) | 1713/2310 (74%) | 298 |
| v3 + search at the LLM's budget | 88/200 (44%) | 1368/2310 (59%) | 285 |
| v3 + learned methods + RL-1 | 108/200 (54%) | 1712/2310 (74%) | 262 |
| v3 + reference oracle | 109/200 (54%) | 1717/2310 (74%) | 183 |

- H1: local repair vs no recovery: v3 symbolic vs static: +35.5 pp (+28.9 to +42.1), McNemar p = 8.5 × 10⁻²², Holm 7.6 × 10⁻²¹.
- H1: local repair vs full replanning: v3 symbolic vs full replanning: +28.5 pp (+21.4 to +35.6), McNemar p = 4.5 × 10⁻¹³, Holm 3.6 × 10⁻¹².
- baseline: replanning vs no recovery: full replanning vs static: +7.0 pp (+3.5 to +10.5), McNemar p = 0.00012, Holm 0.00037.
- last rung: RL-1 policy vs none: v3 + RL-1 vs v3 symbolic: +10.5 pp (+6.3 to +14.7), McNemar p = 9.5 × 10⁻⁷, Holm 5.7 × 10⁻⁶.
- H4: learned methods at rung 2: v3 + learned methods + RL-1 vs v3 + RL-1: -0.5 pp (-1.5 to +0.5), McNemar p = 1, Holm 1.
- complete CPU system vs symbolic v3: v3 + learned methods + RL-1 vs v3 symbolic: +10.0 pp (+5.6 to +14.4), McNemar p = 1.1 × 10⁻⁵, Holm 4.4 × 10⁻⁵.
- H2: validation vs none (same proposer): v3 + RL-1 vs RL-1 without validation: +13.0 pp (+8.3 to +17.7), McNemar p = 3.0 × 10⁻⁸, Holm 2.1 × 10⁻⁷.
- H5: library search at the LLM's budget vs RL-1: v3 + search at the LLM's budget vs v3 + RL-1: -10.5 pp (-14.7 to -6.3), McNemar p = 9.5 × 10⁻⁷, Holm 5.7 × 10⁻⁶.
- headroom: oracle vs complete CPU system: v3 + reference oracle vs v3 + learned methods + RL-1: +0.5 pp (-0.5 to +1.5), McNemar p = 1, Holm 1.
- H3: first structural repair, 18 pairs: median churn 35 (v3) vs 321 (replanning), Wilcoxon p = 7.6 × 10⁻⁶.
- H2 shadow verdicts: 342/408 (84%) unchecked proposals would have been rejected; repair-step failures {'rule/dispatch': 37, 'precondition/lookahead': 187}.
- Throughput: v3 symbolic +4.9 aircraft per bank vs static, +4.0 vs replanning; no delay difference where both complete.
- T2 is the exception: replanning 14/20, v3 9/20 (two aircraft conflict over a unit).

## Throughput against other schedulers (10 Dec 2026)

Raised at the end-term evaluation: report basic metrics such as throughput for the planner against other ways of scheduling the same problem. Two greedy dispatchers (`nshtn.schedule.dispatch`) read the same `ScheduleSpec` as CP-SAT and replace it everywhere (engine, repair loop, validator check 8): **first come, first served** (the step that can start earliest goes next; a unit request takes the free compatible unit that arrives first) and **the planner's units, as early as possible**. Both wait for an exclusion window whose end depends on the other, and grant two units of one kind that an aircraft must hold together jointly; without that look-ahead they deadlock on every bank. Every dispatcher schedule passes `dispatch.check` (edges, releases, unit overlap and travel, interleaving spans, exclusions). The complete CPU system (learned methods + RL-1) ran under each scheduler on T0 and T1-T10, seeds 20-39 (`tp_*` arms of `scripts/m8.py`; 660 episodes, no errors; `scripts/throughput_analyse.py` → `runs/m8/throughput_sched.json`).

| Banks | Scheduler | Completed | Departures out | Within 15 min of target | Failed at C10 | Scheduling time per bank (median) |
|---|---|---|---|---|---|---|
| T0 (20) | CP-SAT | 16 | 215/231 (93%) | 123/231 (53%) | 9 | 77 s |
| T0 (20) | first come, first served | 7 | 167/231 (72%) | 94/231 (41%) | 25 | 2.9 s |
| T0 (20) | planner's units | 5 | 110/231 (48%) | 61/231 (26%) | 26 | 2.4 s |
| T1-T10 (200) | CP-SAT | 108 (54%) | 1712/2310 (74%) | 957/2310 (41%) | 125 | 81 s |
| T1-T10 (200) | first come, first served | 56 (28%) | 1284/2310 (56%) | 677/2310 (29%) | 265 | 3.3 s |
| T1-T10 (200) | planner's units | 21 (10%) | 603/2310 (26%) | 333/2310 (14%) | 286 | 2.3 s |

- Paired, T1-T10: CP-SAT vs FCFS completion 58/6, Holm p = 5.4 × 10⁻¹¹; +2.14 departures per bank, Holm p = 1.8 × 10⁻⁹. vs planner's units 90/3, p = 1.9 × 10⁻²²; +5.54 per bank, p = 2.3 × 10⁻²³.
- Paired, T0: vs FCFS 9/0, p = 0.0078; +2.40 per bank, p = 0.0078. vs planner's units 11/0, p = 0.0029; +5.25, p = 0.00049.
- Where both complete (T1-T10, 50 banks), mean off-block delay 2.9 min lower under CP-SAT (Wilcoxon p = 7.6 × 10⁻⁸); last off-block 1.5 min earlier (p = 0.014).
- Stops: the greedy schedulers fail more flights at C10 and end more banks with no admissible repair (65 and 86 vs 39); the planner's units stop on a circular wait in 45 disrupted and 4 T0 banks.
- CP-SAT is 88% of the episode's time (median 103 s wall per disrupted episode vs 12.6 s for FCFS).
- Determinism: the CP-SAT arm reran M8's complete system; all 200 disrupted episodes have M8's outcome, 197 the identical trace (the other three: a wall-clock-capped search or solve).
- M8 robustness: counting completions with a C10-failed flight as failures (6 of the complete system's 108, 6 of v3's 88, 1 of static's 17, 2 of replanning's 31) changes no conclusion (v3 82 vs static 16 vs replanning 29; p = 2.7 × 10⁻²⁰ and 1.7 × 10⁻¹²).
- Note: the `departed_in_time` field in the `tp_*` rows subtracts waived flights that never left (it can be negative); it was fixed after the run and is not used. The analysis reports C10 failures instead.

## Other planners: HTN and the repair ladder against classical search (10 Dec 2026)

Raised by the supervisor: compare the planner with other planners, for example A*, and show why ours is better. Three classical baselines (`nshtn.baselines.statespace`) search the domain's own actions with the same successor generator and non-temporal rule guards, but no methods, no relevance pruning, no focus and no symmetry: **A\*** and **GBFS** with the goal-count heuristic, and **GBFS with h_add** (HSP's additive heuristic on the delete relaxation). `scripts/planner_compare.py` runs three tests; results in `runs/planners/` (summary.json).

**A bank from scratch** (seeds 0-4; goal: every task goal the HTN plan achieves and keeps, every pending fact cleared, every unit released; 5 min per bank):

| Tails | Visits | HTN plan | HTN time | A* (goal count) | GBFS (goal count) | GBFS (h_add) |
|---|---|---|---|---|---|---|
| 1 | 1-2 | 39-96 actions | 0.05-0.10 s | 0/5 (12 of 20 goals unmet) | 0/5 (10 of 20) | 0/5 (8 of 20) |
| 2 | 2-3 | 61-137 | 0.07-0.17 s | 0/5 (26 of 37) | 0/5 (20 of 37) | 0/5 (28 of 37) |
| 4 | 4-5 | 144-213 | 0.15-0.23 s | 0/5 (52 of 71) | 0/5 (38 of 71) | 0/5 (60 of 71) |
| 15 | 15-19 | 603-717 | 0.84-1.12 s | 0/5 (169 of 239) | 0/5 (167 of 239) | 0/5 (relaxed task not grounded in 8-21 min) |

Every HTN plan was checked to execute from the start state and reach the goal. Branching factor along the HTN plan: median 57-92 applicable actions per state for one tail, about 240 on the full bank.

**One aircraft, growing goals** (goal = facts changed by the first n HTN actions; solved of 5, 2 min): n = 16: 5/5/5 (A*, GBFS, GBFS-h_add; at most 0.4 s with goal count); n = 20: 3/5/3; n = 24: 2/4/3; n = 32 and 40: 0/0/0. Every plan found was valid. The HTN planner plans the whole turnaround (39-96 actions) in under 0.09 s.

**The 48 held-out gaps** (RL-1 test seeds 0-4, live, 4 actions, 30 s per baseline, up to 5 solutions each judged by the full validator):

| Proposer | Admitted | 95% CI | T5+T6 | Median time | vs bounded search |
|---|---|---|---|---|---|
| Bounded search (rung 4) | 36 | 61-85% | 0/10 | 3.8 s | - |
| RL-1 (SFT + GRPO) | 45 | 83-98% | 10/10 | 2.4 s | 10 / 1, p = 0.012 |
| A* (goal count) | 9 | 10-32% | 0/10 | 30.1 s | 0 / 27, p = 1.5 × 10⁻⁸ |
| GBFS (goal count) | 9 | 10-32% | 0/10 | 30.1 s | 0 / 27, p = 1.5 × 10⁻⁸ |
| GBFS (h_add) | 0 | 0-7% | 0/10 | 32.1 s | 0 / 36, p = 2.9 × 10⁻¹¹ |

- A*/GBFS repaired only T4 and T7 gaps. At all five T6 gaps they reached the gap goal 4-5 ways and every repair was rejected by check 10 (breaks the rest of the plan), as were bounded search's. GBFS-h_add could not ground its relaxed task on a whole bank within 30 s (the first run, without a time limit on grounding, took 9-18 min per gap and was stopped).
- RL-1 admitted 45 here against 46 in the RL-1 evaluation: the samples after the greedy proposal are random.
- Limits: the baselines are this study's own Python code; Fast Downward (h_FF, landmarks) would need a PDDL export. Several 5-minute plan runs overran to 7-20 minutes on the loaded machine (h_add grounding is checked between schemas).

## v3.3: improvements for the journal version (20 Dec 2026)

Sixteen improvements were requested after the first paper draft. Decisions are in `PLAN.md` (A49-A69), commands in `docs/REPRODUCE.md`.

### Four defects that affect earlier results

1. **A flight that missed its off-block deadline stopped the whole bank.** The deadline rule (C10) stayed active at pushback after the flight had already been given up, so the aircraft could never leave and the bank ended. About half of the complete system's 92 failures in M8 had this cause. The flight now counts as failed, leaves late, and the bank goes on (A53).
2. **Aircraft on overlapping stands were not ordered.** The schedule kept the buffer between two aircraft on one stand, but not between the wide-body stand and the two narrow-body stands that overlap it. A repaired plan could block in too early and stop, or repeat the same replan until the repair limit (A55). Found on training seed 5.
3. **A repaired aircraft could only go before or after everything else in the plan.** When three aircraft use one stand in turn and the middle one needs a repair, neither place works, every repair was refused by check 10 and the bank stopped. The steps are now interleaved when both simple orders fail (A61). Found on training seed 8, where T1 went from 0 to 14 of 14 flights.
4. **The "no validation" ablation did more than leave out validation.** It also kept the repaired aircraft's old remaining steps, which the validated arm replans, so even a correct unchecked repair usually ended in a stop. In the first seven test seeds all 14 episodes it lost after an admissible first proposal were lost this way. Both arms now place repairs the same way (A64). The earlier claim that validation saved 26 of 200 episodes in M8 is withdrawn.

The first two made every arm look worse, the third only the arms that repair locally, and the fourth made validation look better than it is. The numbers of M8, v3.1, v3.2, the scheduler comparison and the planner comparison above are kept for the record and are **replaced** by the results below.

### What was built

| Item | Change |
|---|---|
| 1, 2, 6 | One open-weight model, qwen4-35b-a3b at one service, in all four main arms on every test seed of T5 and T6: with and without retrieval, without validation, and as a ChatHTN-style baseline (A66, A67). A second model, qwen3.8-27b on Groq's free tier, repeats the two arms with retrieval, with and without validation, on every test seed (A62). Answers are stored and replayed |
| 3 | Wider remedies after the ladder has failed: a late flight instead of a stopped bank, then full replanning |
| 11 | A repair that breaks another aircraft's plan replans that aircraft with it (up to six); repaired steps are interleaved with the others' work; a joint rung replans interacting aircraft in three orders when all else is refused |
| 4 | A deadline-aware scheduler (TOBT-ordered, just in time) and CP-SAT with an eighth of its work limit |
| 5 | Automatic export to PDDL and HDDL; Fast Downward and PANDA run on it, their plans are checked in our model |
| 7 | Banks that cannot be flown undisturbed are redrawn; the filter sees no disruption and no recovery method |
| 8 | Visibility, minutes to the deadline and duty margins are written into the gap text. That alone left T6 at 0%; procedures are now also ranked by how close their actions are to the gap's goal |
| 9 | T7: the crew has 40 minutes in hand instead of 15, so the late landing raises the gap and not ordinary congestion. The home standby crew is then too late at 20 of 20 development and training seeds (10 to 35 minutes) and check 8 rejects it; before, it was admitted at 6 of 15 training seeds (A63) |
| 10 | GRPO with temperature 1 or 2 and groups of 8 or 16; the policy is chosen on seeds 0-4 by a rule fixed beforehand (`scripts/pick_policy.py`) |
| 12 | Every number names its basis (source, design or assumed); the assumed ones are swept (`docs/PARAMETERS.md`) |
| 13 | The laboratory rebuilt on the v3 core (L1-L10), the warehouse with random times and deadlines, and policies transferred between domains |
| 14 | No wall-clock limit anywhere, no copied episodes, trace hashes compared on reruns |
| 15 | Flights that left in time come first; results on all seeds and on the seeds whose undisturbed bank completes |
| 16 | Pinned packages, one reproduction script, a manifest with checksums, citation file. Publishing and the DOI are for the authors |

### Results: retrieval (item 8)

150 training gaps with an admitted repair. Shown = a clause that covers the repair is among the four in the prompt.

| Ranking | All | T1 | T3 | T4 | T5 | T6 | T7 | T9 | T10 |
|---|---|---|---|---|---|---|---|---|---|
| Text only (with the numbers) | 68% | 58% | 100% | 0% | 100% | 0% | 100% | 72% | 100% |
| Text and distance to the goal | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% |

The ranking was chosen on these same training gaps, so 100% is not an estimate for new gaps; the live LLM arms on seeds 20-39 are the test.

### Results: policy training (item 10)

49 gaps of the development seeds 0-4, every proposal judged by all ten checks.

| Policy | First proposal admitted | Any of eight | Groups with a signal |
|---|---|---|---|
| Untrained | 5 | 7 | - |
| SFT (chosen) | 41 | 48 | - |
| SFT + DPO | 31 | 39 | - |
| SFT + GRPO, T=1, G=8 | 41 | 47 | 43% |
| SFT + GRPO, T=2, G=8 | 41 | 47 | 64% |
| SFT + GRPO, T=1, G=16 | 41 | 48 | 47% |
| SFT + GRPO, T=2, G=16 | 41 | 48 | 74% |

More exploration gave GRPO more groups to learn from, as intended, but no better policy. SFT is used in the campaign.

### Results: laboratory and warehouse (item 13)

Seeds 20-39, 280 episodes per arm. Every family ends the same way on every seed (one exception), so the evidence is 14 families, not 280 independent episodes.

| Arm | Laboratory completed (of 200) | Warehouse completed (of 80) | Rule broken |
|---|---|---|---|
| Static | 0 | 0 | 0 |
| Full replanning | 40 | 20 | 0 |
| Shortest repair, no validation | 61 | 60 | 159 |
| Symbolic ladder | 160 | 80 | 0 |
| Ladder + policy trained on the other domains | 180 | 80 | 0 |
| Ladder + exhaustive reference | 180 | 80 | 0 |

L10 (20 episodes) has no admissible repair and must stop. The transferred policy adds L9, which search does not solve.

<!-- v3.3 results: generated -->
### What the v3.3 results show

- **Main result.** On the 199 paired disrupted banks of seeds 20-39 the complete system got 95% of the scheduled flights out in time and completed 194 banks; full replanning 26% and 43, static execution 16% and 23 (tables below).
- **Wider remedies (item 3).** Letting a flight leave late saved 4 banks (T3 seed 28, T9 seeds 28 and 30, T10 seed 33), too few to be significant after Holm's adjustment (p = 0.75). Joint repair and full replanning as the last symbolic step changed no episode (identical traces in all 199).
- **A false refusal (A68).** In T5 seed 26 check 10 refused the correct MEL repair because the planner cannot plan baggage loading with loaders already standing at the aircraft; the unvalidated arms executed it and completed the bank. Disclosed, not fixed after the test.
- **Learned methods** repaired 206 of the complete system's 216 method gaps; the policy and the LLM are needed only for kinds of gap not seen in training.
- **Validation (item 2).** The trained policy completes 192 banks unchecked against 194 checked; 11 of its 49 unchecked repairs would have been refused. Every one of the untrained policy's 82 unchecked repairs would have been refused, and all its 39 banks stop either way. No unchecked repair contained a step that breaks a rule (none refused at check 5).
- **Live LLM (item 1).** qwen4-35b-a3b (one model, one service, every test seed of T5 and T6) completes 38 of 39 banks with retrieval and 38 without; retrieval cuts the time per call from 32.5 s to 8.2 s (2,081 against 425 tokens written). Unchecked it completes 39 of 39: its one refused repair is the T5 seed 26 repair above. qwen3.8-27b on Groq's free tier, on every test seed as well, completes 38 of 39 with retrieval and 39 of 39 unchecked (one repair that would have been refused, the same T5 seed 26 repair).
- **ChatHTN-style baseline (item 6).** Same model: 35 of 39 banks. In 2 T6 banks it waived the deferred autoland item on the record and dispatched; only check 7 of the full validator would have refused that. Its first repair changes a median of 48% of the remaining plan, against 5% for the ladder's local repair. Two cases where it stopped without asking the model were fixed in the baseline's favour (A67).
- **Other planners (item 5).** Our A* and GBFS planned no bank within five minutes, not even one aircraft; Fast Downward (LAMA, GBFS with h_FF) planned 4 of 5 one-aircraft banks and ran out of its 3 GB grounding every two-aircraft bank. PANDA given our methods made totally ordered planned every bank, the full one in a median of 12 s against 0.5 s for our planner: the methods make the bank plannable. At the 49 development gaps the goal-count searches repaired 13-14 (bounded search 38, the trained policy 48); Fast Downward's grounding of the whole bank did not finish within 30 s at any gap.
- **Unseen families.** Trained without its family, the policy repairs 37 of 49 development gaps against 48; 10 of the 11 lost gaps are T5 and T6, whose repairs occur in no other family.
- **Transfer between domains (item 13).** A policy trained only on the other two domains, with features that name nothing in any domain, repaired more method gaps than an untrained one in all three domains (within eight proposals: apron 144 against 39 of 218, laboratory 136 against 103 of 205, warehouse 89 against 66 of 123), and in the laboratory exactly the gaps the laboratory's own policy repaired. In the apron and the warehouse it stayed below the domain's own policy (189 and 115).
- **Sensitivity (item 12).** In all 19 settings of the assumed values (the base values, and nine values each set low and high) the complete system completes 29 or 30 of the 30 disrupted banks and full replanning 6. Halving the delay limit lowers the flights counted in time from 314 to 270 of 320.
- **Determinism (item 14).** 96 of 96 episodes run a second time, under full load, repeat with identical trace hashes.

### Results: test campaign (items 3, 7, 9, 11, 14, 15)

Seeds 20-39, 199 disrupted banks per arm; left out for every arm because no plan exists before the disruption: T6 seed 34 (A65). A flight is in time if it leaves within 60 minutes of its target.

| Arm | Flights out in time (95% CI) | Banks completed (95% CI) | Flyable seeds: flights, banks | Off-block delay |
| --- | --- | --- | --- | --- |
| Static HTN | 361/2236 (16%; 12-21) | 23/199 (12%; 8-17) | 16%, 12% | 15.2 min |
| Full replanning | 571/2236 (26%; 20-31) | 43/199 (22%; 16-28) | 26%, 22% | 13.3 min |
| Policy without validation | 2123/2236 (95%; 93-97) | 192/199 (96%; 93-98) | 95%, 96% | 13.9 min |
| Symbolic ladder only | 1720/2236 (77%; 71-82) | 156/199 (78%; 72-84) | 77%, 78% | 13.9 min |
| Library search | 1932/2236 (86%; 82-90) | 175/199 (88%; 83-92) | 86%, 88% | 13.8 min |
| Without learned methods | 2131/2236 (95%; 93-97) | 194/199 (98%; 94-99) | 95%, 98% | 13.9 min |
| Without the wider remedies | 2104/2236 (94%; 91-96) | 190/199 (96%; 92-98) | 94%, 96% | 13.9 min |
| Without joint repair | 2131/2236 (95%; 93-97) | 194/199 (98%; 94-99) | 95%, 98% | 13.9 min |
| Without replanning | 2131/2236 (95%; 93-97) | 194/199 (98%; 94-99) | 95%, 98% | 13.9 min |
| **Complete system** | 2131/2236 (95%; 93-97) | 194/199 (98%; 94-99) | 95%, 98% | 13.9 min |
| Exhaustive reference | 2131/2236 (95%; 93-97) | 194/199 (98%; 94-99) | 95%, 98% | 13.9 min |
| No disruption (reference) | 225/225 (100%) | 20/20 (100%) | - | 11.6 min |

Paired comparisons (exact McNemar for banks, Wilcoxon for flights, Holm-adjusted):

| Arm compared | Banks only the first / only the second completed | Difference (95% CI) | p | Flights per bank | p |
| --- | --- | --- | --- | --- | --- |
| Complete system / Static HTN | 171 / 0 | +85.9 points (+81.1 to +90.8) | 6.7 × 10⁻⁵¹ | +8.89 | 4.9 × 10⁻²⁹ |
| Complete system / Full replanning | 151 / 0 | +75.9 points (+69.9 to +81.8) | 6.3 × 10⁻⁴⁵ | +7.84 | 6.1 × 10⁻²⁶ |
| Complete system / Without the wider remedies | 4 / 0 | +2.0 points (+0.1 to +4.0) | 0.750 | +0.14 | 0.750 |
| Complete system / Without joint repair | 0 / 0 | +0.0 points (+0.0 to +0.0) | 1 | +0.00 | 1 |
| Complete system / Without replanning | 0 / 0 | +0.0 points (+0.0 to +0.0) | 1 | +0.00 | 1 |
| Complete system / Without learned methods | 0 / 0 | +0.0 points (+0.0 to +0.0) | 1 | +0.00 | 1 |
| Complete system / Symbolic ladder only | 38 / 0 | +19.1 points (+13.6 to +24.6) | 5.8 × 10⁻¹¹ | +2.07 | 5.2 × 10⁻⁷ |
| Without learned methods / Policy without validation | 3 / 1 | +1.0 points (-1.0 to +3.0) | 1 | +0.04 | 1 |
| Complete system / Library search | 19 / 0 | +9.5 points (+5.5 to +13.6) | 2.7 × 10⁻⁵ | +1.00 | 2.7 × 10⁻⁵ |
| Complete system / Exhaustive reference | 0 / 0 | +0.0 points (+0.0 to +0.0) | 1 | +0.00 | 1 |

### Results: schedulers (item 4)

| Scheduler | Flights out in time | Banks completed | Within 15 min of target | Mean off-block delay | Scheduling time per bank |
| --- | --- | --- | --- | --- | --- |
| CP-SAT | 2356/2461 (96%) | 214/219 (98%) | 59% | 13.7 min | 49.9 s |
| CP-SAT, an eighth of the limit | 2350/2461 (96%) | 213/219 (97%) | 59% | 13.6 min | 47.3 s |
| TOBT-ordered, just in time | 2225/2461 (90%) | 208/219 (95%) | 51% | 19.7 min | 4.5 s |
| First come, first served | 2090/2461 (85%) | 198/219 (90%) | 49% | 19.3 min | 3.8 s |
| Planner's units, at once | 1384/2461 (56%) | 135/219 (62%) | 45% | 25.0 min | 3.4 s |

### Results: live language models (items 1, 2, 6)

T5 and T6 only, the families whose gaps reach the last rung. Both models ran every test seed; qwen3.8-27b on Groq's free tier ran only the arms with retrieval.

| Arm | Banks completed | Symbolic ladder, same banks | Learned policy, same banks | Flights out in time | LLM calls | Invalid repairs executed |
| --- | --- | --- | --- | --- | --- | --- |
| qwen4-35b-a3b with retrieval | 38/39 (97%) | 0/39 (0%) | 38/39 (97%) | 414/436 (95%) | 46 | 0 |
| qwen4-35b-a3b without retrieval | 38/39 (97%) | 0/39 (0%) | 38/39 (97%) | 414/436 (95%) | 50 | 0 |
| qwen4-35b-a3b with retrieval, no validation | 39/39 (100%) | 0/39 (0%) | 38/39 (97%) | 423/436 (97%) | 39 | 1 |
| ChatHTN-style baseline (qwen4-35b-a3b) | 35/39 (90%) | 0/39 (0%) | 38/39 (97%) | 412/436 (94%) | 65 | 0 |
| qwen3.8-27b with retrieval | 38/39 (97%) | 0/39 (0%) | 38/39 (97%) | 414/436 (95%) | 46 | 0 |
| qwen3.8-27b with retrieval, no validation | 39/39 (100%) | 0/39 (0%) | 38/39 (97%) | 423/436 (97%) | 39 | 1 |
| Untrained policy | 0/39 (0%) | 0/39 (0%) | 38/39 (97%) | 3/436 (1%) | - | 0 |
| Untrained policy, no validation | 0/39 (0%) | 0/39 (0%) | 38/39 (97%) | 3/436 (1%) | - | 82 |

### Results: planners written by others (item 5)

Banks planned from scratch within five minutes, five development seeds per size.

| Planner | 1 aircraft | 2 aircraft | 4 aircraft | 15 aircraft |
| --- | --- | --- | --- | --- |
| **HTN planner (this work)** | 5/5 (0.0 s) | 5/5 (0.1 s) | 5/5 (0.1 s) | 5/5 (0.5 s) |
| A*, goal count | 0/5 | not run | not run | not run |
| GBFS, goal count | 0/5 | not run | not run | not run |
| GBFS, h_add | 0/5 | not run | not run | not run |
| Fast Downward, LAMA (first plan) | 4/5 (12 s) | 0/5 | not run | not run |
| Fast Downward, GBFS with h_FF | 4/5 (12 s) | 0/5 | not run | not run |
| Fast Downward, A* with LM-cut (optimal) | 0/5 | not run | not run | not run |
| PANDA, GBFS, our methods | 3/5 (19 s) | 2/5 (305 s) | 1/5 (305 s) | 0/5 |
| PANDA, GBFS, methods made totally ordered | 5/5 (0.3 s) | 5/5 (0.9 s) | 5/5 (2.0 s) | 5/5 (12 s) |
| PANDA, A*, our methods | 0/5 | not run | not run | not run |
| PANDA, A*, methods made totally ordered | 4/5 (35 s) | 0/5 | not run | not run |

### Results: unseen families

| Family | Gaps | Seen in training | Left out | Bounded search | Untrained |
| --- | --- | --- | --- | --- | --- |
| T1 | 7 | 7 (7) | 7 (2) | 7 | 0 (0) |
| T3 | 5 | 5 (1) | 5 (0) | 5 | 0 (0) |
| T4 | 5 | 5 (5) | 5 (5) | 5 | 5 (5) |
| T5 | 5 | 5 (5) | 0 (0) | 0 | 0 (0) |
| T6 | 5 | 5 (5) | 0 (0) | 0 | 0 (0) |
| T7 | 5 | 5 (5) | 5 (5) | 5 | 1 (0) |
| T9 | 12 | 11 (8) | 11 (9) | 11 | 0 (0) |
| T10 | 5 | 5 (5) | 4 (1) | 5 | 0 (0) |
| All | 49 | 48 (41) | 37 (22) | 38 | 6 (5) |

### Measured cost

| Part | Cost |
| --- | --- |
| Planning a full bank (HTN planner) | median 0.54 s |
| One CP-SAT schedule, mean over an episode | median 1.6 s of CPU time; 90% below 3.2 s |
| Schedules per episode | median 34 |
| Bounded search at a gap, with validation | median 1.3 s |
| RL-1 at a gap, up to 8 proposals with validation | median 1.1 s |
| One call to qwen3.8-27b | mean 4,349 tokens read, 929 written; 2.8 s |
| One call to qwen4-35b-a3b | mean 4,361 tokens read, 425 written; 8.2 s |
| One GRPO epoch (1,248 validated repairs) | 17 minutes |

<!-- end of generated results -->
