#* Abstract

Hierarchical task network (HTN) planners encode expert procedures as methods, but they have nothing to offer when execution produces a situation that no method covers. Large language models (LLMs) know many workarounds, yet they plan unreliably and cannot check their own output. This project keeps planning symbolic and lets an LLM contribute only a short local repair, of one to four actions, for a single task that no method can refine, which a symbolic validator must admit before it enters the plan. Over four versions the work moved from a chemistry prototype, through a synthetic COVID-19 laboratory (mid-term) and a realistic RT-PCR laboratory with 19 verified disruption families (end-term), to the final phase reported here. In the final phase a new core was built and applied to a hub airport apron during its morning departure bank: a seeded bank generator with every number in configuration, a partial-order HTN planner, a CP-SAT scheduler with airport collaborative decision making, a SimPy simulator that separates truth from belief, and pipeline v3, in which the LLM is a certified last resort behind a ladder of encoded methods, learned methods, rescheduling and bounded search, and every proposal faces ten ordered checks, including deadlines, procedures and the feasibility of the rest of the plan. Durations were calibrated against Airbus and Boeing turn-round charts. Ten disruption families with deliberate trap repairs were run on 20 instances each with an exhaustive reference proposer: 125 of 200 episodes completed, the rest stopped safely, no unsafe repair was admitted, and every trap whose premise holds was rejected; three generated banks fail even undisturbed, and without them 77% complete. A live LLM run on Groq-hosted open-weight models showed that only about a quarter of the gaps reach the LLM. The final phase also built retrieval (an action reranker, a memory of past repairs indexed by a Weisfeiler-Lehman graph kernel and text similarity, and a procedure corpus that switches on the ninth check), a compiler that turns admitted repairs into learned methods, and a reinforcement-learning repair policy trained from validator verdicts with supervised fine-tuning, direct preference optimisation and group relative policy optimisation. On held-out instances, the twelve learned methods compiled from training repairs completed as many episodes as the oracle (43 of 50) with no LLM call; with retrieval a mid-size open model repaired every defect and tail-swap gap at the first call (10 of 10, against 7 of 10 without); the complete system needed the LLM at only 2 of 50 gaps; and the reinforcement-learning policy, used in place of the LLM, completed 43 of 50, the same as the oracle, with no LLM call. A paired campaign on 200 fresh disrupted episodes (v3.1) compared the system with static execution, full replanning and an unvalidated ablation: symbolic local repair completed 44% of the episodes against 8% and 16%, the complete CPU system with learned methods and the RL policy 54%, and got 74% of the scheduled departures out against 17% without recovery; without validation the same policy completed 42%, and 84% of its unchecked proposals would have been rejected. Under the same system, the CP-SAT scheduler got 74% of the departures out, against 56% for first-come-first-served dispatch and 26% for the planner's own units, at about 25 times their scheduling time. Against classical state-space planners (A* and greedy best-first search with goal-count and h_add heuristics) on the same model, the HTN planner planned every bank, up to 717 actions, in about a second, while none of them planned even one aircraft in five minutes; at the held-out gaps they repaired 9 of 48 against 36 for the ladder's bounded search and 45 for the RL policy. Trained without the family it is tested on, the RL policy repaired 33 of 48 gaps (45 when the family was seen), and none whose repair needs actions no other family uses (v3.2). On a second domain, a warehouse, the unchanged core completed all 120 disrupted episodes (v4). No admitted repair in any experiment broke a rule or undid completed work.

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

The project has gone through four versions, and the final one through three increments ({fig:timeline}, {tab:versions}). The first two were built and reported before this phase; the third is the subject of the end-term report (November 2026), which is appended as the last appendix of this report. Section 3.3 summarises the earlier versions and Section 4.2 their results. Versions 3.1, 3.2 and 4 close the gaps that the first draft of this report left open: a paired statistical campaign against the conventional alternatives, a test on families the learned policy has never seen, and a second domain.

!fig timeline | Project phases and final-phase milestones. Final-phase dates are those of the milestone commits; the planned items are the remaining milestones of the plan.

!table versions | The four versions of the project.
| Version | Period | Benchmark | Validator | Role of the LLM | Key result |
|---|---|---|---|---|---|
| v0 prototype | Aug 2026 | Small chemistry domain | none | none | HTN mechanics reproduced |
| v1 mid-term | Sep 2026 | Synthetic COVID-19 laboratory: 10 fixed samples, 10 abstract tests, 7 deterministic scenarios | 7 checks | Llama 3.3 70B (Groq) chooses an encoded alternative | Plan-execute-repair-validate loop works end to end |
| v2 end-term | Oct-Nov 2026 | RT-PCR laboratory: 24 generated specimens, 21 compound tasks, 39 methods, 58 actions | 8 checks (completed work protected) | Fills method gaps only | 19 families verified on 20 instances each: 17 completed, 2 stopped safely as designed |
| **v3 final phase** | Nov-Dec 2026 | Hub apron, morning departure bank (Domain C v0); warehouse stub | **10 checks** (deadlines, procedures, rest of the plan) | Certified last resort, with retrieval; an RL-trained policy as an alternative last rung | Chapter 4, Sections 4.3-4.9 |
| **v3.1 evaluation** | Dec 2026 | Same, on 20 fresh seeds | unchanged; a format-only gate as an ablation | Static, full-replanning and no-validation baselines; search at the LLM's budget | Section 4.10 |
| **v3.2 generalisation** | Dec 2026 | Same | unchanged | RL-1 trained without the family it is tested on | Section 4.13 |
| **v4 second domain** | Dec 2026 | Warehouse (Domain B) with four repair families | unchanged core (checks 1-8, 10) | None needed; the core is tested on a second domain | Section 4.14 |

## Research Question and Hypotheses

The study as a whole addresses one question, unchanged since the end-term report:

*Does validated, LLM-guided local repair recover from unanticipated failures more often than conventional replanning and predefined symbolic fallbacks, while keeping every executed action valid and changing as little of the plan as possible?*

It is divided into the nine hypotheses of {tab:hypotheses}, five core ones and four added with pipeline v3. The final phase was planned to test them in stages; Section 4.16 states, hypothesis by hypothesis, what the evidence of this report supports and what is still open.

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
8. Run a paired campaign on fresh seeds against static execution, full replanning and an unvalidated ablation, measure plan stability, and test the differences statistically (v3.1).
9. Test RL-1 on families it was not trained on (v3.2).
10. Run the unchanged repair core on a second domain (v4), and state the limitations and the remaining work as a roadmap.

## Structure of the Report

Chapter 2 reviews the literature, extended with retrieval and with learning from verifier feedback. Chapter 3 describes the methodology: the work plan, the architecture, the earlier versions, the apron domain, scheduling and simulation, the repair loop, the validator, the families, the LLM interface, retrieval, the compiler, RL-1, the baselines and statistics of v3.1, the unseen-family test of v3.2, the second domain of v4, and the experimental protocol. Chapter 4 reports the results, from the earlier versions to the reinforcement-learning experiments, then the paired campaign, the comparisons with other schedulers and other planners, the unseen families and the second domain, and assesses the hypotheses. Chapter 5 concludes, states the limitations and sets out the remaining work as a roadmap of next versions. The appendices list the design decisions, the versions and the commands that reproduce every number, the declaration, and the end-term report.

# Literature Review

## Hierarchical Task Network Planning and Acting

HTN planning decomposes compound tasks through methods until only primitive actions remain [@erol1994]. SHOP2 [@nau2003shop2] made total-order, forward HTN planning practical, and the survey of Bercher, Alford and Höller [@bercher2019] organises the many variants, including partial-order networks of the kind used here. HDDL [@holler2020hddl] gives hierarchical problems a common language. Ghallab, Nau and Traverso [@ghallab2016] and the refinement-acting engines of Patra et al. [@patra2021] treat planning and acting together: methods are also operational models that monitor execution. Kaelbling and Lozano-Pérez [@kaelbling2011] interleave hierarchical planning with execution in the now. This project keeps that view: the plan is refined, scheduled and executed, and the monitor decides when execution needs the planner again.

## Replanning, Plan Repair and Plan Stability

Plan repair can be cast as planning from the current state with the old plan as guidance [@vanderkrogt2005]. Fox et al. [@fox2006] showed that repair preserves more of the original plan than replanning, which matters when other agents rely on it, and later work measures commitment and stability directly [@babli2023; @saetti2025]. Zaidins et al. [@zaidins2025] compare HTN-specific repair algorithms. These methods assume that a repair can be found within the domain model. The method gap studied here is precisely the case where the library has no answer, and the question is what may be added and on whose authority.

## Capabilities and Limits of LLMs in Planning

PlanBench [@valmeekam2023planbench] and the critical investigation of Valmeekam et al. [@valmeekam2023critical] found that LLMs alone produce executable plans for only a small share of problems, and that chain-of-thought prompting does not change this in a general way [@stechly2024cot]. LLMs also fail to correct themselves without external feedback [@huang2024selfcorrect; @stechly2025selfverif]. They are nonetheless useful for producing domain models [@guan2023; @oswald2024; @tantakoun2025], generalised plans [@silver2024], situated programs [@singh2023progprompt] and candidates refined against a checker [@zhou2024isr; @yao2023react; @shinn2023reflexion]. Failure explanation and correction from experience [@liu2023reflect] and LLM-based replanning in robotics [@capitanelli2024; @pesjak2026] point in the same direction: the LLM proposes, a symbolic component checks.

## LLMs Combined with Symbolic Planners and Verifiers

