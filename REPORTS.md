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
