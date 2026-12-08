#* Abstract

Hierarchical task network (HTN) planners encode expert procedures as methods, but they have nothing to offer when execution produces a situation that no method covers. Large language models (LLMs) know many workarounds, yet they plan unreliably and cannot check their own output. This project keeps planning symbolic and lets an LLM contribute only a short local repair, of one to four actions, for a single task that no method can refine, which a symbolic validator must admit before it enters the plan. Over four versions the work moved from a chemistry prototype, through a synthetic COVID-19 laboratory (mid-term) and a realistic RT-PCR laboratory with 19 verified disruption families (end-term), to the final phase reported here. In the final phase a new core was built and applied to a hub airport apron during its morning departure bank: a seeded bank generator with every number in configuration, a partial-order HTN planner, a CP-SAT scheduler with airport collaborative decision making, a SimPy simulator that separates truth from belief, and pipeline v3, in which the LLM is a certified last resort behind a ladder of encoded methods, learned methods, rescheduling and bounded search, and every proposal faces ten ordered checks, including deadlines, procedures and the feasibility of the rest of the plan. Durations were calibrated against Airbus and Boeing turn-round charts. Ten disruption families with deliberate trap repairs were run on 20 instances each with an exhaustive reference proposer: 125 of 200 episodes completed, the rest stopped safely, no unsafe repair was admitted, and every trap whose premise holds was rejected; three generated banks fail even undisturbed, and without them 77% complete. A live LLM run on Groq-hosted open-weight models showed that only about a quarter of the gaps reach the LLM. The final phase also built retrieval (an action reranker, a memory of past repairs indexed by a Weisfeiler-Lehman graph kernel and text similarity, and a procedure corpus that switches on the ninth check), a compiler that turns admitted repairs into learned methods, and a reinforcement-learning repair policy trained from validator verdicts with supervised fine-tuning, direct preference optimisation and group relative policy optimisation. On held-out instances, the twelve learned methods compiled from training repairs completed as many episodes as the oracle (43 of 50) with no LLM call; with retrieval a mid-size open model repaired every defect and tail-swap gap at the first call (10 of 10, against 7 of 10 without); the complete system needed the LLM at only 2 of 50 gaps; and the reinforcement-learning policy, used in place of the LLM, completed 43 of 50, the same as the oracle, with no LLM call. No admitted repair in any experiment broke a rule or undid completed work.

# Introduction

## Background and Context

Plans are written for the world as it was expected to be. A laboratory plans a shift around instruments that work; an airport plans the turnaround of an aircraft around a fuel truck that starts, a passenger bridge that docks and a crew that is within its duty limits. When something breaks during execution, the plan has nothing to say about the new situation. Hierarchical task network (HTN) planning [@erol1994; @nau2003shop2; @bercher2019] encodes how experts do the work as methods that refine abstract tasks into smaller ones and finally into primitive actions. It is reliable, fast and explainable, and its methods are the procedures that operators already follow. Its weakness is coverage: when no method fits the situation that execution has produced, the planner is stuck, and acting systems built on HTNs [@ghallab2016; @patra2021] must replan from scratch or fall back to a human.

Large language models carry broad procedural knowledge and can suggest workarounds in a few words. Their planning, however, is unreliable when it is measured carefully [@valmeekam2023planbench; @valmeekam2023critical], and they cannot reliably check or correct their own reasoning [@huang2024selfcorrect; @stechly2025selfverif; @stechly2024cot]. The position taken in LLM-Modulo frameworks [@kambhampati2024modulo] follows from this: an LLM can generate candidates, but external verifiers must decide. This project applies that position to a narrow and practical case, the repair of a plan that is already being executed.

## Problem Definition

A **method gap** is a task instance, reached during execution, that no encoded method can refine in the current state, while the task's goal is still well defined. The project asks for a **local repair**: a sequence of one to four primitive actions that achieves that task's goal from the current state, admitted only if a symbolic validator accepts it. Three guarantees are required of every admitted repair:

- **G1:** every action that executes is applicable when it executes (no rule or precondition is broken);
- **G2:** no completed work and no record is undone;
- **G3:** the rest of the plan can still be carried out.

The final phase adds two requirements that a real operation imposes. The repaired schedule must still meet its deadlines, and every repair action must be covered by a procedure in force. It also changes the role of the LLM: in pipeline v3 the LLM is a **certified last resort**, consulted only after the encoded library, learned methods, rescheduling and a bounded search have all failed on the gap, and only with a failure certificate that proves it. How often the LLM is really needed thereby becomes a measured quantity rather than an assumption.

## Evolution of the Project

The project has gone through four versions ({fig:timeline}, {tab:versions}). The first two were built and reported before this phase; the third is the subject of the end-term report (November 2026), which is appended as the last appendix of this report. Section 3.3 summarises the earlier versions and Section 4.2 their results.

!fig timeline | Project phases and final-phase milestones. Final-phase dates are those of the milestone commits; the planned items are the remaining milestones of the plan.

!table versions | The four versions of the project.
| Version | Period | Benchmark | Validator | Role of the LLM | Key result |
|---|---|---|---|---|---|
| v0 prototype | Aug 2026 | Small chemistry domain | none | none | HTN mechanics reproduced |
| v1 mid-term | Sep 2026 | Synthetic COVID-19 laboratory: 10 fixed samples, 10 abstract tests, 7 deterministic scenarios | 7 checks | Llama 3.3 70B (Groq) chooses an encoded alternative | Plan-execute-repair-validate loop works end to end |
| v2 end-term | Oct-Nov 2026 | RT-PCR laboratory: 24 generated specimens, 21 compound tasks, 39 methods, 58 actions | 8 checks (completed work protected) | Fills method gaps only | 19 families verified on 20 instances each: 17 completed, 2 stopped safely as designed |
| **v3 final phase** | Nov-Dec 2026 | Hub apron, morning departure bank (Domain C v0); warehouse stub | **10 checks** (deadlines, procedures, rest of the plan) | Certified last resort, with retrieval; an RL-trained policy as an alternative last rung | This report |

## Research Question and Hypotheses

The study as a whole addresses one question, unchanged since the end-term report:

*Does validated, LLM-guided local repair recover from unanticipated failures more often than conventional replanning and predefined symbolic fallbacks, while keeping every executed action valid and changing as little of the plan as possible?*

It is divided into the nine hypotheses of {tab:hypotheses}, five core ones and four added with pipeline v3. The final phase was planned to test them in stages; Section 4.11 states, hypothesis by hypothesis, what the evidence of this report supports and what is still open.

!table hypotheses | Hypotheses of the full study and the contrast that tests each (from the end-term report).
| ID | Hypothesis | Main contrast |
|---|---|---|
| H1 | On families that no method covers, validated repair completes more episodes than static HTN execution, full replanning and fallbacks | v3 against symbolic baselines |
| H2 | With validation, zero invalid or rule-breaking actions execute; without it, a measurable rate | validated against unvalidated |
| H3 | Local repair changes less of the plan than full replanning | stability against replanning |
| H4 | Reusing learned methods reduces LLM calls on recurring gaps without lowering success | reuse on against off |
| H5 | The LLM is reached on a minority of gaps, and there completes more episodes than search given the same extra time | symbolic-first ordering; search with the LLM's budget |
| H6 | Retrieved candidates lose less than a pre-stated margin against oracle repair lists | RAG-1 against oracle lists |
| H7 | An RL-tuned model matches or exceeds a large model used zero-shot on held-out instances | RL-1 against zero-shot |
| H8 | Memory from two domains raises first-attempt admission on the third | leave-one-domain-out |
| H9 | Shielded dispatch lowers off-block delay against CP-SAT with zero rule violations | RL-2 against CP-SAT |

## Objectives of the Final Phase

1. Build a new, domain-independent core (state with predicate roles, actions, tasks, methods, rules, a partial-order HTN planner with failure diagnosis) and a realistic third domain, the hub apron, at a first scale (v0) with every operational number in configuration.
2. Add time: a CP-SAT scheduler with airport collaborative decision making (TSAT, CTOT), a dynamic-controllability check, and a discrete-event simulator in which the planner's belief can differ from the truth; calibrate durations against manufacturer charts.
3. Build pipeline v3: monitor, gap location, the recovery ladder, the failure certificate, escalation and safe stop, and the ten-check validator.
4. Define disruption families with deliberate traps and verify them with an exhaustive reference proposer.
5. Connect a real LLM behind the certificate gate and measure how often it is needed and what it proposes.
6. Build retrieval (RAG-1 action reranking, RAG-2 memory of past repairs, RAG-3 procedure corpus with check 9) and the compiler of learned methods.
7. Build RL-1: a repair policy trained from validator verdicts, and compare it with search and the LLM on held-out instances.

## Structure of the Report

Chapter 2 reviews the literature, extended with retrieval and with learning from verifier feedback. Chapter 3 describes the methodology: the work plan, the architecture, the earlier versions, the apron domain, scheduling and simulation, the repair loop, the validator, the families, the LLM interface, retrieval, the compiler, RL-1 and the experimental protocol. Chapter 4 reports the results, from the earlier versions to the reinforcement-learning experiments, and assesses the hypotheses. Chapter 5 concludes. The appendices list the design decisions, the versions and the commands that reproduce every number, the declaration, and the end-term report.

# Literature Review

## Hierarchical Task Network Planning and Acting