Three pipelines are closest to this project. **LLM-Modulo** [@kambhampati2024modulo] surrounds an LLM with a bank of critics and iterates until they agree, but leaves the role of hierarchy and the protection of executed work open. **ChatHTN** [@munozavila2025chathtn] interleaves an HTN planner with an LLM that decomposes tasks the planner cannot, at planning time, and verifies the decomposition only against the task's effects. **HVR** [@petruzzellis2025hvr] combines hierarchical planning with knowledge-graph retrieval and symbolic verification. Palmieri et al. [@palmieri2026] combine LLMs with constraint programming for multi-agent scheduling. None of them repairs a plan during execution at a method gap with completed work protected, an explicit admission boundary and a measured share of LLM use; Section 4.17 returns to this comparison with the results in hand.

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
| M8 (v3.1) | Baselines (static, full replanning), no-validation ablation, plan churn, statistics, paired campaign runner | done | 276 |
| v3.2 | RL-1 trained without the tested family (unseen families) | done | 276 |
| v4 | Warehouse repair families W1-W4 on the unchanged core | done | 282 |
| M7, ML | Full apron (C11-C25, T11-T19), laboratory rebuilt on the new core | planned (Section 5.3) | - |
| M10, M11 (rest) | RL-2 shielded dispatch, historical replay | planned (Section 5.3) | - |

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

## Baselines, Ablations and Statistics (v3.1)

The hypotheses compare pipeline v3 with things it is not. Version 3.1 adds those comparisons to the same simulator, so that every arm runs exactly the same seeded bank and disruption and only the recovery differs ({tab:arms}).

!table arms | Arms of the M8 campaign. All run the same 200 (family, seed) episodes; the proposer-only arms differ from v3 symbolic only on the last rung.
| Arm | What happens at a failure | Role |
|---|---|---|
| Static HTN | Nothing: the episode stops at the first failure the monitor sees | baseline (no recovery) |
| Full replanning | Work under way is finished; the planner runs again on the whole bank from the current state, with the encoded library, and its plan replaces every other step not yet started | baseline (H1, H3) |
| v3 symbolic | The ladder without a proposer: encoded alternatives, learned methods if installed, rescheduling, bounded search; then a safe stop | the symbolic part of the system |
| v3 + RL-1 | v3 with the SFT + GRPO policy on the last rung | the CPU system's last rung |
| v3 + learned methods + RL-1 | as above, with the twelve learned methods at rung 2 | the complete CPU system (H4) |
| RL-1 without validation | the policy's first proposal is executed with only a format gate (checks 1-3 and argument types) | ablation (H2) |
| v3 + search at the LLM's budget | the last rung is a search over the whole library, limited to the LLM's time per call | H5 |
| v3 + reference oracle | the exhaustive reference proposer on the last rung | upper bound |

**Full replanning.** When the monitor reports a failure, the remaining steps of tasks already under way are kept, as an operator finishes a fuelling already begun (the library has no method to resume one half-done, and abandoning it would fail for the wrong reason), and units whose task is finished are released. Every other step not yet started is dropped, and the planner refines the bank's top network again from the predicted state, skipping what is already done, with the encoded library only. If the new plan cannot be spliced and scheduled, or is the same plan again, the episode stops safely. This is the conventional alternative to local repair: correct and complete within the library, but free to change everything. The bank's top task reaches only the aircraft still waiting for their turnaround, so the top tasks of turnarounds already under way are added to the network explicitly. They are listed first, in the order in which they finish under the current schedule, because the planner refines left to right and an aircraft still on a stand must be planned to leave before the next one blocks in; and a unit is released early only if the task it serves is finished (stairs still needed to end boarding stay attached). The baseline took four corrections, each found from the campaign's own rows: the first version dropped the aircraft whose turnaround had begun and reported their episodes as completed (found when an MEL defect, T5, "completed" under replanning); the second planned them in name order and so failed at an occupied stand even where the encoded library sufficed; the third released stairs still needed to end boarding, and the fourth abandoned work under way that the library cannot resume. After each correction the replanning arm was rerun from scratch; no other arm uses this code. Since then every episode also records how many outbound aircraft actually pushed back, and an episode counts as completed only if all of them did.

**No validation.** The ablation keeps rungs 1-4, which are the system's own reasoning and keep their checks, and replaces the validator only for the proposer's output by a gate that checks the format, the task, that the actions exist and that their arguments have the right types (checks 1-3 and the typing part of check 4). The first proposal that passes is spliced into the plan as it is, and the lookahead checks only the physical preconditions of the plan's steps. The full validator still judges every such proposal in the background (the *shadow verdict*), without acting on it, so the campaign can say what validation would have rejected. A rule-breaking step that reaches execution is refused by the simulator at dispatch and recorded as a repair-step failure, so the comparison measures, without letting the simulated airport break its rules, how often an unvalidated system would have tried to.

**Throughput and punctuality.** Completion is binary and hides how much of a bank was saved. Every episode therefore also records how many of the bank's outbound aircraft actually pushed back (a stopped episode counts those that left before the stop, the rest being handed back to human control), the off-block delay against the TOBT and the share of departures more than 15 minutes late. Throughput is compared per episode with the Wilcoxon signed-rank test; delays only on episodes both arms complete, since an aircraft that never left has no delay.

**Plan stability (H3).** After every repair the controller records the *churn*: the number of not-yet-started actions that changed, counted as a multiset difference between the remaining plan before and after the splice (an action removed or added counts once), and the size of the remaining plan. H3 compares the churn of the first repair that changes the plan's structure (a method gap filled, an encoded alternative, a full replan; not a reschedule or a deadline waiver, which the two arms share) under v3 and under full replanning, paired by episode, when both made it for the same aircraft at the same kind of trigger.

**Search at the LLM's budget (H5).** The live LLM runs (Section 4.5) needed 1.8-2.5 s per call, four calls per level. The H5 arm puts a search over the whole action library on the last rung, with 2.5 s and 50,000 nodes per call and the same four calls per level, so it gets at least the LLM's time. No LLM is run in M8: the key's daily token limit does not allow several hundred more episodes. H5 is answered by comparing this arm with the RL-1 last rung on the same episodes and, unpaired, with the LLM runs on seeds 0-4.

**Other ways of scheduling (throughput).** The system schedules every plan with CP-SAT, which chooses each unit and the order of the work to minimise delay against the target off-block times (Section 3.5). Two simpler schedulers read the same model and take CP-SAT's place everywhere, in the engine, the repair loop and the validator's deadline check, so that only the scheduling differs. *First come, first served* builds the schedule in time order, as a ramp desk without a planning tool dispatches: the step that can start earliest goes next, and a request for a unit takes the free compatible unit that can reach the aircraft first. *The planner's units, as early as possible* keeps every unit the HTN planner (or the last repair) bound and dispatches the work in time order; it isolates what CP-SAT's choice of units adds. Both have the look-ahead any dispatcher needs, without which they deadlock at once: an exclusion window whose end depends on the other (boarding after fuelling) waits for it, and two units of one kind that an aircraft must hold together (two catering trucks) are granted together or not at all. Neither looks at targets or deadlines. The complete CPU system ran under each scheduler on the undisturbed banks (T0) and on T1-T10, seeds 20-39. The CP-SAT arm reruns M8's complete system with the throughput metrics added; its traces are compared with M8's as a check of determinism.

**Other planners.** The HTN planner and the repair ladder were also compared with the standard alternative to hierarchical planning, classical state-space search, on the same problems. Three baselines were written for this study (`nshtn.baselines.statespace`): A* [@hart1968astar] and greedy best-first search (GBFS) with the goal-count heuristic, and GBFS with the additive heuristic h_add of HSP [@bonet2001hsp], computed on the delete relaxation, grounded once and evaluated per state by Knuth's generalisation of Dijkstra's algorithm [@knuth1977], with lazy evaluation as in Fast Downward [@helmert2006fd]. They search over every action schema of the domain, with the same successor generator and the same non-temporal rule guards as the repair search, but with no methods, no relevance pruning, no focus on the gap's aircraft and no symmetry between units. Two tests use them. *Planning a bank from scratch*: banks of 1, 2, 4 and 15 tails (seeds 0-4) are planned by the HTN planner; each baseline gets the same start state and, as its goal, every task goal the HTN plan achieves and keeps (every aircraft serviced, loaded and departed, or parked), with every pending stand, crew, TSAT and turnaround dealt with and every unit released, and five minutes per bank. *Repairing a gap*: at each of the 48 gaps of the RL-1 test seeds (Section 3.12), live, the ladder's bounded search and RL-1 and each baseline try to reach the gap task's goal in at most four actions, and every solution offered is judged by the full validator (up to five per proposer); the baselines get 30 s per gap, three times the bounded search's limit. HTN planners such as SHOP2 [@nau2003shop2] or PANDA were not run: they would need the domain rewritten in their languages, and they plan from the same kind of methods as the planner here.

**Seeds and pairing.** The campaign uses seeds 20-39, which were never used for recording, memory, learned methods or RL training (seeds 5-19) or for the earlier tests (seeds 0-4): 200 episodes per arm (T1-T10 × 20 seeds), plus T0 on seeds 20-49. Every comparison is paired by (family, seed). The proposer-only arms differ from v3 symbolic only after a ladder level has run out of rungs. Where v3 symbolic never ran out, the proposer is never called and the episode is the same, so those episodes are copied from v3 symbolic and marked as copies. Five copies per arm were run anyway to check this (Section 4.10).

**Statistics.** Completion rates are reported with Wilson 95% score intervals [@wilson1927]. Paired differences in completion use the exact McNemar test (a two-sided binomial test on the discordant pairs) [@mcnemar1947] with the paired risk difference and its Wald interval; the p-values of the planned comparisons are adjusted together with Holm's step-down method [@holm1979]. Churn is compared with the Wilcoxon signed-rank test [@wilcoxon1945] (exact up to 30 non-zero pairs, normal approximation with tie and continuity corrections beyond), with the rank-biserial correlation as effect size. The statistics are implemented in plain Python in `nshtn.analysis.stats` and unit-tested against known values.

## Unseen Families (v3.2)