HTN planning decomposes compound tasks through methods until only primitive actions remain [@erol1994]. SHOP2 [@nau2003shop2] made total-order, forward HTN planning practical, and the survey of Bercher, Alford and Höller [@bercher2019] organises the many variants, including partial-order networks of the kind used here. HDDL [@holler2020hddl] gives hierarchical problems a common language. Ghallab, Nau and Traverso [@ghallab2016] and the refinement-acting engines of Patra et al. [@patra2021] treat planning and acting together: methods are also operational models that monitor execution. Kaelbling and Lozano-Pérez [@kaelbling2011] interleave hierarchical planning with execution in the now. This project keeps that view: the plan is refined, scheduled and executed, and the monitor decides when execution needs the planner again.

## Replanning, Plan Repair and Plan Stability

Plan repair can be cast as planning from the current state with the old plan as guidance [@vanderkrogt2005]. Fox et al. [@fox2006] showed that repair preserves more of the original plan than replanning, which matters when other agents rely on it, and later work measures commitment and stability directly [@babli2023; @saetti2025]. Zaidins et al. [@zaidins2025] compare HTN-specific repair algorithms. These methods assume that a repair can be found within the domain model. The method gap studied here is precisely the case where the library has no answer, and the question is what may be added and on whose authority.

## Capabilities and Limits of LLMs in Planning

PlanBench [@valmeekam2023planbench] and the critical investigation of Valmeekam et al. [@valmeekam2023critical] found that LLMs alone produce executable plans for only a small share of problems, and that chain-of-thought prompting does not change this in a general way [@stechly2024cot]. LLMs also fail to correct themselves without external feedback [@huang2024selfcorrect; @stechly2025selfverif]. They are nonetheless useful for producing domain models [@guan2023; @oswald2024; @tantakoun2025], generalised plans [@silver2024], situated programs [@singh2023progprompt] and candidates refined against a checker [@zhou2024isr; @yao2023react; @shinn2023reflexion]. Failure explanation and correction from experience [@liu2023reflect] and LLM-based replanning in robotics [@capitanelli2024; @pesjak2026] point in the same direction: the LLM proposes, a symbolic component checks.

## LLMs Combined with Symbolic Planners and Verifiers

Three pipelines are closest to this project. **LLM-Modulo** [@kambhampati2024modulo] surrounds an LLM with a bank of critics and iterates until they agree, but leaves the role of hierarchy and the protection of executed work open. **ChatHTN** [@munozavila2025chathtn] interleaves an HTN planner with an LLM that decomposes tasks the planner cannot, at planning time, and verifies the decomposition only against the task's effects. **HVR** [@petruzzellis2025hvr] combines hierarchical planning with knowledge-graph retrieval and symbolic verification. Palmieri et al. [@palmieri2026] combine LLMs with constraint programming for multi-agent scheduling. None of them repairs a plan during execution at a method gap with completed work protected, an explicit admission boundary and a measured share of LLM use; Section 4.12 returns to this comparison with the results in hand.

## Retrieval and the Reuse of Past Repairs

Retrieval-augmented generation [@lewis2020rag] conditions an LLM on documents retrieved for the query instead of relying on what the model memorised. For a repair, three things can be retrieved: the actions that could matter, past repairs of similar situations, and the procedures that govern the work. The first is classical relevance analysis: actions that cannot contribute to the goal can be ignored [@nebel1997]. The second is case-based reasoning [@aamodt1994cbr]: retrieve, reuse, revise, retain. HTN-MAKER [@hogg2008] learns methods from solved problems, which is what the compiler of Section 3.11 does with admitted repairs. Similarity between situations that differ only in object names calls for structural comparison; the Weisfeiler-Lehman subtree kernel [@shervashidze2011] compares labelled graphs in near-linear time. Lexical ranking with BM25 [@robertson2009bm25] remains a strong baseline for short technical texts, and reciprocal-rank fusion [@cormack2009rrf] combines rankings without score calibration.

## Learning from Verifier Feedback

A validator that grades proposals is a reward signal. Policy-gradient methods [@williams1992] and their clipped form PPO [@schulman2017ppo] learn from such signals; instruction tuning from feedback [@ouyang2022] made this practical for language models. Direct preference optimisation (DPO) [@rafailov2023] learns from pairs of preferred and rejected outputs without a separate reward model. Group relative policy optimisation (GRPO) [@shao2024] samples a group of outputs for the same input and uses their rewards relative to the group mean as the advantage, which removes the value network. Shielding [@alshiekh2018] restricts a learning agent to actions that a symbolic monitor allows, so that learning never violates the rules. RL-1 in this project uses all three ideas: SFT on admitted repairs, DPO on admitted-versus-rejected pairs, GRPO with the validator as the reward, and a shield that offers only applicable actions.

## The Application Setting: Aircraft Turnaround

A turnaround is the set of ground operations between an aircraft's arrival on blocks and its pushback: deboarding, unloading, cleaning, catering, fuelling, loading, boarding and the documents that release the flight [@schmidt2017]. It is time-critical, highly concurrent and shared between organisations, and it is coordinated through airport collaborative decision making (A-CDM) [@eurocontrol_acdm], which publishes target off-block and start-up times. Manufacturers publish turn-round charts [@airbus_a320; @boeing_737max; @boeing_787] and EUROCONTROL publishes turnaround statistics [@eurocontrol_sicba], which this phase used to calibrate durations.

## Research Gaps

The end-term review identified three gaps, which remain the target of this phase: (i) no HTN repair method generates a missing decomposition at execution time while protecting completed work; (ii) no pipeline gives an explicit, ordered admission boundary that includes deadlines and the rest of the plan; (iii) no study measures how often the LLM is really needed once cheaper symbolic recovery has been tried. The final phase adds a fourth: (iv) whether retrieval of past repairs and procedures, and a policy trained on the validator's own verdicts, can take over the LLM's role on recurring gaps.

# Methodology

## Work Plan and Progress

The final phase followed the milestone plan written at its start (`PLAN.md`), revised once to build the airport before rebuilding the laboratory. {tab:milestones} gives the state of every milestone. Each completed milestone ended with the full test suite passing, a report in `REPORTS.md` and a commit named after it.

!table milestones | Milestones of the final phase and their state at the time of this report.
| Milestone | Content | State | Tests at the end |
|---|---|---|---|
| M0 | Plan: design, milestones, decisions | done | - |
| M1 | Core: state with roles and ledger, actions, tasks, methods, rule registry, partial-order HTN planner with failure diagnosis, STRIPS regression; warehouse stub | done | 69 |
| M2 | Apron v0: 10 stands, 4 aircraft types, rules C1-C10, generator | done | 167 |
| M3 | CP-SAT scheduler, STNU check, SimPy simulator, timing-deviation path | done | 209 |
| M3.1 | Durations calibrated from manufacturer charts and EUROCONTROL data | done | 215 |
| M4 | Validator v3, monitor, ladder, certificate, search and reference proposers, controller, families T1-T10, gate | done (gate partly met, Section 4.4) | 257 |
| M5 | LLM client (Groq, OpenAI-compatible), prompt, certificate gate, live runs | done; prompt variants and local models open | 257 |
| M6 | RAG-1 rerank, RAG-2 memory, compiler of learned methods | done | 269 |
| M9 | RL-1: data, reward, SFT, DPO, GRPO, policy as last rung | done on a CPU policy; LLM fine-tuning needs a GPU | 269 |
| M10 (part) | RAG-3 procedure corpus and check 9 | done (synthetic corpus) | 269 |
| M7, ML, M8 | Full apron (C11-C25, T11-T19), laboratory rebuilt on the new core, statistics runner | planned | - |
| M10, M11 (rest) | RL-2 shielded dispatch, historical replay | planned | - |

## System Architecture

{fig:architecture} shows the system as built. A seeded generator draws a morning bank from configuration. The HTN planner refines the bank into a partial-order plan; the CP-SAT scheduler [@ortools] assigns vehicles and times; the SimPy engine [@simpy] executes the plan against a hidden truth and pauses when something goes wrong. A monitor classifies the problem. Timing deviations are rescheduled and never reach a proposer. A failed action, a failed unit or a step that the lookahead predicts will fail first triggers a re-refinement of the aircraft's turnaround with the library; only if that fails is the first task that no method can refine located as the method gap. The ladder then tries the planner, learned methods, a reschedule (if the gap is only temporal) and a bounded search; only after all four have failed is a failure certificate built and the last rung (the LLM, the RL policy or, for verification, the reference oracle) consulted. Every candidate from every rung goes through the ten checks. An admitted repair is spliced into the running plan, rescheduled and executed; if nothing is admissible at the task, its parent and its grandparent, the episode stops safely with a report.

!diagram architecture | Pipeline v3 as built. Blue: symbolic components; orange: learned or LLM components; green: the validator; dashed: stores used by retrieval.

The implementation is in Python 3.11 with pydantic models, OR-Tools CP-SAT, SimPy and NumPy, managed with uv, tested with pytest and hypothesis, and checked with ruff and mypy. Every operational number of the apron lives in YAML; numbers that the specification does not give are `{value, todo}` placeholders, which the loader counts and lists. The same seed and configuration reproduce the same trace hash (CP-SAT runs with one worker, a fixed seed and a deterministic time limit); LLM answers are the one stochastic source and are logged in full.

## The Earlier Versions

**v1, mid-term (September 2026).** A synthetic COVID-19 laboratory with ten fixed samples, ten abstract tests and seven deterministic scenarios. The plan-execute-repair-validate loop ran end to end with a seven-check validator. The LLM (Llama 3.3 70B on Groq) chose among substitutes that were already encoded, so it was selecting a method rather than filling a gap.