RL-1 was evaluated in Section 4.9 on held-out *instances* of families it had been trained on. Version 3.2 asks whether it repairs a *family* it has never seen. For each of the eight families with method gaps, a policy is trained by SFT on the recorded gaps of the other seven only (seeds 5-19, the same settings as the SFT policy), and evaluated on the live gaps of the held-out family on the test seeds 0-4, next to the SFT policy trained on all families and the untrained policy, at the same gaps and with the same random draws. Each policy proposes its greedy repair and then up to seven distinct samples, all judged by the full validator. Because no feature of the policy names an object, a family's repair can only be found if its actions and argument roles were seen in other families.

## A Second Domain (v4)

H8 needs more than one domain. The laboratory of the end-term report has not been rebuilt on the new core (it is the largest remaining item of the plan, Section 5.3). Version 4 instead takes the warehouse of the M1 core tests (Domain B: robots fetch the order lines of three or four orders from eight shelves to two packing stations, where orders are packed, verified and dispatched) and asks whether the repair core transfers to it unchanged. The domain gains floor workers, an overflow bin that robots cannot reach, shipping labels, a method that resumes a line whose item is already on a robot, four repair-only actions (carrying an item by hand, reprinting a label, resetting a robot, and a tempting shortcut that ships an order without a label, forbidden for customer orders by a new rule W7), and four families:

- **W1 mis-shelved item**: an item of a line not yet started is found in the bin (method gap);
- **W2 damaged label**: an order's label is unreadable after verification (method gap; the one-step shortcut breaks W7);
- **W3 robot fleet fault**: every robot faults at once (a method gap at every remaining line);
- **W4 station fault**: a packing station that later steps use goes down (the other station is an encoded alternative).

The ladder, the validator (checks 1-8 and 10; the warehouse has no deadlines and no procedure corpus), the search, the reference proposer and the fault injector are the core's, with no change. The warehouse loop is simpler than the apron's: execution is deterministic, the disruption happens at one moment, and the lookahead finds every gap at once (the planner with assumed gaps), repairing them one after another. Check 10 replans the whole remaining problem with the repair pinned and admits the repair only if it leaves no new gap. Five arms run on seeds 20-49: static, full replanning, v3 without a proposer, v3 with the reference proposer, and no validation, where the first sequence that reaches the goal on preconditions alone (guards removed) is executed and the full validator's shadow verdict recorded.

## Experimental Protocol

Instances are seeded banks. Seeds 5-19 are the **training** seeds: every recorded case, every learned method and every training step of RL-1 comes from them. Seeds 0-4 are the **test** seeds, on which all comparisons of RAG and RL are made; seeds 20 and up are the **campaign** seeds of M8 and v4, used for nothing else; the M4 gate uses all 20 seeds with the reference oracle, which has nothing to learn. {tab:experiments} lists the experiments of Chapter 4.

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
| M8 campaign (v3.1) | 20-39 (T0: 20-49) | T1-T10 | none, RL-1, search at the LLM's budget, oracle; static, full replanning and no-validation baselines | paired completion, plan churn, shadow verdicts (H1-H5) |
| Unseen families (v3.2) | train 5-19, test 0-4 | T1, T3-T7, T9, T10 | SFT without the tested family | RL-1 on families it has not seen (H7) |
| Warehouse (v4) | 20-49 | W1-W4 | none, reference; static, full replanning, no validation | the repair core on a second domain (H8, H2) |

The measures are the episode outcome (completed, stopped safely, no matching aircraft, error), the rung that admitted each repair, the share of gaps that reach the last rung, the number of proposals and validations per gap, LLM calls, tokens and latency, and, for the traps, the check that rejected them.

# Results and Discussion

## Overview

The results come in the order the system was built. Section 4.2 summarises the earlier versions. Sections 4.3 and 4.4 establish the apron as a benchmark: the undisturbed bank and the ten disruption families under the exhaustive reference oracle. Section 4.5 puts a real LLM on the last rung. Sections 4.6-4.9 measure what retrieval, learned methods and the RL-1 policy add. Section 4.10 reports the paired campaign of v3.1 against the conventional alternatives, with confidence intervals and tests. Section 4.11 compares CP-SAT with simpler ways of scheduling the same banks, and Section 4.12 compares the HTN planner and the repair ladder with classical state-space planners; 4.13 tests RL-1 on unseen families and 4.14 runs the core on a second domain. Section 4.15 reports cost, 4.16 assesses the hypotheses and 4.17 compares the system with the closest pipelines. All episode counts are exact. Sections 4.3-4.9 use 5 or 20 instances per family, where differences of one or two episodes in a family are within instance-to-instance variation and are not interpreted; Section 4.10 tests its differences statistically.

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

**The gate as written is not met** ({fig:gate_outcomes}). 125 of 200 episodes completed; 72 stopped safely with a reason; 3 instances had no aircraft matching the family's target, and no episode finished by accepting an unsafe repair. **Correction.** The first version of this report gave 67 safe stops, 8 instances without a target and no crash. During the M8 campaign it was found that five of those eight (T1, T2 and T9 on seed 5; T6 and T7 on seed 9) had in fact crashed in the scheduler, on a repaired plan with a precedence edge that ran against step order, and that the runner had filed the crash under "no target". The scheduler now orders steps topologically and stops the episode safely if the edges form a cycle; rerun, all five stopped safely (four with no admissible repair at the target's task, one on the cycle). The figures and numbers here use the corrected results; the repair counts below are those of the original run. {fig:gate_grid} shows where the stops are. Three seeds (12, 15 and 17) stop in every family, and a separate run showed that they also stop with no disruption at all: two at a remote-stand pushback that stays outside its timing window after rescheduling, one on a stand conflict that exhausts the repair limit. These 30 stops belong to the bank generator, not to repair. Without them and the 3 instances without a target, **125 of 167 episodes complete (75%)**.

!fig gate_grid | Outcome of every gate episode by family and seed. The three marked seeds fail in every family and also without any disruption.

{fig:gate_stops} gives the reasons for the 72 stops. Most (40) are timing rules that rescheduling cannot restore after the disruption's delay; 19 of them are on the three bad seeds. Nine are at a *later* aircraft's block-in: after the disruption, the earlier aircraft holds a vehicle that the later one needs, and replanning one aircraft at a time cannot release it, a limitation of the per-visit repair scope. Thirteen are on the target's own task, nine reach the repair limit (all on the bad seeds) and one is the precedence cycle.

!fig gate_stops | Why the 72 stopped episodes stopped, separating the three seeds that fail undisturbed.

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

## The Paired Campaign (M8)

The campaign ran every arm of {tab:arms} on the same 200 disrupted episodes (T1-T10, 20 seeds each, seeds 20-39), with the undisturbed bank (T0) on the same seeds as a reference: 16 of its 20 banks can be flown, so some episodes fail for reasons no repair can remove. {tab:m8arms} gives every arm's completion and throughput, {fig:m8_arms} the completion rates with their intervals and {fig:m8_family} the outcome per family; {tab:m8tests} tests the planned comparisons.

!fig m8_arms | M8: share of the 200 paired episodes each arm completed (every outbound aircraft pushed back), with Wilson 95% intervals.

!table m8arms | M8: outcome of each arm on the same paired episodes (T1-T10, seeds 20-39). Completed: every outbound aircraft pushed back; Wilson 95% interval. Flyable: seeds whose undisturbed bank (T0) completes.
| Arm | Completed (95% CI) | On flyable seeds | Departed / scheduled | Proposer calls | Median wall time |
|---|---|---|---|---|---|
| Static HTN (no recovery) | 17/200 (8%), 5-13 | 17/160 (11%) | 391/2310 (17%) | 0 | 47 s |
| Full replanning | 31/200 (16%), 11-21 | 31/160 (19%) | 571/2310 (25%) | 0 | 64 s |
| v3 symbolic (no proposer) | 88/200 (44%), 37-51 | 86/160 (54%) | 1368/2310 (59%) | 0 | 93 s |
| RL-1 without validation | 83/200 (42%), 35-48 | 82/160 (51%) | 1353/2310 (59%) | 645 | 105 s |
| v3 + RL-1 | 109/200 (54%), 48-61 | 106/160 (66%) | 1713/2310 (74%) | 298 | 122 s |
| v3 + search at the LLM's budget | 88/200 (44%), 37-51 | 86/160 (54%) | 1368/2310 (59%) | 285 | 114 s |
| v3 + learned methods + RL-1 | 108/200 (54%), 47-61 | 105/160 (66%) | 1712/2310 (74%) | 262 | 100 s |
| v3 + reference oracle | 109/200 (54%), 48-61 | 106/160 (66%) | 1717/2310 (74%) | 183 | 310 s |
| T0, no disruption (reference) | 16/20 banks | - | 215/231 (93%) | - | - |

!fig m8_family | M8: episodes completed per family and arm (20 seeds per family).

!table m8tests | M8: planned paired comparisons of completion (exact McNemar; Holm over the nine).
| Question | A vs B | Only A | Only B | A - B (95% CI) | p | p (Holm) |
|---|---|---|---|---|---|---|
| H1: local repair vs no recovery | v3 symbolic (no proposer) vs Static HTN (no recovery) | 71 | 0 | +35.5 pp (+28.9, +42.1) | 8.5 × 10⁻²² | 7.6 × 10⁻²¹ |
| H1: local repair vs full replanning | v3 symbolic (no proposer) vs Full replanning | 63 | 6 | +28.5 pp (+21.4, +35.6) | 4.5 × 10⁻¹³ | 3.6 × 10⁻¹² |
| baseline: replanning vs no recovery | Full replanning vs Static HTN (no recovery) | 14 | 0 | +7.0 pp (+3.5, +10.5) | 0.00012 | 0.00037 |
| last rung: RL-1 policy vs none | v3 + RL-1 vs v3 symbolic (no proposer) | 21 | 0 | +10.5 pp (+6.3, +14.7) | 9.5 × 10⁻⁷ | 5.7 × 10⁻⁶ |
| H4: learned methods at rung 2 | v3 + learned methods + RL-1 vs v3 + RL-1 | 0 | 1 | -0.5 pp (-1.5, +0.5) | 1 | 1 |
| complete CPU system vs symbolic v3 | v3 + learned methods + RL-1 vs v3 symbolic (no proposer) | 21 | 1 | +10.0 pp (+5.6, +14.4) | 1.1 × 10⁻⁵ | 4.4 × 10⁻⁵ |
| H2: validation vs none (same proposer) | v3 + RL-1 vs RL-1 without validation | 26 | 0 | +13.0 pp (+8.3, +17.7) | 3.0 × 10⁻⁸ | 2.1 × 10⁻⁷ |
| H5: library search at the LLM's budget vs RL-1 | v3 + search at the LLM's budget vs v3 + RL-1 | 0 | 21 | -10.5 pp (-14.7, -6.3) | 9.5 × 10⁻⁷ | 5.7 × 10⁻⁶ |
| headroom: oracle vs complete CPU system | v3 + reference oracle vs v3 + learned methods + RL-1 | 1 | 0 | +0.5 pp (-0.5, +1.5) | 1 | 1 |

**H1: local repair against doing nothing and against replanning everything.** Without recovery (static execution) 17 of 200 (8%, 95% CI 5-13) episodes complete, 14 of them T8, whose disruption the schedule absorbs. v3 with symbolic rungs only completes 88 of 200 (44%, 95% CI 37-51): +35.5 points, 95% CI +28.9 to +42.1; discordant episodes 71 to 0; exact McNemar p = 8.5 × 10⁻²², Holm-adjusted 7.6 × 10⁻²¹. Full replanning completes 31 of 200 (16%, 95% CI 11-21); v3 is ahead of it by +28.5 points, 95% CI +21.4 to +35.6; discordant episodes 63 to 6; exact McNemar p = 4.5 × 10⁻¹³, Holm-adjusted 3.6 × 10⁻¹². Replanning with the encoded library cannot fill a method gap, so it stops in every family whose repair needs bounded search or a proposer; in 92 of its 169 stops the planner spent the same 50,000-node budget as the initial plan looking for a refinement the library does not have. Where the library suffices, it can do better than local repair: on T2 (a failed ground power unit) it completes 14 of 20 against 9 for v3. The rows show why: in 6 of v3's 11 T2 stops the aircraft whose ground power failed was repaired (switched to its auxiliary power unit), but a later aircraft then could not block in, and every local repair for it was rejected at check 8, its deadlines. Repairing one aircraft at a time cannot move the work of the others; replanning the whole bank can. That is the case for adding full replanning as a last symbolic rung (v3.3 in the roadmap).

**Throughput.** Completion hides how much of a bank was saved, so {tab:m8throughput} and {fig:m8_throughput} count the aircraft that actually pushed back. Static execution gets 17% of the scheduled departures out, full replanning 25%, v3 symbolic 59% and the complete CPU system 74%, against 93% in the undisturbed banks. Local repair departs +4.9 aircraft per bank (Wilcoxon p = 4.7 × 10⁻¹⁹) more than static execution and +4.0 aircraft per bank (Wilcoxon p = 5.8 × 10⁻¹⁴) more than full replanning. Where both arms of a comparison complete, the median off-block delay does not differ: the gain is in how many aircraft leave, not in how late.

!fig m8_throughput | M8: scheduled departures that pushed back under each arm (a stopped bank counts those that left before the stop), with the undisturbed bank for reference.

!table m8throughput | M8: throughput (aircraft departed per bank, paired Wilcoxon) and delay where both arms complete.
| Comparison | A vs B | Mean difference per bank | A more / A fewer | p | Banks both complete | Median delay difference |
|---|---|---|---|---|---|---|
| local repair vs no recovery | v3 symbolic (no proposer) vs Static HTN (no recovery) | +4.88 | 105 / 0 | 4.7 × 10⁻¹⁹ | 17 | +0.0 min |
| local repair vs full replanning | v3 symbolic (no proposer) vs Full replanning | +3.98 | 94 / 6 | 5.8 × 10⁻¹⁴ | 25 | +0.0 min |
| complete CPU system vs symbolic v3 | v3 + learned methods + RL-1 vs v3 symbolic (no proposer) | +1.72 | 35 / 1 | 1.8 × 10⁻⁷ | 87 | +0.0 min |
| validation vs none (same proposer) | v3 + RL-1 vs RL-1 without validation | +1.80 | 46 / 11 | 1.5 × 10⁻⁷ | 83 | +0.0 min |

**H2: validation.** The ablation runs RL-1's first proposal without the validator, behind the format gate only. It completes 83 of 200 (42%, 95% CI 35-48), against 109 of 200 (54%, 95% CI 48-61) for the same policy with validation: +13.0 points, 95% CI +8.3 to +17.7; discordant episodes 26 to 0; exact McNemar p = 3.0 × 10⁻⁸, Holm-adjusted 2.1 × 10⁻⁷. The shadow verdicts show why ({fig:m8_h2}): of the 408 proposals executed unchecked, the validator would have rejected 342 (84%, 95% CI 80-87), most at check 6 (268: the task's goal is not reached) and the rest at checks 10, 8, 7. Executed anyway, 187 unchecked repair steps were caught by the lookahead before they ran and 37 were refused by the simulator at dispatch because they broke a rule; with validation none of this reaches execution. The episodes lost without validation are those of T5, T6 and T7 (3 against 29), where the policy's first proposal is most often wrong. Validation also gets more aircraft out: +1.8 aircraft per bank (Wilcoxon p = 1.5 × 10⁻⁷).

!fig m8_h2 | M8: what the validator would have said about RL-1's first proposals that the ablation executed unchecked.

**H3: plan stability.** In 18 episodes both v3 and full replanning made a structural repair for the same aircraft at the same kind of trigger. v3's first repair changed a median of 35 unstarted actions (7% of the remaining plan), full replanning 321 (62%): Wilcoxon signed-rank W+ = 171, W- = 0, p = 7.6 × 10⁻⁶, rank-biserial r = 1.00 ({fig:m8_churn}). Replanning the whole bank re-binds units and re-orders work of aircraft the disruption never touched; local repair leaves them alone. All 18 pairs are T2: in the other families the two arms never made a structural repair for the same aircraft at the same trigger, mostly because replanning fails at its first attempt wherever a method gap is involved. The result therefore rests on one family, though on every one of its pairs.

!fig m8_churn | M8: unstarted actions changed by the first structural repair, v3 against full replanning, in the paired episodes.

**The last rung (H4, H5).** RL-1 on the last rung adds 21 episodes to v3 symbolic (+10.5 points, 95% CI +6.3 to +14.7; discordant episodes 21 to 0; exact McNemar p = 9.5 × 10⁻⁷, Holm-adjusted 5.7 × 10⁻⁶), all of them in T5 and T6, the families whose repair needs actions search cannot reach: there it completes 21 of 40 against 0. Search over the whole library at the LLM's time budget adds nothing (88 of 200, 44%, against 88 of 200, 44% for v3 symbolic): the gaps search reaches in that time are already repaired at rung 4, and on T5 and T6, whose repairs need actions outside the gap's relevance closure, search over the whole library finds no admissible repair within the LLM's time per call. On these seeds, then, the learned policy is worth more than the LLM's time spent on search (-10.5 points, 95% CI -14.7 to -6.3; discordant episodes 0 to 21; exact McNemar p = 9.5 × 10⁻⁷, Holm-adjusted 5.7 × 10⁻⁶). The twelve learned methods at rung 2 do not change completion here (108 of 200, 54%; -0.5 points, 95% CI -1.5 to +0.5; discordant episodes 0 to 1; exact McNemar p = 1, Holm-adjusted 1), because RL-1 already repairs the gaps they cover; they replace proposer calls (262 against 298). The reference oracle, which searches the whole library with a 200,000-node budget, completes 109 episodes, 1 more than the complete CPU system (+0.5 points, 95% CI -0.5 to +1.5; discordant episodes 1 to 0; exact McNemar p = 1, Holm-adjusted 1): on these seeds the CPU system is at the oracle's level, at a third of its median time per episode.

**Copies and determinism.** The three proposer-only arms ran only where v3 symbolic reaches the proposer and copied its outcome elsewhere (121, 121 and 121 episodes). Of the 15 copied episodes run anyway as a check, 15 gave the identical trace. Eight proposer-only episodes that ran while the computer slept for three hours, or that a resume bug in the runner had run twice with different traces, were discarded and rerun at the end, as was the one replanning episode that met a fault in the scheduler's left shift (a zero-length step visited after its successor, since corrected); duplicates with identical traces kept one row. The differing duplicates had run at the same time as each other on a fully loaded machine, where the wall-clock caps can bind (Section 5.2). Rows run before the scheduler correction stand: the corrected order is identical wherever the old one was valid, and the old one otherwise crashed.

**A stricter definition of completion.** An episode counts as completed when every outbound aircraft pushed back, even if one pushed back after its off-block deadline, which rule C10 counts as a failed flight. This happens in a few completions of every arm: 6 of v3's 88, 6 of the complete CPU system's 108, 1 of 17 for static execution and 2 of 31 for full replanning. Counting those episodes as failures changes no conclusion: v3 symbolic completes 82, static execution 16 and full replanning 29 (exact McNemar p = 2.7 × 10⁻²⁰ and 1.7 × 10⁻¹², unadjusted); RL-1 completes 102 with validation and 78 without (p = 1.2 × 10⁻⁷); and the complete CPU system, RL-1 alone and the oracle each complete 102.

**What the campaign says.** On fresh seeds and against fair baselines, validated local repair saves 71 more episodes than doing nothing and 57 more than replanning everything, and gets 59% of the scheduled departures out against 17% and 25%. Validation is what makes an imperfect proposer usable: without it the same policy completes fewer episodes, and 84% of its unchecked proposals would have been rejected. The last rung matters only for the families whose repair lies outside search, and there a learned policy suffices on seen families. Full replanning is not dominated everywhere: where a disruption couples two aircraft, replanning the bank wins, which points to the hybrid of v3.3.