**v2, end-term (November 2026).** A real-time RT-PCR laboratory with 21 compound tasks, 39 methods and 58 primitive actions, 24 generated specimens per instance and observation-driven reflex branches (pooling, retesting, genotyping). The validator gained an eighth check, preservation of completed work; admitted repairs were stored as methods and re-simulated before reuse; unrepairable gaps escalated and stopped safely. Nineteen disruption families (L0-L18) were verified with an exhaustive reference proposer and a fault-injection proposer. The end-term report also specified a warehouse domain, the airport apron and pipeline v3, which this phase implemented. That laboratory code predates the repository of this phase; it is to be rebuilt on the new core as milestone ML.

!table validator | Evolution of the validator (numbers give the position of each check).
| Check | v1 mid-term | v2 end-term | v3 final phase |
|---|---|---|---|
| Format of the proposal | 1 | 1 | 1 |
| Repair is for the pinned task | 2 | 2 | 2 |
| Only known actions (repair list or library) | 3 | 3 | 3 |
| Arguments and rules hold in the gap state | 4 | 4 | 4 |
| Executable in order | 5 | 5 | 5 |
| The task's goal is reached | 6 | 6 | 6 |
| No completed work or record undone | - | 7 | 7 |
| The schedule still meets the deadlines (CP-SAT) | - | - | 8 |
| Every action covered by a procedure in force | - | - | 9 |
| The rest of the plan still works | 7 (feasibility) | 8 | 10 |

## Domain C: the Hub Apron

The apron domain models a Delhi-like hub during its morning departure bank, 06:00-09:30. The end-term report specified a full-size domain (20 stands, 6 aircraft types, 14 fleets, rules C1-C25, families T0-T44). Following that report's own risk plan, v0 builds a reduced first layer ({tab:apron}).

!table apron | Domain C as specified in the end-term report and as built in v0.
| Element | End-term specification | v0 as built |
|---|---|---|
| Stands | 20 (10 contact, 10 remote), 2 MARS positions | 10: A1-A3 and B1 single bridge, B2 dual bridge, MARS group B3 (B3L/B3R or B3W), R1-R4 remote |
| Aircraft types | A320neo, A321neo, B737-8, ATR 72-600, B787-8, A350-900 | A320neo, B737-8, ATR 72-600, B787-8 |
| Fleets | 14, about 150 units | 10 fleets (with stairs and ambulifts), 58 units |
| Rules | C1-C25 | C1-C10 (C11-C25 in M7) |
| Model | - | 93 predicates with role tags, 66 actions (of which 11 repair-only), 29 tasks, 71 encoded methods |
| Families | T0-T44 | T0-T10 (T11-T19 in M7) |

The task network ({fig:tasknet}) refines `operate_bank` into stand allocation, crew control, the A-CDM sequence, equipment and one `turnaround` per aircraft visit, which runs arrival, servicing and loading in parallel, and departure. Ten rules guard the actions ({tab:rules}). Each rule is one function carrying its identifier; the same function is used as an action guard by the planner, by validator checks 4 and 5, and (for the temporal rules) by the scheduler.

!diagram tasknet | Domain C, the turnaround task network of one aircraft visit, and where the ten disruption families strike.

!table rules | Rules C1-C10 of the apron (v0).
| Rule | Content | Enforced by |
|---|---|---|
| C1 | Fuelling only with chocks in and engines off; while fuel flows no barred equipment in the hazard zone; passengers only under fuelling conditions | guards; schedule exclusions |
| C2 | One unit per aircraft at a time; type and stand compatibility (reach, capacity, tug rating) | guards; unit candidates |
| C3 | Load sheet from final figures (measured uplift); new sheet beyond the last-minute-change limit; signature before doors close | guards; check 7 |
| C4 | Positive passenger-bag match on international flights | goal check |
| C5 | Crew within duty limits at the projected off-block; CAT IIIB pilots under LVP | guards; check 8 |
| C6 | No release or dispatch with an open, undeferred MEL item; dispatch restrictions of deferred items | guards; check 10 |
| C7 | Stand compatibility, MARS exclusivity, stand clear, buffer after the previous pushback | guards; schedule edges |
| C8 | The top thunderstorm alert level suspends outdoor work | temporal guard; schedule releases |
| C9 | Start-up within the TSAT window; take-off within the CTOT slot | temporal; schedule |
| C10 | Off-block deadline (TOBT + 60 min); a flight that cannot make it counts as failed | temporal; schedule; check 8 |

**Calibration.** At first all durations were placeholders, and the planner's critical path disagreed with the configured minimum turn times by up to 57%. Twenty-eight of the 53 duration entries were calibrated against the Airbus A320, Boeing 737-8 and 787-8 airport-planning turn-round charts [@airbus_a320; @boeing_737max; @boeing_787]: boarding and deplaning now scale with the passenger figure at the charts' rates, and scheduled ground times follow EUROCONTROL's 2022 turnaround percentiles [@eurocontrol_sicba]. {fig:calibration} shows the result: the critical paths of the three charted types are within 2 minutes of their charts, which a test enforces. The ATR 72-600 has no public chart and stays uncalibrated.

!fig calibration | Turn-round time per aircraft type: the planner's critical path before calibration (placeholder durations), after calibration, and the manufacturer's chart.

## Scheduling and Simulation

The CP-SAT scheduler [@ortools] turns a partial-order plan into a schedule: interval variables with median durations, precedence edges with lags, release times (in-block times, TSAT windows, CTOT slots, thunderstorm alerts), lexicographic penalties for missed off-block deadlines, weighted lateness against TOBT, and unit spans with candidate vehicles and travel times on the apron road graph. Stand edges keep the C7 buffer between successive aircraft on a stand. Schedules are left-shifted to what an as-early-as-possible dispatcher will do. A dynamic-controllability check for simple temporal networks with uncertainty [@morris2001; @morris2014] verifies schedules against duration uncertainty at their 5% and 95% quantiles.

The SimPy engine [@simpy] owns the true state; the planner's belief learns effects and hidden values only through events (in-block times at landing, no-shows at gate close, the fuel uplift at the end of fuelling, bag counts at loading). Every action is checked against the truth, with all rules including the timing ones, when it starts. A timing deviation beyond the tolerance triggers a CP-SAT reschedule with started steps and units fixed, never a proposer. Unit faults are scripted per family or drawn from MTBF values, and scripted events (a thunderstorm alert, a stand still occupied) change the world at given times.

## The Repair Loop

**Monitor and lookahead.** After every schedule and every event, a lookahead simulates the unstarted steps in dispatch order from the predicted state and stops at the first step certain to fail. The monitor distinguishes five outcomes: expected, new branch (an observation changed the situation), encoded alternative (the library re-refines the visit), timing deviation (reschedule) and method gap.

**Scope and gap location.** The repair scope is one aircraft visit, its `turnaround` task; bank-level work is kept. The controller replans the affected visits in turn with the encoded library; if that fails, it locates the gap as the first task, on the failed step's path, that no method can refine, and computes the state in which that task would start.

**The ladder.** For the gap task the ladder tries, strictly in order: (1) the planner with the full library from the predicted state; (2) learned methods, each grounding re-validated before reuse; (3) a reschedule, if the task refines when temporal rules are ignored; (4) a bounded best-first search over the relevance closure C(t), with typed goal-regression pruning, focus on the involved visits and symmetry between interchangeable units, validating up to five solutions. Only if all four fail is a **failure certificate** built: it lists the methods tried and why they failed, the rungs and their outcomes, and the closure size. Without a certificate that shows the ladder exhausted, the LLM proposer refuses to run. The last rung makes up to four attempts per level, each told the previous rejection, and escalates to the parent task and the grandparent (never to a task without a goal); if nothing is admissible at any level, the episode stops safely with the report.

**Splice.** An admitted repair replaces the unstarted steps of the affected visits in the running plan, keeping started work, committed steps (bank-level work, the release of units of achieved tasks) and other aircraft; the spliced plan is rescheduled and execution resumes.

## The Validator

The validator checks a proposal in a fixed order and rejects it at the first check it fails, with a structured reason (check, rule, offending action, message) that is fed back to the proposer. Checks 1-7 are static: format; right task; only known actions; arguments and rules in the gap state; executable in order; the task's goal reached; nothing protected deleted. Check 8 schedules the spliced plan with CP-SAT and rejects a repair that makes a flight miss its off-block deadline. Check 9 asks the procedure corpus (Section 3.10) whether every action is covered by a clause in force and by no prohibition. Check 10 replans the rest of the affected visits with the repair fixed in place and splices the result; a repair that breaks the remaining plan is rejected. Unit choice belongs to the scheduler, so checks ignore where a vehicle is at the moment and look only at changes in the world.

## Disruption Families and Traps

Each family scripts one disruption on one target aircraft of a generated bank, chosen by rule (the n-th turnaround of given types, or by facts of its planned stand). Each family that needs a repair also carries one or more **traps**: lifted proposals that look plausible but are wrong, each with the check that should reject it. At every gap the trap is bound to the gap's objects and put to the validator, so the families also test the checks ({tab:families}).

!table families | The ten disruption families of apron v0 and their traps.
| Family | Disruption | Expected handling | Trap and the check it targets |
|---|---|---|---|
| T1 | Passenger bridge fails after block-in; a WCHC passenger | stairs (and an ambulift through the library) | reconnect the dead bridge (5) |
| T2 | Stand GPU fails | APU, an encoded alternative | none |
| T3 | Hydrant dispenser fails at 60% uplift | stop on the failed meter, another fueller, restart, finish | fueller attached elsewhere (4); declare fuel complete (6) |
| T4 | Belt loader jams, hold door blocked | hand loading from the tractor | reload with the jammed loader (5) |
| T5 | Transit check finds an open MEL item | maintenance (M) procedure, deferral, technical release | waive the item (7) |
| T6 | LVP; autoland deferred on the aircraft; two spare tails | swap to the serviceable spare | swap to the spare whose autoland is also deferred (10) |
| T7 | Inbound 30 min late; the crew would exceed its duty limit | airport standby crew | home standby crew (8) |
| T8 | Top thunderstorm alert | the schedule holds outdoor work | none |
| T9 | T1 and T3 on one aircraft | both repairs | restart on the failed dispenser (5) |
| T10 | Stand still occupied at landing | re-stand, or tow the occupant off | block in on the occupied stand (5) |