## Other Ways of Scheduling the Bank

Every result so far schedules the plan with CP-SAT. This section asks what the optimising scheduler adds to throughput over simpler ways of scheduling the same banks. The complete CPU system (learned methods and RL-1, as in M8) ran three times on the same 220 banks, once with each scheduler of Section 3.13: CP-SAT, first come, first served, and the planner's own units dispatched as early as possible. The plan, the repair ladder and the validator were the same in all three; only the scheduler changed. {tab:schedtp} and {fig:sched_throughput} give the throughput and {tab:schedtests} the paired tests.

!fig sched_throughput | The complete CPU system under three schedulers on the same banks (seeds 20-39): share of banks completed, share of scheduled departures that pushed back, and share that pushed back within 15 minutes of their target off-block time.

!table schedtp | Throughput of the complete CPU system under three schedulers on the same banks (seeds 20-39). Completed: every departure pushed back. Out: departures that pushed back. On time: pushed back within 15 minutes of the target off-block time. Past deadline: flights failed by the off-block deadline (C10). Scheduling time: median per bank, all schedules built (engine and validator).
| Banks | Scheduler | Completed | Out | On time | Past deadline | Scheduling time per bank |
|---|---|---|---|---|---|---|
| T0 (20) | CP-SAT (the system) | 16 (80%) | 215/231 (93%) | 123/231 (53%) | 9 | 77.3 s |
| T0 (20) | First come, first served | 7 (35%) | 167/231 (72%) | 94/231 (41%) | 25 | 2.9 s |
| T0 (20) | Planner's units, as early as possible | 5 (25%) | 110/231 (48%) | 61/231 (26%) | 26 | 2.4 s |
| T1-T10 (200) | CP-SAT (the system) | 108 (54%) | 1712/2310 (74%) | 957/2310 (41%) | 125 | 80.6 s |
| T1-T10 (200) | First come, first served | 56 (28%) | 1284/2310 (56%) | 677/2310 (29%) | 265 | 3.3 s |
| T1-T10 (200) | Planner's units, as early as possible | 21 (10%) | 603/2310 (26%) | 333/2310 (14%) | 286 | 2.3 s |

!table schedtests | The greedy schedulers against CP-SAT, paired on the same banks: completion (exact McNemar), departures per bank (Wilcoxon), and, on the banks both complete, the mean off-block delay of the bank and its last off-block (median of the paired differences, CP-SAT minus the other; Wilcoxon, unadjusted). Completion and departure p-values are Holm-adjusted over the eight tests.
| Banks | Against | Completed: only CP-SAT / only it | p | Departures per bank, CP-SAT minus it | p | Both complete | Mean delay, CP-SAT minus it | Last off-block, CP-SAT minus it |
|---|---|---|---|---|---|---|---|---|
| T0 | First come, first served | 9 / 0 | 0.0078 | +2.40 (10 more, 2 fewer) | 0.0078 | 7 | -3.3 min (p = 0.078) | -0.4 min (p = 0.58) |
| T0 | Planner's units | 11 / 0 | 0.0029 | +5.25 (14 more, 0 fewer) | 0.00049 | 5 | -2.8 min (p = 0.12) | +0.5 min (p = 0.44) |
| T1-T10 | First come, first served | 58 / 6 | 5.4 × 10⁻¹¹ | +2.14 (90 more, 22 fewer) | 1.8 × 10⁻⁹ | 50 | -2.9 min (p = 7.6 × 10⁻⁸) | -1.5 min (p = 0.014) |
| T1-T10 | Planner's units | 90 / 3 | 1.9 × 10⁻²² | +5.54 (144 more, 10 fewer) | 2.3 × 10⁻²³ | 18 | -3.8 min (p = 0.0034) | +1.6 min (p = 0.87) |

**CP-SAT gets more aircraft out.** On the disrupted banks, CP-SAT got 74% of the scheduled departures out, first come, first served 56% and the planner's units 26%; it completed 108 of 200 banks (54%, 95% CI 47-61), against 56 (28%, CI 22-35) and 21 (10%, CI 7-16). Paired on the same banks, CP-SAT departed 2.1 more aircraft per bank than first come, first served (more on 90 banks, fewer on 22; Holm-adjusted p = 1.8 × 10⁻⁹) and 5.5 more than the planner's units (p = 2.3 × 10⁻²³). The undisturbed banks give the same order: 93%, 72% and 48% of departures out, and 16, 7 and 5 of 20 banks completed (p = 0.0078 and 0.0029 for completion). Without any disruption, first come, first served loses 9 of the 16 banks that CP-SAT flies: the bank is tight enough that the order of the work decides whether it can be flown at all. The flights that did leave were also less late under CP-SAT: on the 50 disrupted banks that both CP-SAT and first come, first served completed, the mean off-block delay of a bank was 2.9 minutes lower under CP-SAT (median of the paired differences; Wilcoxon p = 7.6 × 10⁻⁸), and 41% of all scheduled departures left within 15 minutes of their target, against 29%. The last off-block of the bank moved little (1.5 minutes earlier under CP-SAT, p = 0.014): CP-SAT minimises lateness against the targets, not the length of the bank.

**Why greedy dispatch loses aircraft.** Most of the banks the greedy schedulers lose stop at a pushback that still breaks a timing rule after rescheduling (its start-up window or its off-block deadline), and they fail more than twice as many flights at the off-block deadline as CP-SAT (rule C10, an hour after the target: 265 and 286 flights against 125 on the disrupted banks). First come, first served sends a unit to the first aircraft that asks for it, and that aircraft keeps it until its work is done. In the first schedule of the undisturbed bank of seed 20, it sends a tug to an aircraft 48 minutes before that aircraft can push back, so a second aircraft, which asks later but is due to leave earlier, waits for the tug and is scheduled to leave 38 minutes late; CP-SAT, which chooses the order of each unit's aircraft to minimise lateness, has it leave 11 minutes late. Keeping the planner's units removes even the choice of the nearest free unit. With every unit fixed in advance, a greedy order can also leave two aircraft each holding a unit the other needs: 45 of the planner's disrupted banks and 4 undisturbed ones stopped on such a circular wait, which CP-SAT, choosing the units and the order together, never meets. More banks also end with no admissible repair (65 and 86, against 39): a repair is admitted only if the rest of the plan, scheduled by the same scheduler, still meets its deadlines (check 8), and a greedy schedule meets them less often.

**The price is computation.** CP-SAT spent a median 81 s per disrupted bank on scheduling, 88% of the episode's time, counting the schedules the validator builds; first come, first served spent 3.3 s and the planner's units 2.3 s. The departures of a bank span about two and a half hours of simulated time, so even CP-SAT's time is small against the operation it plans, but it is by far the largest cost of the system. The CP-SAT run is also a rerun of M8's complete system: all 200 disrupted episodes ended exactly as in M8 (108 completed), and 197 gave the identical trace. In the other three, a search or a solve under a wall-clock cap stopped at a different point on the loaded machine (Section 5.2), without changing the outcome.

The comparison has limits. Both greedy schedulers were written for this study from the same model as CP-SAT; neither looks at targets or deadlines, and a better rule (serving aircraft in order of their target off-block times, or calling a unit just before the aircraft is ready) would narrow the gap. The repair loop was also developed with CP-SAT: one first-come-first-served bank stopped because a replanned aircraft could not be spliced into the plan, which no CP-SAT run shows, so a small part of the greedy schedulers' losses may come from that interaction rather than from scheduling. What the comparison shows is that the choice of units and the order of the work decide how much of a bank gets out, and that on these banks an optimising scheduler is worth its computation.

## Other Planners

Section 4.11 changed the scheduler and kept the planner. This section changes the planner: it compares the HTN planner and the repair ladder with the standard alternative to hierarchical planning, forward state-space search over the domain's actions, on the same problems (Section 3.13). The baselines are A* and greedy best-first search (GBFS) with the goal-count heuristic, and GBFS with the additive heuristic h_add of HSP. They have every action and the same rule guards as the HTN planner, but none of its methods.

!table planfromscratch | Planning a bank from scratch: the HTN planner against classical state-space planners on the same start state and goal (seeds 0-4 per size; HTN columns: ranges over the seeds). The baselines had five minutes per bank (some overran on the loaded machine). Baselines: banks solved, and in brackets the goal literals still false in the best state expanded, of those false at the start (medians).
| Tails | Aircraft visits | HTN plan (actions) | HTN time | HTN nodes | A* (goal count) | GBFS (goal count) | GBFS (h_add) |
|---|---|---|---|---|---|---|---|
| 1 | 1-2 | 39-96 | 0.05-0.10 s | 69-152 | 0/5 (12 of 20) | 0/5 (10 of 20) | 0/5 (8 of 20) |
| 2 | 2-3 | 61-137 | 0.07-0.17 s | 103-217 | 0/5 (26 of 37) | 0/5 (20 of 37) | 0/5 (28 of 37) |
| 4 | 4-5 | 144-213 | 0.15-0.23 s | 234-331 | 0/5 (52 of 71) | 0/5 (38 of 71) | 0/5 (60 of 71) |
| 15 | 15-19 | 603-717 | 0.84-1.12 s | 947-1099 | 0/5 (169 of 239) | 0/5 (167 of 239) | 0/5 (not grounded in 8-21 min) |

**Planning a bank from scratch.** The HTN planner planned every bank, from a single aircraft (39-96 actions) to the full v0 bank of 15-19 aircraft visits (603-717 actions), in at most 1.1 s, expanding about one and a half nodes per action ({tab:planfromscratch}); every plan was checked to run from the start state under the rule guards and to reach the goal. None of the three classical planners solved any of the 20 banks in five minutes (60 runs), not even one aircraft: after five minutes, the best state A* had reached still left 12 of a single aircraft's 20 open goals unmet (median), GBFS's 10 and GBFS with h_add's 8. On the full bank, grounding the relaxed task that h_add needs took 8 to 21 minutes on its own. The reason is the branching factor. Along the HTN plan of one tail, a median of 57 to 92 actions are applicable in each state, depending on the seed (positioning any free unit, opening any door, starting any service whose preconditions hold), and about 240 on the full bank; a search without the procedure must discover the order of 39-96 actions among some 60 choices at each step. The methods give that order: the planner tries a handful of decompositions per task and almost never backtracks.

**Where search breaks down.** To see how the effort grows, the baselines were given, for one aircraft, the facts changed by the first n actions of the HTN plan, for n from 4 to 40 ({fig:planners}, left). With the goal-count heuristic, A* and GBFS solved every goal of up to 16 actions in half a second or less. At 20 actions the time jumped to a median of 79 s for A* (solved on 3 of 5 seeds) and 41 s for GBFS (5 of 5); at 24 actions A* solved 2 of 5 and GBFS 4 of 5; at 32 and 40 actions neither solved any in two minutes. GBFS with h_add started at about 12 s (the cost of grounding the relaxed task), solved 3 of 5 at 20 and at 24 actions, and none beyond. Where they found a plan it was valid and no longer than the HTN prefix. A single turnaround needs 39-96 actions, which the HTN planner plans in under 0.09 s: between 16 and 32 actions the time of the classical planners rose from under half a second to beyond the two-minute limit, while the HTN planner's effort grows with the length of the plan (about one and a half nodes per action, from one tail to fifteen).

!fig planners | The HTN planner and the repair ladder against classical state-space planners. Left: one aircraft; the goal is the set of facts changed by the first n actions of the HTN plan; median time over 5 seeds, unsolved runs counted at the 120 s limit (hollow markers: not solved on every seed). Right: the 48 gaps of the RL-1 test seeds, repaired with the full validator's admission.

!table repairplanners | Repairing the 48 gaps of the RL-1 test seeds (0-4), live: gaps where a proposer offered a repair the full validator admitted, with Wilson 95% intervals; the classical planners searched every action schema for at most 30 s and four actions. Against bounded search: gaps repaired by this proposer only / by bounded search only, and the exact McNemar p.
| Proposer | Gaps repaired | 95% CI | T5 and T6 (10 gaps) | Median time per gap | Median nodes expanded | Against bounded search |
|---|---|---|---|---|---|---|
| Bounded search (ours, rung 4) | 36 (75%) | 61-85 | 0 | 3.8 s | 3 | - |
| RL-1 policy (ours, rung 5) | 45 (94%) | 83-98 | 10 | 2.4 s | - | 10 / 1 (p = 0.012) |
| A* (goal count) | 9 (19%) | 10-32 | 0 | 30.1 s | 86 | 0 / 27 (p = 1.5 × 10⁻⁸) |
| GBFS (goal count) | 9 (19%) | 10-32 | 0 | 30.1 s | 87 | 0 / 27 (p = 1.5 × 10⁻⁸) |
| GBFS (h_add) | 0 (0%) | 0-7 | 0 | 32.1 s | 0 | 0 / 36 (p = 2.9 × 10⁻¹¹) |

**Repairing a gap.** At the 48 gaps where every encoded method fails, the ladder's own proposers repaired almost all of them: RL-1 45 (94%) and bounded search 36 (75%), 46 between them ({tab:repairplanners}; RL-1 admitted 46 in Section 4.9, and one gap in 48 is within the variation of its random samples). A* and GBFS with the goal-count heuristic repaired 9 each (19%), all of them gaps of T4 (a belt loader jams) and T7 (the crew would exceed its duty limit), and GBFS with h_add none: on the state of a whole bank it could not ground its relaxed task within the 30 s. Against bounded search, A* repaired no gap that search did not, and missed 27 that it did (exact McNemar p = 1.5 × 10⁻⁸). The difference is focus. Bounded search looks only at actions that can matter for the gap (the relevance closure), at the aircraft involved, and at one unit of each interchangeable kind, so it needed a median of 3 node expansions; A* and GBFS search every action of every aircraft of the bank, and in the median gap expanded 86 nodes in their 30 s without reaching the goal. Neither the classical planners nor bounded search repaired a T5 or T6 gap. At the five T5 gaps none of them found any sequence: a rule (C6, the MEL dispatch restrictions) blocks the goal, and the repair is a procedure (maintenance, deferral and technical release). At the five T6 gaps A* and GBFS did reach the gap task's goal, four or five ways each, but every one of those repairs broke the rest of the plan (check 10), as did bounded search's at the same gaps: a planner that sees only the gap task's goal cannot tell, and only the validator stopped them. RL-1, which learned the MEL procedure and the tail swap from admitted repairs, repaired all ten.

**What the comparison shows, and its limits.** The HTN methods are what make the bank plannable at all: they encode the procedure that classical search has to rediscover, and on this domain it cannot do so beyond about 20 actions in minutes. At a gap, where no method applies, search is useful only when it is focused on the gap, and the validator decides which of its answers are acceptable. The baselines are this study's own Python implementations, like the HTN planner. A mature classical planner such as Fast Downward, written in C++ with stronger heuristics (h_FF, landmarks) and preferred operators, would go further than these; but it would need the domain in PDDL, where the rule guards C1-C10 and the timing would have to be re-encoded, and the comparison would then no longer be on the same model. Other HTN planners, such as SHOP2, would plan from the same kind of knowledge, so the comparison here is of planning with methods against planning without them, not of one HTN algorithm against another.

## Unseen Families (v3.2)

Each of the eight families with method gaps was held out in turn: RL-1 was trained by SFT on the training seeds' gaps of the other seven families (98 to 108 expert trajectories, step accuracy 92-95%), then tested on the held-out family's 48 gaps of the test seeds, beside the all-family SFT policy of Section 4.9, the untrained policy and bounded search ({fig:lofo}, {tab:lofo}). Every policy draws up to eight proposals, each validated.

!fig lofo | Held-out gaps repaired per family when the family was seen in training (blue) and when it was left out (orange), against bounded search and the untrained policy.

!table lofo | Leave one family out: gaps of the test seeds repaired at the first proposal and within eight.
| Family | Gaps | Seen in training: first / within 8 | Left out: first / within 8 | Bounded search | Untrained: within 8 |
|---|---|---|---|---|---|
| T1 | 7 | 6 / 6 | 3 / 7 | 7 | 2 |
| T3 | 5 | 4 / 4 | 0 / 3 | 4 | 0 |
| T4 | 5 | 5 / 5 | 5 / 5 | 5 | 5 |
| T5 | 5 | 5 / 5 | 0 / 0 | 0 | 0 |
| T6 | 5 | 5 / 5 | 0 / 0 | 0 | 0 |
| T7 | 4 | 4 / 4 | 4 / 4 | 4 | 2 |
| T9 | 12 | 9 / 11 | 8 / 11 | 11 | 2 |
| T10 | 5 | 5 / 5 | 2 / 3 | 5 | 0 |
| **All** | **48** | **43 / 45** | **22 / 33** | **36** | **11** |

**Seeing the family matters.** Left out, the policy repaired 33 of 48 gaps within eight proposals, against 45 when its family was in training (a paired difference of 25 points, 95% CI 11.5-38.5, exact McNemar p = 0.0018); its first proposal was admitted at 22 gaps instead of 43. It is still far better than the untrained policy (11 of 48, p = 4.8 × 10⁻⁷), so it has learned something about repairs in general: which roles an action must fill, that a unit must be free, that an unknown action is never admitted.

**What it cannot do is invent a kind of repair it has never seen.** The loss is concentrated where a family's repair uses actions no other family uses. T5's MEL procedure and deferral and T6's tail swap are repaired at every gap when seen and at none when left out (0 of 10); bounded search also repairs none, because a rule rather than a precondition blocks the goal (Section 4.6). On families whose repairs reuse other families' actions (stairs at a contact stand in T1 and T9, the second belt loader in T4, the standby crew in T7), the unseen policy is as good as the seen one. Overall the unseen policy is close to bounded search (33 against 36 of 48; p = 0.25), but much cheaper per proposal.

This is the limit H7 predicted, and it is the argument for the ladder's order: what has been seen is served by learned methods (Section 4.7) and by RL-1; what has not been seen and is not within search's reach is exactly where the LLM, with its general knowledge, is the last resort. It also bounds the claim of Section 4.9: RL-1's 43 of 50 there are for families it was trained on.

## The Second Domain (v4)

The four warehouse families ran on 30 seeds each (20-49) under five arms ({fig:v4_warehouse}, {tab:v4}). Every disruption touched the rest of the plan; the plans had 29 to 62 steps.

!fig v4_warehouse | The warehouse families W1-W4 (30 seeds each): episodes completed under each arm.

!table v4 | The warehouse families: what v3 repaired, and the outcome of each arm (episodes completed of 30).
| Family | Gaps repaired by v3 | Typical admitted repair | Static | Full replanning | v3 | v3 + reference | No validation |
|---|---|---|---|---|---|---|---|
| W1 mis-shelved item | 30 | reserve the item, carry it by hand | 0 | 0 | 30 | 30 | 30 |
| W2 damaged label | 30 | reprint the label, dispatch | 0 | 0 | 30 | 30 | 0 (30 shipped unlabelled) |
| W3 robot fleet fault | 115 (1-7 per episode) | reserve and carry each line by hand; in 5 episodes, reset the robot and drive on | 0 | 0 | 30 | 30 | 30 |
| W4 station fault | - (encoded alternative) | the other station | 0 | 30 | 30 | 30 | 30 |

**The repair core transferred unchanged.** v3 completed all 120 disrupted episodes (Wilson 95% interval 97-100%). It repaired 175 method gaps by bounded search and handled W4 with the planner's encoded alternative; the reference proposer was never called, so v3 with and without it are identical here. Full replanning, which has only the encoded library, completed W4 and nothing else (30 of 120; exact McNemar against v3, p = 1.6 × 10⁻²⁷): W1-W3 are method gaps by construction. Static execution completed none.