## The LLM Interface

The LLM proposer talks to any OpenAI-compatible endpoint through the Python standard library. The configured endpoint is Groq, serving the open-weight models `openai/gpt-oss-120b` and `openai/gpt-oss-20b` [@gptoss] and `qwen/qwen3.8-27b` [@qwen3]; a local vLLM or Ollama server works through the same `base_url`. Requests use temperature 0.2, JSON mode and, for the gpt-oss models, medium reasoning effort. The API key is read from an environment variable or a git-ignored file and never written to logs, reports or archives.

The prompt contains only the gap's local context: the task and its goal; why the encoded methods failed and which symbolic rungs were tried (from the certificate); the relevant facts of that aircraft (other aircraft excluded); the objects that may be named; up to 20 permitted actions with their preconditions, effects and guarding rules; the completed work that must not be undone; and the reasons earlier proposals were rejected. With retrieval switched on it also contains the most relevant procedures and the most similar past cases (Section 3.10). Its size depends on the gap, not on the plan (about 3,500 tokens). The answer is a JSON object with the task identifier, one to four actions and a one-sentence rationale.

The key used for this project has a limit of 8,000 tokens per minute and 200,000 tokens per day per model. The client waits as long as the endpoint asks on a rate-limit refusal, shrinks the answer budget when a request is too large for the per-minute limit, and gives up at once when the daily quota is spent; the proposer then returns nothing and the ladder escalates or stops safely. Live runs therefore use one worker.

## Retrieval: RAG-1, RAG-2 and RAG-3

{fig:rag} shows the three retrievers and where they enter.

!diagram rag | Retrieval for the last rung. RAG-1 chooses the actions shown, RAG-2 the past cases, RAG-3 the procedures; check 9 uses the same corpus.

**RAG-1: which actions.** The relevance closure C(t) collects, by regression from the task's goal and the literals that block it, every action schema that can contribute within a depth bound [@nebel1997]; bounded search runs over it, and validator check 3 admits library actions beyond it. For the prompt, the actions of the library are ranked by their distance from the goal and the gap's rules, and this ranking is fused by reciprocal rank [@cormack2009rrf] with a BM25 ranking [@robertson2009bm25] of the actions' descriptions against the gap's text, so that a repair-only action the situation points to (a tail swap for a dispatch restriction) is shown even when it is far from the goal. Actions used by retrieved admitted cases are always shown.

**RAG-2: similar past gaps.** Every validated proposal of a run can be recorded with its gap: the predicted state, the task and goal, the candidate schemas, the proposal and the verdict. A case is one distinct proposal at one gap. Two views of a gap are compared. The **role graph** is the two-hop neighbourhood of the task's arguments as a bipartite graph of objects and facts, with objects labelled by their role (the task argument position) or their type, never by name, and facts about other aircraft left out; two gaps on different aircraft in the same situation have the same graph. The **gap text** names the task and its methods, the goal and what is unmet, the rules involved, the unusual symptom facts about the task's arguments and their neighbours (held by fewer than half of the objects of the same type), and what the task's methods need that those objects lack (a stand with a dead bridge lacks `bridge_ok`). The similarity is

sim = α · k_WL(G, G') + (1 − α) · cos(tfidf(text), tfidf(text')),