**Validation matters where a shortcut exists.** In W2, the shortest sequence that reaches the goal on preconditions alone is to ship the order unlabelled. Executed without validation, it broke rule W7 in all 30 episodes; the full validator would have rejected it at check 5. In v3 the shortcut never even reached the validator, because the bounded search applies the rules when it expands actions; the admitted repair reprints the label first. In W1 and W3 the unvalidated first sequence was also the admissible one (175 of 175 shadow verdicts admitted), so the ablation costs nothing there: validation is insurance against the cases where the cheapest move is a wrong one.

**Check 10 rewards repairs that help the rest of the plan.** In five W3 episodes the first gap was a robot already carrying an item when the fleet faulted. The admitted repair was to reset that robot and drive it on to the station, two actions; replanning the rest with the robot back in service then left no other gap, so one repair replaced the four to six hand carries of the other W3 episodes.

**The fault injector never passed.** From each admitted repair the injector built its corrupted variants (bad format, too long, wrong task, unknown action, bad argument, not executable, incomplete, undoing a packed order): 2,766 proposals, none admitted, each rejected at exactly the check it targets. The deadline mistake has no counterpart in a domain without deadlines.

What v4 does not show is H8 itself: no memory or learned method was carried from the apron to the warehouse. It shows that the machinery H8 needs, the planner, ladder, search and validator, runs on a second domain with no change.

## Cost and Runtime

{tab:cost} collects the cost of each part, measured on the machine used for the project (a 6-core, 12-thread Ryzen 5 5600H laptop with 15 GB of memory and no discrete GPU).

!table cost | Measured cost of the parts of the system.
| Part | Cost |
|---|---|
| Planning a bank (planner only) | 0.36 s, 901 refinement nodes |
| CP-SAT schedule or reschedule | median 0.78 s, 95th percentile 18.9 s |
| Scheduling a whole disrupted bank (all schedules, engine and validator; 12 workers) | CP-SAT median 81 s (88% of the episode's time); first come, first served 3.3 s; the planner's units 2.3 s |
| Undisturbed episode (simulated morning bank) | median 87 s, maximum 508 s |
| Gate episode with the reference oracle | median 79 s, maximum 52 min |
| Classical planners on the same model (Section 4.12) | no bank, not even one aircraft, planned in 5 minutes; h_add's relaxed task took 8-21 minutes to ground on the full bank |
| Bounded search (rung 4) | budget 5,000 nodes or 10 s; median 3.3 s per gap, maximum 24.5 s (including the validation of its solutions) |
| One LLM call | 3,500-4,300 prompt tokens (about 800 more with retrieval); 1.8-2.5 s, plus waits for the per-minute limit |
| One RL-1 proposal (a rollout of the policy, without validation) | median 0.11 s, maximum 0.16 s |
| Validating one proposal (checks 1-10, including a CP-SAT schedule and a replan) | median about 1.5 s, 90th percentile 6.6 s |
| Recording run (150 episodes with the oracle, 7 workers) | about 1.7 hours |
| One GRPO epoch (56 episodes, about 490 rollouts, each validated) | 25 minutes |
| Leave one family out (8 SFT trainings, then 48 gaps × 4 policies, each proposal validated; 2 workers) | about 55 minutes |
| v4 warehouse (600 episodes, 5 arms) | 5 minutes of episode time in total; median 0.04 s, maximum 4.4 s per episode |
| M8 campaign (200 paired episodes × 8 arms, with the T0 reference; 10-12 workers) | about 90 episode-hours in total; median 47-122 s per episode (oracle 310 s), maximum 50 minutes |

## Status of the Hypotheses

{tab:hypstatus} states, for each hypothesis, what this report's evidence supports. The paired campaign of Section 4.10 (M8) tests H1-H5 with confidence intervals and corrected p-values; H6-H8 rest on the retrieval, reinforcement-learning, leave-one-family-out and warehouse experiments, and H9 is open.

!table hypstatus | Status of the hypotheses at the end of this phase.
| ID | Evidence in this report | Status |
|---|---|---|
| H1 | M8, 200 paired episodes: symbolic v3 completes 88, static execution 17, full replanning 31 (Holm p = 7.6 × 10⁻²¹, 3.6 × 10⁻¹²); departures out 59% against 17% and 25%. Replanning is better on T2 (14 against 9 of 20), where two aircraft conflict. | supported, except where two aircraft conflict |
| H2 | No admitted repair broke a rule in any run. M8: the same RL-1 policy completes 109 with validation and 83 without (Holm p = 2.1 × 10⁻⁷); 342 of 408 unchecked proposals (84%) would have been rejected; 37 unchecked steps broke a rule at dispatch. | supported |
| H3 | M8: first structural repair, 18 paired episodes: median 35 unstarted actions changed by v3 against 321 by full replanning (7% against 62% of the remaining plan; Wilcoxon p = 7.6 × 10⁻⁶). All 18 pairs are T2, the one family where both arms make a structural repair for the same aircraft. | supported (one family) |
| H4 | Learned methods completed 43 of 50 held-out episodes with no proposer call (search only: 33). In M8, with RL-1 on the last rung, they cut proposer calls from 298 to 262 with completion unchanged (108 against 109, Holm p = 1). | supported |
| H5 | The LLM was reached at 12 of 50 gaps (24%) in the live run. The LLM itself was not in the M8 campaign (token quota); in its place RL-1 completed 21 more episodes than search over the whole library at the LLM's time per call (109 against 88, Holm p = 5.7 × 10⁻⁶), which added nothing to symbolic v3 (88). | first part supported; second supported with RL-1 in the LLM's place |
| H6 | The closure misses every T5 and T6 repair (rule-blocked), but the 20 actions shown always contain the repair; memory hit@2 is 97%. | mixed: menu complete, closure not |
| H7 | The RL-1 policy (CPU, no LLM) was trained on the validator's verdicts on training seeds. Its first proposal is admitted at 43 of 48 held-out gaps; on the last rung it completed 43 of 50 held-out episodes, against 38 for the zero-shot live LLMs and 43 for the oracle. With the tested family left out of training (Section 4.13) it repairs 33 of 48 gaps (45 when seen; p = 0.0018), about as many as bounded search (36), and none of the T5 and T6 gaps, whose repairs use actions no other family uses. | supported on seen families; on unseen families no better than search |
| H8 | v4 runs the unchanged core on a second domain (warehouse W1-W4): 120 of 120 disrupted episodes completed, no unsafe repair admitted (Section 4.14). No memory or learned method has yet been carried between domains, and the third domain (the laboratory) is not rebuilt. | machinery shown to transfer; H8 itself open |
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

Over four versions the project went from reproducing HTN mechanics on a chemistry prototype to a pipeline in which an LLM is a certified last resort for repairing a plan during execution, on a realistic, calibrated airport domain. The final phase built that pipeline for real, as a new core with every operational number in configuration. A partial-order HTN planner, a CP-SAT scheduler with A-CDM and a simulator that separates truth from belief run the morning bank. A monitor, a recovery ladder and a ten-check validator decide what may enter the plan. Retrieval, a compiler of learned methods and a reinforcement-learning policy try to make the LLM unnecessary. Three increments then tested the result: a paired campaign against static execution, full replanning and an unvalidated ablation on fresh seeds (v3.1), the learned policy on families it never saw (v3.2), and the unchanged core on a second domain (v4).

The main findings are:

1. **The validator holds.** Across the gate, the live LLM runs and the retrieval and RL experiments, no admitted repair broke a rule or undid completed work, every trap whose premise holds in the model was rejected, and every wrong LLM answer was rejected with a reason. When nothing was admissible, the episode stopped safely.
2. **The LLM is rarely needed.** Only about a quarter of the method gaps got past the planner, rescheduling and bounded search to the LLM; bounded search made 127 of the 167 repairs of the gate.
3. **The larger open model is a good last resort; the smaller one is not, without help.** gpt-oss-120b found the correct defect procedure every time it was asked, after one rejection where it first tried a forbidden shortcut; gpt-oss-20b never found the tail swap in 40 calls.
4. **Retrieval turns a decent model into a reliable one on these gaps.** With the memory of past repairs and the procedures in the prompt, qwen3.8-27b repaired all ten T5 and T6 gaps of the test seeds at the first call, against 7 of 10 in 19 calls without.
5. **Learning from admitted repairs removes the LLM from recurring gaps.** Twelve learned methods compiled from the training seeds completed as many held-out episodes as the exhaustive oracle, with no proposer call at all. With them in place, the complete system sent only 2 of 50 test gaps to the LLM.
6. **A small policy trained on the validator's verdicts can stand in for the LLM on familiar gaps.** Behaviour cloning on 121 admitted repairs gave a policy whose first proposal is admitted at 43 of 48 held-out gaps, including all ten T5 and T6 gaps, which search cannot reach. As the last rung, the SFT + GRPO policy completed 43 of 50 test episodes, the same as the oracle, with no LLM call. DPO on admitted-against-rejected pairs hurt (27 of 48 at the first proposal). GRPO with the validator as the reward repaired most of that damage (37), and starting from SFT it kept SFT's accuracy (43, and 46 within eight proposals).
7. **The apron is a demanding benchmark.** Without any disruption, 3 of 20 generated banks cannot be flown in v0, and most failures under disruption are timing windows that rescheduling cannot restore. These are properties of the bank generator and of per-visit repair, not of the validator.
8. **Validated local repair beats both simple alternatives, and validation is what makes an imperfect proposer usable.** On 200 paired episodes of fresh seeds, symbolic v3 completed 88 (44%), static execution 17 and full replanning 31 (Holm-adjusted p = 7.6 × 10⁻²¹ and 3.6 × 10⁻¹²); the complete CPU system completed 108 and got 74% of the scheduled departures out, against 17% and 25%. The same RL policy without validation completed 83 instead of 109, and 84% of its unchecked proposals would have been rejected. Local repair changed a median of 35 unstarted actions where replanning changed 321. Replanning wins only where a disruption couples two aircraft (T2).
9. **Learning generalises only to repairs of a kind already seen.** RL-1 trained without the family it is tested on repaired 33 of 48 gaps (45 when the family was seen), about as many as bounded search, and none of the T5 and T6 gaps, whose repairs use actions no other family uses. Novel kinds of repair remain the LLM's job.
10. **The core transfers.** On the warehouse (v4), with no change to the core, v3 completed all 120 disrupted episodes, full replanning 30 and the unvalidated ablation 90; without validation every damaged-label episode shipped an order unlabelled, against the domain's rules.
11. **Optimising the schedule pays.** With the same plan, repair loop and validator, CP-SAT got 74% of the departures of the disrupted banks out, first come, first served 56% and the planner's own units 26%; it completed 108 of 200 banks against 56 and 21 (Holm-adjusted p = 5.4 × 10⁻¹¹ and 1.9 × 10⁻²²), and the flights that left were less late. It costs about 25 times the scheduling time (a median 81 s per bank against 3.3 s).
12. **The methods make the bank plannable; focus makes a gap repairable.** Classical state-space planners on the same model (A* and GBFS with the goal-count heuristic, GBFS with h_add) planned none of the 20 banks in five minutes (60 runs), not even one aircraft, while the HTN planner planned all of them (39-717 actions) in at most 1.1 s; for one aircraft they found plans of up to about 20 actions and none of 32. At the 48 held-out gaps they repaired 9, against 36 for bounded search (p = 1.5 × 10⁻⁸) and 45 for RL-1, and at the T6 gaps every repair they offered broke the rest of the plan, which only the validator caught.

## Limitations

The limitations below are those of the system and of the evidence, in that order. None of them is hidden in the results; each is stated where it matters in Chapter 4.

**Of the system and the model**

- **All guarantees are relative to the model.** The validator proves that a repair is safe in the simulated apron as encoded: rules C1-C10, the durations, the procedures in the corpus. It cannot vouch for anything the model leaves out, and a wrong rule in the model is a wrong check.
- **Simulation, not operations.** The apron is generated, not recorded: about 90 numbers are still placeholders (the ATR 72-600 entirely), durations are calibrated against manufacturer charts rather than observed turnarounds, and the disruptions are designed families, not incident logs. Some generated banks cannot be flown even undisturbed (3 of the 20 gate seeds; Section 4.10 gives the share on the campaign seeds).
- **A reduced first layer of the apron.** Apron v0 has 10 stands, 4 aircraft types and rules C1-C10; the full model (M7: 20 stands, 6 types, C11-C25, operational messages, staff and costs) and families T11-T44 are not built.
- **Per-visit repair.** A repair replans one aircraft's work. When the earlier aircraft still holds a vehicle that the later one needs, no per-visit repair can release it (nine gate stops); a joint repair of interacting visits is not built.
- **The procedure corpus is synthetic**, written from the encoded model; check 9 therefore cannot catch anything the model does not already encode.
- **RL-1 is a compact log-linear policy, not a fine-tuned LLM**, because no GPU was available; its features are hand-designed, and it can only produce repairs whose kind it has seen (Section 4.13).
- **The second domain is small.** The warehouse of v4 is deterministic, has one disruption per episode, no deadlines and no procedure corpus, and its repair loop is a lookahead at the disruption rather than the apron's monitor and simulator. It shows that the repair core transfers unchanged; it is not a second benchmark of the apron's difficulty. The laboratory of the end-term report has not been rebuilt on the new core.

**Of the evidence**

- **The LLM arms are small and confounded.** The daily token limit of the Groq key allowed the LLM on 5 test seeds only, with two models (gpt-oss-120b for T1-T5, gpt-oss-20b for T6-T10) and one retrieval arm cut short. The M8 campaign runs no LLM at all: H5 is answered with search at the LLM's time budget and with RL-1, not with a paired LLM arm.
- **The unvalidated ablation is conservative.** In the no-validation arm the simulator still refuses a rule-breaking step at dispatch, so the campaign counts how often an unvalidated system would have tried to break a rule rather than letting it happen; and its proposer is RL-1, whose proposals are mostly admissible, not an LLM, whose wrong answers were far more frequent (Section 4.5).
- **Copied episodes.** In M8, the proposer-only arms copy v3's outcome where v3 never runs out of rungs, because the proposer is then never called. This rests on the simulation being deterministic for a seed; 15 copied episodes rerun as a check gave the identical trace (Section 4.10), so it is checked, not proven.
- **Wall-clock caps.** CP-SAT has a deterministic time limit, but bounded search (5 s), the reference proposer and CP-SAT also carry wall-clock caps as a safety net, and the H5 arm is defined by one (2.5 s per call). When the machine is overloaded the caps can bind before the node budgets, and a rerun of the same seed can then differ. The campaign ran with about one process per hardware thread; episodes that ran while the computer was asleep or alongside duplicate runs were discarded and rerun (Section 4.10). A fully deterministic campaign would drop the wall caps and rely on node budgets alone.
- **Scheduling baselines written for this study.** The two dispatchers compared with CP-SAT (Section 4.11) were written for this study from the same model. They are plain rules with no notion of targets or deadlines, not tuned or commercial ground-handling systems, so the comparison shows what optimising the schedule adds over simple dispatch, not over the best rule an operator could use.
- **Planning baselines written for this study.** The classical planners compared with the HTN planner and the ladder (Section 4.12) are this study's own Python implementations with two standard heuristics, not a mature planner such as Fast Downward with h_FF, landmarks and preferred operators, which would reach further; running one would need the domain in PDDL, with the rule guards and timing re-encoded. The comparison shows what the methods and the focus on the gap add over uninformed and simply informed search, not over the best classical planner. No other HTN planner was run.
- **Sample sizes.** The campaign has 20 seeds per family (200 paired episodes per arm), enough for the overall comparisons; per-family differences of a few episodes are not tested. Holm's correction covers the planned comparisons only, not every number in the chapter.
- **Synthetic data for learning.** Memory, learned methods and RL-1 are trained on repairs recorded with the reference oracle on generated banks (seeds 5-19); how they behave on real disruptions is unknown.
- **One machine.** Every number comes from a 6-core laptop without a GPU; runtimes are those of that machine, and the CP-SAT time limits interact with load.

## Future Scope

The remaining work is set out as next versions, each with what it would test and what it needs ({tab:roadmap}). The first two need only time; the rest need resources the project did not have (a GPU, a larger LLM quota, real data).

!table roadmap | Roadmap: the next versions of the system.
| Version | Content | Tests | Needs |
|---|---|---|---|
| v3.3 | Full replanning as the last symbolic rung, before safe stop: the campaign shows replanning the whole bank rescues episodes where local repair fixes one aircraft but then stops at a later one whose every local repair misses its deadlines (T2: 14 of 20 against 9, Section 4.10) | H1 for the hybrid against both parents, on the M8 seeds | none (the code exists; one more arm) |
| v4.1 | The RT-PCR laboratory rebuilt on the new core (`PLAN.md` §3: 21 compound tasks, 39 methods, 58 primitives, families L0-L18, L8 and L18 stopping safely) | H8: memory from two domains raises first-attempt admission on the third (apron, laboratory, warehouse, leave one domain out) | time (about the effort of apron v0) |
| v5 | The full apron (M7): 20 stands, 6 aircraft types, rules C11-C25, families T11-T19, operational messages (MVT, LDM, PSM, A-CDM), staff and costs; a feasibility filter in the bank generator; joint repair of interacting visits | H1-H3 at full scale; the nine per-visit stops | time |
| v5.1 | RL-1 on an open LLM: SFT, DPO and GRPO with TRL and LoRA on a 7-8B model, reusing the recorded data, the reward and the split | H7 in full: a tuned small model against a large zero-shot model, on seen and unseen families | a GPU (about 24 GB) |
| v5.2 | The paired LLM campaign: the M8 seeds with the LLM on the last rung, with and without retrieval, one model throughout | H5 (LLM against search at equal budget) and H6 with power | an LLM quota of a few million tokens, or a local GPU model |
| v5.3 | RL-2: shielded dispatch of the next step against CP-SAT | H9 | time; GPU optional |
| v6 | Real-world layer: historical replay of recorded A-CDM days, real procedure documents for check 9 where licences allow, families T20-T44, full-day mode | external validity; check 9 with real content | airport data and documents |

Smaller items that would strengthen the evidence without a new version:

1. **Retrieval**: numeric conditions in the gap text (the T6 miss), and a learned embedding in place of TF-IDF.
2. **RL-1 exploration**: larger GRPO groups or a higher temperature, so that groups carry a signal when the starting policy is strong (Section 4.9).
3. **The validator's cost**: incremental checks 8 and 10 (reuse of the schedule and plan), since validation dominates the runtime of every proposer.
4. **A stronger ablation**: the no-validation arm with the LLM as proposer, which would show the rate of unsafe actions that validation prevents for the proposer the system is designed around.
5. **Human review**: an operator interface that shows each admitted repair with its certificate and the checks it passed, for a usability study with apron controllers.
6. **Stronger scheduling baselines**: a dispatching rule that serves aircraft in order of target off-block time and calls each unit just before it is needed, a MILP with CP-SAT's objective, and CP-SAT under a shorter time limit, to find how much of CP-SAT's throughput a cheap rule recovers (Section 4.11).
7. **Stronger planning baselines**: an export of the apron domain to PDDL (the rule guards as preconditions, the timing left to the scheduler) to run Fast Downward and other classical planners, and to HDDL to run another HTN planner such as PANDA on the same banks (Section 4.12).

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
uv run python scripts/m8.py run --workers 9                    # v3.1: the paired campaign (4.10)
uv run python scripts/m8_analyse.py                             # tables, intervals and tests
uv run python scripts/rl.py lofo                                # v3.2: unseen families (4.11)
uv run python scripts/warehouse_v4.py                           # v4: the warehouse (4.12)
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