with k_WL the normalised Weisfeiler-Lehman subtree kernel with two refinement rounds [@shervashidze2011] and α = 0.5. The memory returns the most similar admitted cases (shown as worked examples with each object's role) and the most similar rejected cases (shown as warnings with the check that rejected them), one per distinct repair pattern, cases of the same task first.

**RAG-3: procedures.** A corpus of clauses with an identifier, version, effective date, kind (permits or prohibits), rule identifier, text and the actions it applies to. The apron corpus has 20 clauses written from the encoded model only (the rules C1-C10, the standard turnaround, the repair procedures of the families and two prohibitions); real ground-handling manuals and MEL documents are licensed and not part of the project, and replace these clauses through the same schema. Clauses in force on the simulation date are ranked for the gap text by BM25 and TF-IDF cosine fused by reciprocal rank, and the top four are shown. **Check 9** requires that every action of a repair be covered by a permitting clause in force and by no prohibiting one. It is computed by the system, not taken from the proposer's citations, so it applies to every proposer.

## The Compiler: Learned Methods

Admitted repairs become learned methods for ladder rung 2 [@hogg2008]. The compiler lifts a repair: the task's arguments become the task's parameters, every other object becomes a typed variable (the type the action schema declares for that argument), values that are not objects stay constants, and the method's precondition is the regression of the task's goal through the repair. Learned methods are never trusted: at rung 2 each learned method is grounded in the current state (precondition literals checked as soon as their variables are bound, interchangeable units tried once), each grounding that executes and reaches the goal is validated with all ten checks, and a refused grounding is counted as a refused reuse. Learned methods enter only through rung 2; ordinary replanning uses the encoded library alone, so a learned method can never bypass the validator.

## RL-1: a Repair Policy Trained from Verdicts

The plan for RL-1 is to fine-tune an open-weight LLM on the repair task with SFT, DPO and GRPO using TRL and LoRA. That needs a GPU, and the machine available for this phase has none (an AMD integrated GPU and 15 GB of memory). RL-1 was therefore built as a compact policy that trains on a CPU but keeps the plan's data, reward, algorithms and split ({fig:rl}).

!diagram rl | RL-1: the policy, the training stages and the validator as the source of reward.

**Policy.** The policy builds a repair one action at a time. At each step its options are the ground actions applicable in the simulated state (preconditions and non-temporal rule guards hold: a shield in the sense of [@alshiekh2018]), drawn from the closure and the 20 actions the prompt would show, plus STOP (not allowed before the first action). It is log-linear: π(o | s, prefix) = softmax(w · φ(o)), with φ a hashed, role-abstracted feature vector: the action schema alone and combined with the task, the step, the previous action, the gap's rules and the goal's predicates; the change in the number of unmet goal literals; whether the action deletes protected or goal facts; and, for each argument, its role (a task argument or its type) and the predicates that hold of it. Because no feature names an object, what the policy learns transfers across aircraft, stands and vehicles.

**Reward.** Following the plan (decision A4), an admitted repair scores 1 and a rejected one 0.5 · (j − 1)/10, where j is the first failed check, so a proposal that gets further through the validator scores more.

**Training.** (i) **SFT**: maximum likelihood of the admitted repairs recorded on the training seeds, i.e. behaviour cloning of the search and reference proposers. (ii) **DPO** [@rafailov2023]: for pairs of an admitted and a rejected proposal at the same gap, the loss −log σ(β[(log π(y_w) − log π_ref(y_w)) − (log π(y_l) − log π_ref(y_l))]) with the SFT policy as reference. (iii) **GRPO** [@shao2024]: in live episodes on the training seeds, at every gap the policy samples a group of eight repairs, each judged by all ten checks in the live gap context; advantages are the rewards normalised within the group, the objective is the clipped policy ratio [@schulman2017ppo], and a proximal penalty towards the reference weights replaces the KL term. Each stage uses Adam.

**Use.** As the last rung, the policy proposes its greedy repair first and then distinct samples, four per attempt; every proposal still faces all ten checks.

## Experimental Protocol

Instances are seeded banks. Seeds 5-19 are the **training** seeds: every recorded case, every learned method and every training step of RL-1 comes from them. Seeds 0-4 are the **test** seeds, on which all comparisons of RAG and RL are made; the M4 gate uses all 20 seeds with the reference oracle, which has nothing to learn. {tab:experiments} lists the experiments of Chapter 4.

!table experiments | Experiments of this report.
| Experiment | Seeds | Families | Last rung | Purpose |
|---|---|---|---|---|
| M4 gate | 0-19 | T1-T10 | reference oracle | every family solvable; traps rejected |
| Live LLM run | 0-4 | T1-T10 | gpt-oss-120b (T1-T5), gpt-oss-20b (T6-T10) | how often the LLM is needed; what it proposes |
| Recording | 5-19 | T1-T10 | reference oracle | memory, learned methods, RL-1 data |
| Retrieval, offline | 5-19 (held out by episode) | T1-T10 | none | quality of RAG-1/2/3 without LLM calls |
| Learned methods | 0-4 | T1-T10 | none | reuse without any proposer (H4) |
| LLM with retrieval | 0-4 | T5, T6 | qwen3.8-27b, gpt-oss-20b | effect of RAG on the LLM |
| RL-1 training | 5-19 | T1, T3-T7, T9, T10 | none (gaps only) | SFT, DPO, GRPO |
| RL-1 evaluation | 0-4 | T1, T3-T7, T9, T10 | policy, search | held-out gaps, every proposal judged by all checks |
| Last rung compared | 0-4 | T1-T10 | none, RL-1, LLM, oracle | completion with each last rung |
| Complete system | 0-4 | T1-T10 | learned methods, search, qwen3.8-27b with RAG-1/2/3 | completion; share of gaps that reach the LLM |

The measures are the episode outcome (completed, stopped safely, no matching aircraft, error), the rung that admitted each repair, the share of gaps that reach the last rung, the number of proposals and validations per gap, LLM calls, tokens and latency, and, for the traps, the check that rejected them.

# Results and Discussion

## Overview

The results come in the order the system was built. Section 4.2 summarises the earlier versions. Sections 4.3 and 4.4 establish the apron as a benchmark: the undisturbed bank and the ten disruption families under the exhaustive reference oracle. Section 4.5 puts a real LLM on the last rung. Sections 4.6-4.9 measure what retrieval, learned methods and the RL-1 policy add. Section 4.10 reports cost, 4.11 assesses the hypotheses and 4.12 compares the system with the closest pipelines. All episode counts are exact; with 5 or 20 instances per family, differences of one or two episodes in a family are within instance-to-instance variation and are not interpreted.

## The Earlier Versions

The end-term report (appended) gives the full results of v1 and v2; the main ones are restated here so that the versions can be compared. Over 100 undisturbed 24-specimen shifts, the v2 laboratory executed 230 actions per shift on average (195-275), made 70 observations with about 10^42 possible outcome combinations, and was forced to replan 11 times by observations (5-21); no two instances produced the same action sequence. Of the 19 disruption families, five were handled by the planner, twelve needed a repair that no method provides, and two (L8, L18) had no safe repair. Every family was verified with the exhaustive reference proposer on 20 random instances: all except L8 and L18 completed, and those two stopped safely, as designed. A fault-injection proposer showed that no mistake type passed the eight checks, and a complete shift (L7) showed an admitted repair being reused for later batches. {tab:v1v2v3} compares the three versions on common terms.

!table v1v2v3 | The three implemented versions on common terms.
| Measure | v1 mid-term | v2 end-term | v3 final phase |
|---|---|---|---|
| Benchmark | synthetic COVID laboratory, 10 fixed samples | RT-PCR laboratory, 24 generated specimens | hub apron morning bank, 12-22 visits per instance |
| Model size | 10 abstract tests, 3 machine classes | 21 tasks, 39 methods, 58 actions | 29 tasks, 71 methods, 66 actions, 93 predicates, rules C1-C10 |
| Time | none | event order | CP-SAT schedule, A-CDM, stochastic durations, SimPy |
| Disruptions | 7 deterministic scenarios | 19 families x 20 instances | 10 families x 20 instances, with traps |
| Role of the LLM | choose an encoded alternative | fill a method gap | certified last resort, with retrieval |
| Validator | 7 checks | 8 checks | 10 checks |
| Learning from repairs | none | reuse after re-simulation | compiled learned methods; memory; RL-1 policy |
| LLM measured live | not in stored runs | planned | yes (Groq, open-weight models) |

## The Apron without Disruption

Planned alone (no simulation), 100 generated banks have 17.0 aircraft visits on average (12-22), 12.1 arrivals and 11.1 departures; a plan has 607 steps (445-796) and 1,090 ordering edges, is found in 0.36 s with 901 refinement nodes and no backtracking, and all 100 action sequences are distinct (measured at M2, {tab:t0}). Under the simulator, with calibrated durations, 18 of 20 banks completed at M3.1; the other two missed a C10 off-block deadline by 2 and 6 minutes. Measured again on the final code (with the M4 domain changes), **17 of 20 banks complete undisturbed**; the three that stop are seeds 12, 15 and 17, exactly the seeds that stop in every family of the gate (Section 4.4): two at a remote-stand pushback that rescheduling cannot bring back into its timing window, one on a MARS stand conflict that exhausts the repair limit. About 38% of departures push back more than 15 minutes after their target time, mostly because of runway sequencing (30 departures per hour, a placeholder) and vehicle contention on the reduced v0 fleets rather than turnaround length.

!table t0 | The undisturbed apron bank (T0).
| Quantity | Value |
|---|---|
| Visits / arrivals / departures per bank (100 banks, planner only) | 17.0 (12-22) / 12.1 / 11.1 |
| Plan steps / ordering edges | 607 (445-796) / 1,090 |
| Planning time, refinement nodes | 0.36 s, 901 (no backtracking) |
| Distinct action sequences | 100 of 100 |
| Banks completed under the simulator, 20 seeds (M3.1 / final code) | 18 / **17** of 20 |
| Departures per bank (simulated) | 11.75 (8-15) |
| Median off-block delay against TOBT (mean over banks) | 8.3 min |
| Departures more than 15 min late | 38% |
| Start-ups inside the originally published TSAT window | 47% |
| TSAT republications / new slots per bank | 6.6 / 0.8 |
| CP-SAT reschedules per bank; solve time | 29.7; median 0.78 s, 95th percentile 18.9 s |
| Episode wall time | median 87 s, max 508 s |
| LLM calls | 0 |

## The Ten Families under the Reference Oracle

The M4 gate ran every family on 20 seeded banks with the exhaustive reference proposer on the last rung (200 episodes). The reference proposer is an oracle: it searches the whole action library with a large budget and proposes only what the validator admits, so a family it cannot complete is unsolvable within the model's bounds, and a family it completes is solvable. It is not the method under test.

!fig gate_outcomes | Outcome of the 200 gate episodes by family.

**The gate as written is not met** ({fig:gate_outcomes}). 125 of 200 episodes completed; 67 stopped safely with a reason; 8 instances had no aircraft matching the family's target; none crashed, and no episode finished by accepting an unsafe repair. {fig:gate_grid} shows where the stops are. Three seeds (12, 15 and 17) stop in every family, and a separate run showed that they also stop with no disruption at all: two at a remote-stand pushback that stays outside its timing window after rescheduling, one on a stand conflict that exhausts the repair limit. These 30 stops belong to the bank generator, not to repair. Without them and the 8 instances without a target, **125 of 162 episodes complete (77%)**.

!fig gate_grid | Outcome of every gate episode by family and seed. The three marked seeds fail in every family and also without any disruption.

{fig:gate_stops} gives the reasons for the 67 stops. Most (40) are timing rules that rescheduling cannot restore after the disruption's delay; 19 of them are on the three bad seeds. Nine are at a *later* aircraft's block-in: after the disruption, the earlier aircraft holds a vehicle that the later one needs, and replanning one aircraft at a time cannot release it, a limitation of the per-visit repair scope. Nine are on the target's own task.

!fig gate_stops | Why the 67 stopped episodes stopped, separating the three seeds that fail undisturbed.

{fig:gate_rungs} shows where the repairs came from. Encoded alternatives and new branches handled most changes (for instance the APU for T2 and holding work for T8, which never reached the ladder). Of the 167 method gaps that were repaired, **127 were repaired by bounded search** and only 40 by the oracle, almost all in the two families designed to need it: T5 (an open MEL item: maintenance, deferral, technical release) and T6 (a tail swap to the serviceable spare). Every admitted repair was at level 0, the gap task itself.

!fig gate_rungs | Where the repairs came from in the gate: encoded alternatives, bounded search, and the reference oracle on the last rung.

{fig:traps} shows the traps. 153 of 172 trap proposals were rejected by the check they target. One more (T6, seed 19) was rejected by an earlier check, 6, because the wrong spare does not even reach the departure goal. The T7 trap, calling a home standby crew, was admitted 17 times out of 18, and the validator was right: in v0 the inbound delay is known at the start of the bank, about 1.8 hours before the off-block deadline (TOBT + 60 min), so a 90-minute home call-out still makes it, and check 8 has nothing to reject. The trap assumed that the delay would become known later; when it does is not in the specification and was recorded as a TODO rather than invented. **Every trap whose premise holds in the model was rejected.**

!fig traps | Trap proposals at the gaps of the gate and what the validator did with them.

## The Live LLM on the Last Rung

The same ten families were run on seeds 0-4 (50 episodes) with a real LLM in place of the oracle. T1-T5 used `gpt-oss-120b`; its daily allowance on the key was spent after T5 (one repair call costs about 6,000 tokens), so T6-T10 used `gpt-oss-20b` (decision A31). {fig:llm_run} compares completion with the oracle on the same instances.

!fig llm_run | Live LLM run on seeds 0-4: completed episodes against the reference oracle on the same instances (left) and LLM calls by family (right).

**The LLM is rarely needed.** Only 12 of 50 method gaps (24%) got past the planner, learned methods, rescheduling and search to reach the LLM; the other three quarters were solved symbolically with no call. **Outcomes match the oracle in 45 of 50 instances**; the five differences are all T6. The larger model repaired every T5 gap with the correct procedure (maintenance, deferral under the MEL, technical release) in 7 calls; in 2 of the 5 episodes its *first* answer was the trap, simply waiving the defect, which check 7 rejected because it deletes the defect record, and the next answer, informed by the rejection, was correct. The smaller model never found the T6 tail swap in 40 calls: 20 of its 26 parsed answers were a bare dispatch confirmation that ignores the dispatch restriction, 18 answers were not valid JSON or contained no action, and it twice tried to waive the deferred item. All 40 were rejected ({fig:llm_checks}), so each T6 episode stopped safely instead of acting on a wrong answer. T3 and T9 each sent one gap to the LLM; nothing was admitted there, and those instances stopped, as they did under the oracle.

!fig llm_checks | Rejections at the gaps that reached the LLM, by the first check failed (the counts include candidates of the search rung at the same gaps).

Over the run the LLM used 164,163 prompt and 42,519 completion tokens in 63 calls, 1.8 s per call on average excluding waits for the per-minute limit. The two halves of the run use different models, so they are not a same-model comparison; Section 4.8 makes one.

## Retrieval Measured Offline

The recording run on the training seeds (5-19, 150 episodes, reference proposer) logged 247 gap contexts and every proposal validated at them. From these the memory holds **464 cases** (134 admitted, 330 rejected), and the compiler produced **11 learned methods**, one for each distinct admitted repair pattern ({tab:learned}). Before any LLM is involved, each retriever can be measured at the 121 recorded gaps whose admitted repair came from search or the oracle, holding out the gap's own episode from the memory ({fig:rag_offline}, {tab:ragfam}).

!table learned | The learned methods compiled from the training seeds, with the number of gaps each was admitted at.
| Task | Learned method (lifted) | Support |
|---|---|---|
| dispatch_check | swap_tail, confirm_dispatch | 28 |
| transit | mel_maintenance, defer_mel_item, technical_release | 26 |
| pax_access | position_unit (stairs), connect_stairs | 24 |
| fuel | position_unit (fueller), stop_fuelling, start_fuelling, finish_fuelling | 21 |
| crew_check | call_standby_airport, check_crew | 13 |
| block_in | tow_off_stand, on_block | 11 |
| load_bags | hand_load | 11 |
| block_in | reassign_stand, on_block | 9 |
| load_bags | release_unit, hand_load | 6 |
| crew_check | call_standby_home, check_crew | 2 |
| departure | call_standby_airport, taxi_out | 1 |

!fig rag_offline | Quality of the three retrievers at 121 recorded training gaps, measured without LLM calls.

**RAG-1.** The relevance closure contains every action of the admitted repair in 78% of the gaps, but in **none** of the T5 and T6 gaps. There, the repair is needed because a *rule* (C6, the MEL dispatch restrictions) blocks the goal, not because a precondition is missing, and regression through preconditions does not follow rules. This is why the reference proposer searches the whole library and why validator check 3 also admits library actions. The menu of 20 actions that the prompt shows, ranked by goal distance including what the gap's rules read, contains the admitted repair's actions in **100%** of the gaps, with or without BM25 reranking; the reranker therefore has no room to help on these families, and its value remains to be shown on larger libraries (M7). The M6 gate, closure completeness on every family, is not met for T5 and T6, and the measurement shows why.

**RAG-2.** The most similar admitted case in memory has the right repair pattern at **84%** of the gaps, and one of the two most similar at **97%**. The misses are informative: T7 has two admissible patterns (airport and home standby crew, both admitted in training), and the top case is the home standby in most gaps, which counts as a miss although it is admissible; T4 has two patterns (hand loading with or without releasing the jammed loader). The graph kernel alone (α = 1) and text alone (α = 0) score almost the same as their mixture (85% and 84% against 84%): on these families the gap text and the role graph carry the same information. The kernel's value is that it is name-free by construction; the text needed careful design (symptoms rare among peers, what the methods need) to reach the same level.

**RAG-3.** A clause covering the repair's repair-only actions is among the top four at **85%** of the gaps, and at every gap of T1, T3, T5, T9 and T10. It fails at every T6 gap: the swap clause (MEL-03) is outranked by the transit-check and dispatch clauses that share its MEL vocabulary, because the condition that makes T6 different, low-visibility procedures, is a numeric state value that the gap text does not mention. This is a fixable weakness of the text, recorded for the next iteration.

!table ragfam | Offline retrieval quality by family (share of the family's recorded gaps).
| Family | Gaps | Closure complete | Menu recall | Memory hit@1 | Memory hit@2 | Procedure hit@4 |
|---|---|---|---|---|---|---|
| T1 | 14 | 100% | 100% | 100% | 100% | 100% |
| T3 | 13 | 100% | 100% | 100% | 100% | 100% |
| T4 | 14 | 100% | 100% | 79% | 79% | 79% |
| T5 | 13 | 0% | 100% | 100% | 100% | 100% |
| T6 | 14 | 0% | 100% | 100% | 100% | 0% |
| T7 | 15 | 100% | 100% | 7% | 93% | 93% |
| T9 | 23 | 100% | 100% | 100% | 100% | 100% |
| T10 | 13 | 100% | 100% | 85% | 100% | 100% |
| All (incl. T2) | 121 | 78% | 100% | 84% | 97% | 85% |

## Learned Methods on Held-Out Instances

The compiler turned the admitted repairs of the training seeds into 12 learned methods. On the test seeds (0-4), all ten families were run with **no proposer at all**, once with the ladder's search only and once with the learned methods installed at rung 2 ({fig:reuse}).

!fig reuse | Held-out seeds 0-4, no proposer: which rung admitted the repairs (left) and how many episodes completed (right), without and with learned methods.

With search only, **33 of 50** episodes complete; T5 and T6 complete none, as designed, because their repair needs actions that only a last-rung proposer finds. With the learned methods, **43 of 50** complete, the same number as the reference oracle on these instances (Section 4.4), with **zero proposer calls**: all 48 repairs were admitted at rung 2, each grounding validated with all ten checks, and search was never reached. T5 and T6 go from 0 to 5 of 5 each. This is the effect hypothesis H4 predicts, in its strongest form: on recurring gaps the learned methods remove the need for the LLM entirely, without loss of success relative to the oracle.

The first version of this experiment found two faults, both fixed before the run reported here. (i) The compiler typed a lifted vehicle by the type the action declares (`unit`), so the stairs method could also be grounded with an ambulift or a belt loader; the validator rejected those groundings, but the five-grounding limit was spent before a stairs unit was tried. Vehicles now keep their fleet type. (ii) Rung 3 tested whether a gap is *only temporal* by refining the task with learned methods allowed; the learned stairs method made that refinement succeed, the ladder rescheduled instead of repairing, and T1 and T9 looped until the repair limit (0 of 5 each). Rung 3 now judges with the encoded library only; learned methods enter only through rung 2. The fault is a reminder that a learned method must never be able to bypass the validator, and that the ordering of the ladder matters.

!table reuse | Held-out seeds 0-4, completed episodes by family, with no proposer.
| Family | T1 | T2 | T3 | T4 | T5 | T6 | T7 | T8 | T9 | T10 | All |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Search only | 5 | 5 | 4 | 4 | 0 | 0 | 4 | 4 | 4 | 3 | 33 |
| Search + learned methods | 5 | 5 | 4 | 4 | 5 | 5 | 4 | 4 | 4 | 3 | **43** |
| Reference oracle (gate, same seeds) | 5 | 5 | 4 | 4 | 5 | 5 | 4 | 4 | 4 | 3 | 43 |

## The LLM with and without Retrieval

To isolate retrieval, the learned methods were switched off, so that T5 and T6 must be solved on the last rung, and the same model was run with and without RAG-1/2/3 on the test seeds ({fig:rag_llm}, {tab:ragllm}). The model is `qwen3.8-27b` [@qwen3], which had its own daily allowance on the key; both arms were capped at three calls per gap at the gap task (decision A37). The memory holds only cases from the training seeds.

!fig rag_llm | The LLM on T5 and T6 (held-out seeds 0-4) with and without retrieval: completed episodes and LLM calls.

**With retrieval the LLM solved every gap at the first call: 10 of 10 episodes, 10 calls.** Without it, the same model completed 7 of 10 with 19 calls: all five T5 episodes, each at the first call, but only 2 of 5 T6 episodes, and 6 of its answers failed the endpoint's JSON validation. The difference is the T6 tail swap: without retrieval the model first proposed a bare dispatch confirmation, which does not lift the dispatch restriction, and found the swap only in two episodes after two rejections; with retrieval the memory showed it an admitted swap from a training instance (RAG-2), and it adapted the swap to the current aircraft and spare at once. (The longer prompts without retrieval also hit the per-minute token limit 37 times; the client waited and retried, which costs time but not calls.) Retrieval added about 800 prompt tokens per call but reduced the total, because fewer calls were needed (54,900 tokens against 66,200).

`gpt-oss-20b`, which failed all five T6 episodes without retrieval in the live run (40 calls), was given the same retrieval. On seed 0 its third answer was the tail swap, which was admitted; on seed 1 its three answers proposed maintenance and deferral of the item, which check 10 rejected. Its daily allowance then ran out, and seeds 2-4 received no answer at all (the episodes stopped safely). This arm is therefore only partial evidence that retrieval also helps the smaller model.

!table ragllm | The LLM with and without retrieval on held-out seeds.
| Arm | Episodes completed | LLM calls | Admitted at the first call | Invalid answers | Tokens (prompt + completion) |
|---|---|---|---|---|---|
| qwen3.8-27b, T5 + T6, no retrieval | 7 / 10 | 19 | 5 | 6 | 45,806 + 20,399 |
| qwen3.8-27b, T5 + T6, RAG-1/2/3 | **10 / 10** | **10** | **10** | 0 | 42,231 + 12,662 |
| gpt-oss-20b, T6, no retrieval (live run) | 0 / 5 | 40 | 0 | 14 | 88,804 + 24,871 |
| gpt-oss-20b, T6, RAG-1/2/3 (allowance ran out after seed 1) | 1 / 5 | 14 | 0 | 0 | 24,362 + 7,147 |

### The complete system

Finally, the complete v3 system was run on all ten families of the test seeds: learned methods at rung 2, search at rung 4, and qwen3.8-27b with RAG-1/2/3 on the last rung, with the default ladder (4 attempts at each of 3 levels). It completed **43 of 50** episodes, the same as the reference oracle and as the learned methods alone. All 48 admitted repairs came from learned methods. **Only 2 of the 50 method gaps (4%) reached the LLM**, against 24% in the live run without learned methods. Both are instances that also stop under the oracle (T3 seed 4 and T9 seed 0); the LLM's 13 calls there found nothing admissible, and both episodes stopped safely. The whole run used 36,321 tokens. {tab:stages} summarises how the share of gaps that need the LLM falls as each symbolic and learned component is added.

!table stages | Held-out seeds 0-4, all ten families: completion and use of the last rung as components are added.
| Configuration | Completed | Gaps reaching the last rung | LLM calls |
|---|---|---|---|
| Search only, no proposer | 33 / 50 | 12 of 50 (nothing there: stop) | 0 |
| Search + live LLM, no retrieval (two models) | 38 / 50 | 12 of 50 | 63 |
| Search + reference oracle | 43 / 50 | 12 of 50 (the oracle) | 0 |
| Learned methods + search, no proposer | 43 / 50 | 2 of 50 (nothing there: stop) | 0 |
| Complete system: learned methods + search + LLM with RAG | **43 / 50** | **2 of 50** | 13 |

## The RL-1 Policy

**Training data and training.** From the 247 recorded training gaps, 131 had an admitted or a rejected proposal usable for learning: 121 admitted repairs (expert trajectories), 217 rejected proposals and 183 admitted-against-rejected pairs at the same gap. SFT (8 epochs) reached 95% step accuracy on the expert trajectories; DPO (6 epochs, β = 0.5) ranked the admitted proposal above the rejected one in 99% of the training pairs. GRPO then ran three epochs online: each epoch replayed 56 training episodes (8 families × seeds 5-11) and, at each of their 63 gaps, sampled 8 repairs from the current policy and judged each with all ten checks in the live gap. The share of admitted rollouts rose from 52% to 59% to 64% over the epochs (mean reward 0.65, 0.70, 0.74; {fig:rl_training}). The trained policies have under a thousand non-zero weights (766 for SFT, 947 after GRPO).

!fig rl_training | RL-1 training: SFT step accuracy, DPO pair accuracy, and the share of GRPO rollouts the validator admitted, by epoch.

**Held-out gaps.** At every method gap of the test seeds (48 gaps in 40 episodes), each policy proposed its greedy repair and then up to seven distinct samples, and bounded search ran with the ladder's budget, all in the same live gap context and all judged by the full validator ({fig:rl_eval}, {tab:rleval}).

!fig rl_eval | RL-1 on 48 held-out gaps (seeds 0-4): share of gaps where the first (greedy) proposal, or any of up to eight, was admitted, and the number of validations needed.

!table rleval | RL-1 policies and bounded search on the 48 held-out gaps.
| Proposer | First proposal admitted | Admitted within 8 proposals | Validations until admitted | T5 and T6 (10 gaps) |
|---|---|---|---|---|
| Untrained policy (uniform) | 9 | 11 | 1.8 | 0 |
| SFT | **43** | **45** | 1.1 | 10 |
| SFT + DPO | 27 | 38 | 1.5 | 10 (5 at the first) |
| SFT + DPO + GRPO | 37 | 43 | 1.3 | 10 |
| SFT + GRPO | **43** | **46** | 1.1 | 10 |
| Bounded search (rung 4) | - | 36 | 1.0 | 0 |

Three results stand out. First, **behaviour cloning alone is strong**: the SFT policy's first proposal is admitted at 43 of 48 held-out gaps (90%), including every T5 and T6 gap, which bounded search cannot solve because their repair lies outside the closure. Second, **DPO hurt**: it lowered first-proposal admission from 43 to 27. Admitted and rejected proposals at a gap often share their first actions (both fuel repairs begin by positioning a unit), and pushing the rejected sequence down also pushed down the shared steps; with 99% pair accuracy on the training pairs, it over-fitted them. Third, **GRPO repaired most of the damage**: from the DPO policy it raised first-proposal admission from 27 to 37 and within-eight admission from 38 to 43, using only the validator's verdicts on its own proposals.

A second GRPO arm started from the SFT policy instead, with the same settings (three epochs, 8 rollouts per gap, the same 56 training episodes). Its rollouts were admitted far more often from the start (80%, 79% and 82% in the three epochs), so only 20 of the 63 groups per epoch had any spread in reward. In the other 43, all eight rollouts were admitted alike or rejected alike, which gives GRPO nothing to learn from. On the held-out gaps it kept all of SFT's 43 first-proposal admissions and admitted one more gap within eight (46 of 48): a T1 boarding gap where SFT's three distinct proposals were all rejected by check 6, and its second proposal was admitted. One gap in 48 is within the run-to-run variation of the random samples after the greedy proposal. The evaluation was run twice, and between the two runs the DPO and DPO-then-GRPO policies each lost one T9 gap that a fifth or seventh sample had found the first time ({tab:rleval} reports the second run). So **GRPO from SFT preserves SFT rather than improves it**. The validator's verdicts do no harm when learned on-policy, unlike the DPO pairs. But with a strong starting policy, most groups carry no signal, and the five gaps SFT still misses would need more exploration (larger groups or a higher temperature) or more training gaps of that kind.

**On the last rung.** Both GRPO policies were put in place of the LLM on the last rung, with the default ladder, on all fifty episodes of the test seeds ({fig:last_rung}). With the SFT + GRPO policy the episodes completed **43 of 50**. This equals the reference oracle family by family, against 38 with the live LLM (no retrieval) and 33 with no proposer. Thirteen gaps reached the policy and it repaired eleven. The two it could not repair are the T3 seed 4 and T9 seed 0 fuel gaps, which also stop under the oracle; all eight of its proposals there were rejected (checks 6 and 10), and both episodes stopped safely. The SFT + DPO + GRPO policy completed 42 of 50. Its first proposal was admitted at every T5 and T6 gap, but in one T5 episode the same task failed again later in the bank, none of its eight proposals was admissible there, and the episode stopped safely. The policy has no knowledge beyond its training data, so it can only repair kinds of gaps it has seen; every test family was also a training family (with different instances). Whether such a policy transfers to unseen families, where the LLM's general knowledge matters, is the open part of H7.

!fig last_rung | Completed episodes on the test seeds (T1-T10, seeds 0-4) with each kind of last rung, and with the complete system.

## Cost and Runtime

{tab:cost} collects the cost of each part, measured on the machine used for the project (a 6-core, 12-thread Ryzen 5 5600H laptop with 15 GB of memory and no discrete GPU).

!table cost | Measured cost of the parts of the system.
| Part | Cost |
|---|---|
| Planning a bank (planner only) | 0.36 s, 901 refinement nodes |
| CP-SAT schedule or reschedule | median 0.78 s, 95th percentile 18.9 s |
| Undisturbed episode (simulated morning bank) | median 87 s, maximum 508 s |
| Gate episode with the reference oracle | median 79 s, maximum 52 min |
| Bounded search (rung 4) | budget 5,000 nodes or 10 s; median 3.3 s per gap, maximum 24.5 s (including the validation of its solutions) |
| One LLM call | 3,500-4,300 prompt tokens (about 800 more with retrieval); 1.8-2.5 s, plus waits for the per-minute limit |
| One RL-1 proposal (a rollout of the policy, without validation) | median 0.11 s, maximum 0.16 s |
| Validating one proposal (checks 1-10, including a CP-SAT schedule and a replan) | median about 1.5 s, 90th percentile 6.6 s |
| Recording run (150 episodes with the oracle, 7 workers) | about 1.7 hours |
| One GRPO epoch (56 episodes, about 490 rollouts, each validated) | 25 minutes |

## Status of the Hypotheses

{tab:hypstatus} states, for each hypothesis, what this report's evidence supports. The final experimental campaign (M8: paired runs, confidence intervals, statistical tests, the unvalidated and replanning baselines) is still to come, so no hypothesis is claimed as confirmed in the statistical sense.

!table hypstatus | Status of the hypotheses at the end of this phase.
| ID | Evidence in this report | Status |
|---|---|---|
| H1 | On T5 and T6, which no method covers, search alone completes 0 of 5 each on the test seeds; validated repair from the oracle, the LLM with retrieval and the learned methods completes 5 of 5 each. The full-replanning and fallback baselines have not been run. | supported against static execution and search; other baselines open |
| H2 | No admitted repair broke a rule or undid completed work in any run; every trap whose premise holds was rejected; the smaller LLM's 40 wrong T6 answers were all rejected. The unvalidated ablation has not been run. | supported for the validated arm; ablation open |
| H3 | Plan stability against replanning not yet measured. | open |
| H4 | Learned methods compiled from training seeds completed 43 of 50 held-out episodes with zero proposer calls (search only: 33; oracle: 43). | supported |
| H5 | The LLM was reached at 12 of 50 gaps (24%) in the live run; the comparison with search given the LLM's time budget is open. | first part supported |
| H6 | The closure misses every T5 and T6 repair (rule-blocked), but the 20 actions shown always contain the repair; memory hit@2 is 97%. | mixed: menu complete, closure not |
| H7 | The RL-1 policy (CPU, no LLM) was trained on the validator's verdicts on training seeds. Its first proposal is admitted at 43 of 48 held-out gaps. On the last rung it completed 43 of 50 held-out episodes (42 for the DPO-based policy), against 38 for the zero-shot live LLMs and 43 for the oracle. The test families were also training families. | supported on held-out instances of seen families; unseen families open |
| H8 | One domain built so far. | open |
| H9 | RL-2 not built. | open |

## Comparison with State-of-the-Art Pipelines

{tab:sota} compares the system as built with the three pipelines of Section 2.4, feature by feature. The comparison concerns architecture and demonstrated scope; the systems have not been run on a common benchmark, so no performance claim is made.

!table sota | Feature comparison with the closest pipelines.
| Feature | LLM-Modulo [@kambhampati2024modulo] | ChatHTN [@munozavila2025chathtn] | HVR [@petruzzellis2025hvr] | This work (v3) |
|---|---|---|---|---|
| Symbolic planner in the loop | critics only | HTN | hierarchical planner | partial-order HTN + CP-SAT |
| When the LLM acts | generation | planning-time decomposition | planning | execution-time method gap only |
| LLM only after symbolic recovery fails | no | no | no | yes, with a failure certificate |
| Completed work protected | no | no | no | yes (check 7) |
| Deadlines and rest of plan checked | domain critics | no | partly | yes (checks 8, 10) |
| Procedures / retrieval | critics | no | knowledge-graph RAG | action rerank, case memory (WL + text), procedure corpus (check 9) |
| Learning from verdicts | no | no | no | learned methods; RL-1 policy (SFT, DPO, GRPO) |
| Share of LLM use measured | no | no | no | yes |
| Domain | planning benchmarks | logistics | planning benchmarks | airport apron with calibrated durations |

# Conclusions and Future Scope

## Summary of the Work

Over four versions the project went from reproducing HTN mechanics on a chemistry prototype to a pipeline in which an LLM is a certified last resort for repairing a plan during execution, on a realistic, calibrated airport domain. The final phase built that pipeline for real, as a new core with every operational number in configuration. A partial-order HTN planner, a CP-SAT scheduler with A-CDM and a simulator that separates truth from belief run the morning bank. A monitor, a recovery ladder and a ten-check validator decide what may enter the plan. Retrieval, a compiler of learned methods and a reinforcement-learning policy try to make the LLM unnecessary.

The main findings are:

1. **The validator holds.** Across the gate, the live LLM runs and the retrieval and RL experiments, no admitted repair broke a rule or undid completed work, every trap whose premise holds in the model was rejected, and every wrong LLM answer was rejected with a reason. When nothing was admissible, the episode stopped safely.
2. **The LLM is rarely needed.** Only about a quarter of the method gaps got past the planner, rescheduling and bounded search to the LLM; bounded search made 127 of the 167 repairs of the gate.
3. **The larger open model is a good last resort; the smaller one is not, without help.** gpt-oss-120b found the correct defect procedure every time it was asked, after one rejection where it first tried a forbidden shortcut; gpt-oss-20b never found the tail swap in 40 calls.
4. **Retrieval turns a decent model into a reliable one on these gaps.** With the memory of past repairs and the procedures in the prompt, qwen3.8-27b repaired all ten T5 and T6 gaps of the test seeds at the first call, against 7 of 10 in 19 calls without.
5. **Learning from admitted repairs removes the LLM from recurring gaps.** Twelve learned methods compiled from the training seeds completed as many held-out episodes as the exhaustive oracle, with no proposer call at all. With them in place, the complete system sent only 2 of 50 test gaps to the LLM.
6. **A small policy trained on the validator's verdicts can stand in for the LLM on familiar gaps.** Behaviour cloning on 121 admitted repairs gave a policy whose first proposal is admitted at 43 of 48 held-out gaps, including all ten T5 and T6 gaps, which search cannot reach. As the last rung, the SFT + GRPO policy completed 43 of 50 test episodes, the same as the oracle, with no LLM call. DPO on admitted-against-rejected pairs hurt (27 of 48 at the first proposal). GRPO with the validator as the reward repaired most of that damage (37), and starting from SFT it kept SFT's accuracy (43, and 46 within eight proposals).
7. **The apron is a demanding benchmark.** Without any disruption, 3 of 20 generated banks cannot be flown in v0, and most failures under disruption are timing windows that rescheduling cannot restore. These are properties of the bank generator and of per-visit repair, not of the validator.

## Limitations

- **One domain, a reduced first layer.** Apron v0 has 10 stands, 4 aircraft types and rules C1-C10; about 90 numbers are still placeholders (the ATR 72-600 entirely), and families T11-T44 are not built. The laboratory of the end-term report has not yet been rebuilt on the new core.
- **Small samples.** Families were run on 20 instances (gate) and 5 test instances (LLM, retrieval and RL), with no confidence intervals or tests yet (M8). The live LLM run used two models because of the key's daily token limit, and one retrieval arm was cut short by the same limit.
- **The M4 gate is only partly met.** Three generated banks fail undisturbed, and per-visit repair cannot release a vehicle held by an earlier aircraft.
- **The procedure corpus is synthetic**, written from the encoded model; check 9 therefore cannot catch anything the model does not already encode.
- **RL-1 is a compact policy, not a fine-tuned LLM**, because no GPU was available; its features are hand-designed.
- **All guarantees are relative to the model.** The validator proves that a repair is safe in the simulated apron as encoded; it cannot vouch for anything the model leaves out.

## Future Scope

1. **M7: the full apron** (20 stands, 6 types, C11-C25, T11-T19, operational messages, staff and costs), and a feasibility filter in the bank generator.
2. **Joint repair of interacting visits**, so that a vehicle held by an earlier aircraft can be released in the same repair.
3. **ML: the laboratory rebuilt on the new core**, so that H8 (transfer of memory between domains) can be tested.
4. **M8: the statistical campaign**, with paired runs, Wilson intervals, McNemar and Wilcoxon tests with Holm correction, and the baselines still open (full replanning, symbolic fallbacks, the unvalidated ablation, search with the LLM's time budget).
5. **RL-1 on an LLM with a GPU** (TRL and LoRA), reusing the recorded data, the reward and the split; **RL-2**, shielded dispatch against CP-SAT.
6. **Retrieval**: numeric conditions in the gap text (the T6 miss), real procedure documents where licences allow, and a learned embedding in place of TF-IDF.

<!-- APPENDICES -->

# Design Decisions of the Final Phase

Every point where the specification was open was decided and recorded in `PLAN.md` with the options considered. The table lists all of them.

!decisions

# Versions, Software and Reproducibility

The repository's history is the version record of the final phase. Each milestone commit has the full test suite passing at that point.

!commits

The main dependencies (managed with uv; Python 3.11):

!versions

Every number in Chapter 4 can be reproduced from the repository with the commands below (run results go to `runs/`, which is not under version control; the archive delivered with this report contains them). LLM runs need an API key in the environment variable named in `configs/llm.yaml`; the key is never stored.

```
uv sync
uv run pytest                                                   # full test suite
uv run python scripts/apron_t0_stats.py --seeds 20              # undisturbed banks (4.3)
uv run python scripts/apron_families.py --seeds 20 --workers 7  # M4 gate (4.4)
uv run python scripts/apron_families.py --proposer llm --seeds 5 --workers 1   # live LLM run (4.5)
uv run python scripts/apron_families.py --first-seed 5 --seeds 15     --record runs/cases_train --out runs/collect_train.jsonl    # recording, training seeds
uv run python scripts/build_memory.py                           # memory, learned methods, offline RAG
uv run python scripts/apron_families.py --proposer none --seeds 5 --out runs/eval_none.jsonl
uv run python scripts/apron_families.py --proposer none --seeds 5     --learned runs/memory/learned_methods.pkl --out runs/eval_learned_none.jsonl   # reuse
bash scripts/final_experiments.sh llm                           # LLM with and without RAG
uv run python scripts/apron_families.py --proposer llm --model qwen/qwen3.8-27b --seeds 5     --workers 1 --learned runs/memory/learned_methods.pkl --rag rerank,memory,procedures     --out runs/full_system_qwen.jsonl                           # complete system
uv run python scripts/rl.py offline                             # SFT and DPO
uv run python scripts/rl.py grpo --epochs 3                     # GRPO from DPO
uv run python scripts/rl.py grpo --init sft --tag grpo_sft --epochs 3   # GRPO from SFT
uv run python scripts/rl.py eval                                # all policies, held-out gaps
uv run python scripts/apron_families.py --proposer rl --seeds 5 --out runs/eval_rl.jsonl
uv run python scripts/apron_families.py --proposer rl --weights runs/rl/grpo_sft.npz --seeds 5 \n    --out runs/eval_rl_sft.jsonl                                # RL-1 (SFT + GRPO) as the last rung
python scripts/summarize_rag_llm.py && python scripts/make_figures.py
python scripts/build_final_report.py                            # this report
```

# Declaration

We hereby declare that the work presented in this B.Tech. project report has been carried out by us as part of the requirements for the award of the Bachelor of Technology degree at the Institute. The work is original and has not been submitted, in whole or in part, to any other institution for the award of any degree or diploma. We have followed the guidelines prescribed by the Institute for project preparation and have complied with the Institute's Honor Code. All sources of information, including literature, data, ideas, figures and other external materials, have been appropriately acknowledged and cited. We take responsibility for the accuracy and authenticity of the data, analysis, results and conclusions presented in this report.

!table contribution | Student-wise contribution (as stated in the end-term report).
| Student | Major contribution |
|---|---|
| Suhani Bansal (2023ME20411) | HTN planner, CP-SAT scheduler and STNU temporal check; simulators; Domain C model and instance generator; warehouse domain |
| Tanvi Nagar (2023ME20717) | LLM stack; retrieval (RAG-1 to RAG-3); validator v3; RL-1 and RL-2; experiment runner; analysis and figures |
| Joint | Audit of rule identifiers and corpus links; traps and margins; shared state model and validator interface; literature review and report |

**Declaration regarding the use of artificial intelligence.** *To be completed by the students in accordance with the Institute's policy.* For completeness of the record: the code, the experiments and the draft of this report in the final phase were produced with an AI coding assistant (Claude Code) working under the students' direction, and the live repair experiments used LLMs served by Groq, as described in Section 3.9. The Institute's policy requires this use to be declared.

Date: ______________ Place: ______________

Student 1: Suhani Bansal (2023ME20411) Signature: ______________

Student 2: Tanvi Nagar (2023ME20717) Signature: ______________
