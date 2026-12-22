#* Abstract

Hierarchical task network (HTN) planners encode expert procedures as methods, but they have nothing to offer when execution produces a situation that no method covers. Large language models (LLMs) know many workarounds, yet they plan unreliably and cannot check their own output. This project keeps planning symbolic and lets an LLM contribute only a short local repair, of one to four actions, for a single task that no method can refine, which a symbolic validator must admit before it enters the plan. Over four versions the work moved from a chemistry prototype, through a synthetic COVID-19 laboratory (mid-term) and a realistic RT-PCR laboratory with 19 verified disruption families (end-term), to the final phase reported here. In the final phase a new core was built and applied to a hub airport apron during its morning departure bank: a seeded bank generator with every number in configuration and a stated basis, a partial-order HTN planner, a CP-SAT scheduler with airport collaborative decision making, a SimPy simulator that separates truth from belief, and pipeline v3, in which proposers are tried in order of cost (encoded methods, methods learned from admitted repairs, rescheduling, bounded search) and a learned policy or an LLM is consulted only with a certificate that these failed; every proposal faces ten ordered checks, including deadlines, procedures and the feasibility of the rest of the plan. Version 3.3 addressed sixteen requested improvements and exposed four defects in the earlier code; its results replace the earlier ones. On 199 disrupted banks across ten families, drawn from 20 bank seeds, the system got 95% of the scheduled flights out in time and completed 194 banks, against 26% and 43 banks for full replanning and 16% and 23 without recovery; every seed favoured the system (exact sign-flip test over seeds, Holm p = 1.9 × 10⁻⁵, the smallest value 20 seeds allow), and no admitted repair broke a rule. Methods learned from admitted repairs filled 206 of the 216 method gaps. On the two families whose gaps reach the last rung, an open-weight LLM (Qwen4-35B-A3B) with retrieval completed 38 of 39 banks with about one call each, as did a compact policy trained from the validator's verdicts with no call. Classical planners, Fast Downward among them, planned at most one aircraft of the bank, while PANDA given the same methods planned the whole bank. A subsequent technical review was answered with new code and new runs. Rerunning the CPU campaign reproduced the trace of every episode compared (3,203 of 3,203). On 20 fresh seeds the system completed 196 of 199 banks with 97% of the flights in time, and a revised check 10 that keeps work already under way removed the validator's false refusals (198 of 199) without admitting a harmful repair. Executed without validation, the proposers' own errors were refused with no false acceptance; three fresh repeats of the LLM arm gave the same outcome and the same repairs on 37 of 37 banks; and on held-out families the LLM repaired 46 of 49 gaps against 34 for the held-out policy (exact McNemar p = 0.0075), including every gap of the two families the policy could not repair. Combined disruptions, aprons of 5-25 aircraft and a cost breakdown by part were measured. Run on all ten families with retrieval and validation, the LLM completed 194 of 199 banks with the main model and 194 of 199 with the second, and was asked at only 47 of 199 and 47 of 199 of them, because the cheaper rungs answered the rest.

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

The project has gone through four versions, and the final one through four increments ({fig:timeline}, {tab:versions}). The first two were built and reported before this phase; the third is the subject of the end-term report (November 2026), which is appended as the last appendix of this report. Section 3.3 summarises the earlier versions. Versions 3.1, 3.2 and 4 close the gaps that the first draft of this report left open: a paired statistical campaign against the conventional alternatives, a test on families the learned policy has never seen, and a second domain. Version 3.3 makes the sixteen improvements requested after the first draft of the journal paper and runs the final test campaign; Section 4.2 explains why its results replace the earlier ones.

!fig timeline | Project phases and final-phase milestones. Final-phase dates are those of the milestone commits; the planned items are the remaining milestones of the plan.

!table versions | The four versions of the project.
| Version | Period | Benchmark | Validator | Role of the LLM | Key result |
|---|---|---|---|---|---|
| v0 prototype | Aug 2026 | Small chemistry domain | none | none | HTN mechanics reproduced |
| v1 mid-term | Sep 2026 | Synthetic COVID-19 laboratory: 10 fixed samples, 10 abstract tests, 7 deterministic scenarios | 7 checks | Llama 3.3 70B (Groq) chooses an encoded alternative | Plan-execute-repair-validate loop works end to end |
| v2 end-term | Oct-Nov 2026 | RT-PCR laboratory: 24 generated specimens, 21 compound tasks, 39 methods, 58 actions | 8 checks (completed work protected) | Fills method gaps only | 19 families verified on 20 instances each: 17 completed, 2 stopped safely as designed |
| **v3 final phase** | Nov-Dec 2026 | Hub apron, morning departure bank (Domain C v0); warehouse stub | **10 checks** (deadlines, procedures, rest of the plan) | Certified last resort, with retrieval; an RL-trained policy as an alternative last rung | Chapter 3 |
| **v3.1 evaluation** | Dec 2026 | Same, on 20 fresh seeds | unchanged; a format-only gate as an ablation | Static, full-replanning and no-validation baselines; search at the LLM's budget | Section 3.13 |
| **v3.2 generalisation** | Dec 2026 | Same | unchanged | RL-1 trained without the family it is tested on | Sections 3.14, 4.7 |
| **v4 second domain** | Dec 2026 | Warehouse (Domain B) with four repair families | unchanged core (checks 1-8, 10) | None needed; the core is tested on a second domain | Sections 3.15, 4.10 |
| **v3.3 journal version** | Dec 2026 | Apron with a feasibility filter; laboratory rebuilt on the core; timed warehouse | unchanged, with wider remedies and joint repair | One open-weight model on every test seed of the families that reach it, with and without retrieval and validation; a ChatHTN-style baseline | Chapter 4 |

## Research Question and Hypotheses

The study as a whole addresses one question, unchanged since the end-term report:

*Does validated, LLM-guided local repair recover from unanticipated failures more often than conventional replanning and predefined symbolic fallbacks, while keeping every executed action valid and changing as little of the plan as possible?*

It is divided into the nine hypotheses of {tab:hypotheses}, five core ones and four added with pipeline v3. The final phase was planned to test them in stages; Section 4.14 states, hypothesis by hypothesis, what the evidence of this report supports and what is still open.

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
11. Make the improvements requested for the journal version and run the final test campaign on fresh seeds (v3.3).
12. Answer the detailed technical review of v3.3 with new code and new runs: reproduction, seed-level inference, the LLM on every family, the validator on natural errors, unseen families against the LLM, fresh repeats, combined disruptions, scaling and cost.

## Structure of the Report

Chapter 2 reviews the literature, extended with retrieval and with learning from verifier feedback. Chapter 3 describes the methodology: the work plan, the architecture, the earlier versions, the apron domain, scheduling and simulation, the repair loop, the validator, the families, the LLM interface, retrieval, the compiler, RL-1, the baselines and statistics of v3.1, the unseen-family test of v3.2, the second domain of v4, and the experimental protocol. Chapter 3 ends with the changes of version 3.3, the technical revision that followed and the protocol of the final test, and closes with the mathematical formulation of the system and the analysis: every formula, as the code computes it. Chapter 4 reports the final results: the test campaign against static execution and full replanning, what validation prevents, the live LLM and a ChatHTN-style baseline, what learned methods and the policy take over, unseen families, the comparisons with other planners and schedulers, the laboratory, the warehouse and transfer between domains, the sensitivity to assumed values, the cost, and the results of the technical revision; it then assesses the hypotheses. Chapter 5 concludes, states the limitations and sets out the remaining work as a roadmap of next versions. The appendices list the design decisions, the versions and the commands that reproduce every number, the declaration, and the end-term report.

# Literature Review

## Hierarchical Task Network Planning and Acting

HTN planning decomposes compound tasks through methods until only primitive actions remain [@erol1994]. SHOP2 [@nau2003shop2] made total-order, forward HTN planning practical, and the survey of Bercher, Alford and Höller [@bercher2019] organises the many variants, including partial-order networks of the kind used here. HDDL [@holler2020hddl] gives hierarchical problems a common language. Ghallab, Nau and Traverso [@ghallab2016] and the refinement-acting engines of Patra et al. [@patra2021] treat planning and acting together: methods are also operational models that monitor execution. Kaelbling and Lozano-Pérez [@kaelbling2011] interleave hierarchical planning with execution in the now. This project keeps that view: the plan is refined, scheduled and executed, and the monitor decides when execution needs the planner again.

## Replanning, Plan Repair and Plan Stability

Plan repair can be cast as planning from the current state with the old plan as guidance [@vanderkrogt2005]. Fox et al. [@fox2006] showed that repair preserves more of the original plan than replanning, which matters when other agents rely on it, and later work measures commitment and stability directly [@babli2023; @saetti2025]. Zaidins et al. [@zaidins2025] compare HTN-specific repair algorithms. These methods assume that a repair can be found within the domain model. The method gap studied here is precisely the case where the library has no answer, and the question is what may be added and on whose authority.

## Capabilities and Limits of LLMs in Planning

PlanBench [@valmeekam2023planbench] and the critical investigation of Valmeekam et al. [@valmeekam2023critical] found that LLMs alone produce executable plans for only a small share of problems, and that chain-of-thought prompting does not change this in a general way [@stechly2024cot]. LLMs also fail to correct themselves without external feedback [@huang2024selfcorrect; @stechly2025selfverif]. They are nonetheless useful for producing domain models [@guan2023; @oswald2024; @tantakoun2025], generalised plans [@silver2024], situated programs [@singh2023progprompt] and candidates refined against a checker [@zhou2024isr; @yao2023react; @shinn2023reflexion]. Failure explanation and correction from experience [@liu2023reflect] and LLM-based replanning in robotics [@capitanelli2024; @pesjak2026] point in the same direction: the LLM proposes, a symbolic component checks.

## LLMs Combined with Symbolic Planners and Verifiers

Three pipelines are closest to this project. **LLM-Modulo** [@kambhampati2024modulo] surrounds an LLM with a bank of critics and iterates until they agree, but leaves the role of hierarchy and the protection of executed work open. **ChatHTN** [@munozavila2025chathtn] interleaves an HTN planner with an LLM that decomposes tasks the planner cannot, at planning time, and verifies the decomposition only against the task's effects. **HVR** [@petruzzellis2025hvr] combines hierarchical planning with knowledge-graph retrieval and symbolic verification. Palmieri et al. [@palmieri2026] combine LLMs with constraint programming for multi-agent scheduling. None of them repairs a plan during execution at a method gap with completed work protected, an explicit admission boundary and a measured share of LLM use; Section 4.15 returns to this comparison with the results in hand.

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
| M4 | Validator v3, monitor, ladder, certificate, search and reference proposers, controller, families T1-T10, gate | done (gate partly met; results superseded, Section 4.2) | 257 |
| M5 | LLM client (Groq, OpenAI-compatible), prompt, certificate gate, live runs | done; prompt variants and local models open | 257 |
| M6 | RAG-1 rerank, RAG-2 memory, compiler of learned methods | done | 269 |
| M9 | RL-1: data, reward, SFT, DPO, GRPO, policy as last rung | done on a CPU policy; LLM fine-tuning needs a GPU | 269 |
| M10 (part) | RAG-3 procedure corpus and check 9 | done (synthetic corpus) | 269 |
| M8 (v3.1) | Baselines (static, full replanning), no-validation ablation, plan churn, statistics, paired campaign runner | done | 276 |
| v3.2 | RL-1 trained without the tested family (unseen families) | done | 276 |
| v4 | Warehouse repair families W1-W4 on the unchanged core | done | 282 |
| v3.3 | Sixteen requested improvements (Section 3.16); test campaign | done | 365 |
| Revision | Technical review: exact cache, manifests, seed-level statistics, revised check 10, timers, combined disruptions, scaling, the LLM on held-out families; reproduction and new runs (Sections 3.16, 4.13) | done; the LLM on all ten families with both models, the ChatHTN-style baseline in part (rate limits) | 386 |
| M7 | Full apron (C11-C25, T11-T19) | planned (Section 5.3) | - |
| ML | Laboratory rebuilt on the new core | first layer done in v3.3 (L1-L10); full model planned | - |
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

The SimPy engine [@simpy] owns the true state; the planner's belief learns effects and hidden values only through events (in-block times at landing, no-shows at gate close, the fuel uplift at the end of fuelling, bag counts at loading). Every action is checked against the truth, with all rules including the timing ones, when it starts. A timing deviation beyond the tolerance triggers a CP-SAT reschedule with started steps and units fixed, never a proposer. Unit faults are scripted per family or drawn from MTBF values, and scripted events (a thunderstorm alert, a stand still occupied) change the world at given times. The solver's settings are listed in {tab:r_cpsat} (Section 4.13.12).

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

The LLM proposer talks to any OpenAI-compatible endpoint through the Python standard library. The configured endpoint is Groq, serving the open-weight models `openai/gpt-oss-120b` and `openai/gpt-oss-20b` [@gptoss] and `qwen/qwen3.8-27b` [@qwen3]; a local vLLM or Ollama server works through the same `base_url`. Requests use temperature 0.2, JSON mode and, for the gpt-oss models, medium reasoning effort. The gpt-oss runs belong to the earlier milestones; version 3.3 and the technical revision use qwen4-35b-a3b through NVIDIA's API catalog as the main model and qwen3.8-27b on Groq as the second ({tab:r_llmmodels}, Section 4.13.12). The API key is read from an environment variable or a git-ignored file and never written to logs, reports or archives.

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

This section describes the comparisons as first built; version 3.3 changed several of them (Section 3.16). The hypotheses compare pipeline v3 with things it is not. Version 3.1 adds those comparisons to the same simulator, so that every arm runs exactly the same seeded bank and disruption and only the recovery differs ({tab:arms}).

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

**Search at the LLM's budget (H5).** The live LLM runs of M5 needed 1.8-2.5 s per call, four calls per level. The H5 arm puts a search over the whole action library on the last rung, with 2.5 s and 50,000 nodes per call and the same four calls per level, so it gets at least the LLM's time. No LLM is run in M8: the key's daily token limit does not allow several hundred more episodes. H5 is answered by comparing this arm with the RL-1 last rung on the same episodes and, unpaired, with the LLM runs on seeds 0-4.

**Other ways of scheduling (throughput).** The system schedules every plan with CP-SAT, which chooses each unit and the order of the work to minimise delay against the target off-block times (Section 3.5). Two simpler schedulers read the same model and take CP-SAT's place everywhere, in the engine, the repair loop and the validator's deadline check, so that only the scheduling differs. *First come, first served* builds the schedule in time order, as a ramp desk without a planning tool dispatches: the step that can start earliest goes next, and a request for a unit takes the free compatible unit that can reach the aircraft first. *The planner's units, as early as possible* keeps every unit the HTN planner (or the last repair) bound and dispatches the work in time order; it isolates what CP-SAT's choice of units adds. Both have the look-ahead any dispatcher needs, without which they deadlock at once: an exclusion window whose end depends on the other (boarding after fuelling) waits for it, and two units of one kind that an aircraft must hold together (two catering trucks) are granted together or not at all. Neither looks at targets or deadlines. The complete CPU system ran under each scheduler on the undisturbed banks (T0) and on T1-T10, seeds 20-39. The CP-SAT arm reruns M8's complete system with the throughput metrics added; its traces are compared with M8's as a check of determinism.

**Other planners.** The HTN planner and the repair ladder were also compared with the standard alternative to hierarchical planning, classical state-space search, on the same problems. Three baselines were written for this study (`nshtn.baselines.statespace`): A* [@hart1968astar] and greedy best-first search (GBFS) with the goal-count heuristic, and GBFS with the additive heuristic h_add of HSP [@bonet2001hsp], computed on the delete relaxation, grounded once and evaluated per state by Knuth's generalisation of Dijkstra's algorithm [@knuth1977], with lazy evaluation as in Fast Downward [@helmert2006fd]. They search over every action schema of the domain, with the same successor generator and the same non-temporal rule guards as the repair search, but with no methods, no relevance pruning, no focus on the gap's aircraft and no symmetry between units. Two tests use them. *Planning a bank from scratch*: banks of 1, 2, 4 and 15 tails (seeds 0-4) are planned by the HTN planner; each baseline gets the same start state and, as its goal, every task goal the HTN plan achieves and keeps (every aircraft serviced, loaded and departed, or parked), with every pending stand, crew, TSAT and turnaround dealt with and every unit released, and five minutes per bank. *Repairing a gap*: at each of the 48 gaps of the RL-1 test seeds (Section 3.12), live, the ladder's bounded search and RL-1 and each baseline try to reach the gap task's goal in at most four actions, and every solution offered is judged by the full validator (up to five per proposer); the baselines get 30 s per gap, three times the bounded search's limit. HTN planners such as SHOP2 [@nau2003shop2] or PANDA were not run: they would need the domain rewritten in their languages, and they plan from the same kind of methods as the planner here.

**Seeds and pairing.** The campaign uses seeds 20-39, which were never used for recording, memory, learned methods or RL training (seeds 5-19) or for the earlier tests (seeds 0-4): 200 episodes per arm (T1-T10 × 20 seeds), plus T0 on seeds 20-49. Every comparison is paired by (family, seed). The proposer-only arms differ from v3 symbolic only after a ladder level has run out of rungs. Where v3 symbolic never ran out, the proposer is never called and the episode is the same, so those episodes are copied from v3 symbolic and marked as copies. Five copies per arm were run anyway to check this; version 3.3 copies no episode.

**Statistics.** Completion rates are reported with Wilson 95% score intervals [@wilson1927]. Paired differences in completion use the exact McNemar test (a two-sided binomial test on the discordant pairs) [@mcnemar1947] with the paired risk difference and its Wald interval; the p-values of the planned comparisons are adjusted together with Holm's step-down method [@holm1979]. Churn is compared with the Wilcoxon signed-rank test [@wilcoxon1945] (exact up to 30 non-zero pairs, normal approximation with tie and continuity corrections beyond), with the rank-biserial correlation as effect size. The statistics are implemented in plain Python in `nshtn.analysis.stats` and unit-tested against known values.

## Unseen Families (v3.2)

RL-1 was evaluated on held-out *instances* of families it had been trained on (Section 3.12). Version 3.2 asks whether it repairs a *family* it has never seen. For each of the eight families with method gaps, a policy is trained by SFT on the recorded gaps of the other seven only (seeds 5-19, the same settings as the SFT policy), and evaluated on the live gaps of the held-out family on the test seeds 0-4, next to the SFT policy trained on all families and the untrained policy, at the same gaps and with the same random draws. Each policy proposes its greedy repair and then up to seven distinct samples, all judged by the full validator. Because no feature of the policy names an object, a family's repair can only be found if its actions and argument roles were seen in other families.

## A Second Domain (v4)

H8 needs more than one domain. The laboratory of the end-term report has not been rebuilt on the new core (it is the largest remaining item of the plan, Section 5.3). Version 4 instead takes the warehouse of the M1 core tests (Domain B: robots fetch the order lines of three or four orders from eight shelves to two packing stations, where orders are packed, verified and dispatched) and asks whether the repair core transfers to it unchanged. The domain gains floor workers, an overflow bin that robots cannot reach, shipping labels, a method that resumes a line whose item is already on a robot, four repair-only actions (carrying an item by hand, reprinting a label, resetting a robot, and a tempting shortcut that ships an order without a label, forbidden for customer orders by a new rule W7), and four families:

- **W1 mis-shelved item**: an item of a line not yet started is found in the bin (method gap);
- **W2 damaged label**: an order's label is unreadable after verification (method gap; the one-step shortcut breaks W7);
- **W3 robot fleet fault**: every robot faults at once (a method gap at every remaining line);
- **W4 station fault**: a packing station that later steps use goes down (the other station is an encoded alternative).

The ladder, the validator (checks 1-8 and 10; the warehouse has no deadlines and no procedure corpus), the search, the reference proposer and the fault injector are the core's, with no change. The warehouse loop is simpler than the apron's: execution is deterministic, the disruption happens at one moment, and the lookahead finds every gap at once (the planner with assumed gaps), repairing them one after another. Check 10 replans the whole remaining problem with the repair pinned and admits the repair only if it leaves no new gap. Five arms run on seeds 20-49: static, full replanning, v3 without a proposer, v3 with the reference proposer, and no validation, where the first sequence that reaches the goal on preconditions alone (guards removed) is executed and the full validator's shadow verdict recorded.

## The Journal Version (v3.3)

After the first draft of the journal paper, sixteen improvements were requested. {tab:v33changes} lists what was built for each; the decisions are A49-A69 in `PLAN.md` and the commands are in `docs/REPRODUCE.md`. Where this section differs from Sections 3.13-3.15 (no LLM in the campaign, copied episodes, wall-clock limits, only this study's own planners), version 3.3 replaces them. Making these changes also exposed four defects in the earlier code, which Section 4.2 describes.

!table v33changes | What version 3.3 changed, by requested improvement.
| Item | Change |
|---|---|
| 1, 2, 6 | One open-weight model, qwen4-35b-a3b through NVIDIA's API catalog, in the four main arms on the 39 eligible episodes of T5 and T6: with and without retrieval, without validation, and as a ChatHTN-style baseline that asks the model when a task cannot be refined and replans the bank. A second model, qwen3.8-27b on Groq's free tier, repeats the two arms with retrieval. The cache keyed on the sorted words of a prompt; the technical revision replaced it with exact request keys and ran the full factorial on all ten families (Section 4.13) |
| 3 | Wider remedies after the ladder has failed: a flight leaves late instead of stopping the bank, then full replanning before a safe stop |
| 11 | A repair that breaks another aircraft's plan replans that aircraft with it (up to six); repaired steps are interleaved with the others' work; a joint rung replans interacting aircraft in three orders |
| 4 | A deadline-aware scheduler (aircraft served in order of target off-block time, each unit called just in time) and CP-SAT with an eighth of its work limit |
| 5 | Automatic export of the apron to PDDL and HDDL; Fast Downward and PANDA run on it, and their plans are checked in this study's model |
| 7 | Banks whose nominal plan cannot be scheduled are redrawn; the filter sees no disruption or recovery method. This is not a guarantee of successful undisrupted simulation |
| 8 | Visibility, minutes to the deadline and duty margins are written into the gap text, and procedures are ranked by how close their actions come to the gap's goal |
| 9 | T7: the crew has 40 minutes in hand instead of 15, so that the late landing raises the gap and not ordinary congestion (A63) |
| 10 | GRPO with temperature 1 or 2 and groups of 8 or 16; the policy is chosen on the development seeds by a rule fixed beforehand |
| 12 | Every parameter names its basis (published source, design choice or assumption), and the assumed ones are varied together (Section 4.11) |
| 13 | The laboratory rebuilt on the v3 core (L1-L10), the warehouse with random times and deadlines, and policies transferred between domains |
| 14 | Deterministic symbolic search and scheduling limits; no copied episodes; trace hashes compared on recorded-answer reruns |
| 15 | Flights that left in time are the first measure; results on all seeds and on the seeds whose undisturbed bank completes |
| 16 | Pinned packages, reproduction and archive scripts, citation file; raw release artefacts and DOI not supplied |

### Technical verification and code revision

A detailed technical review of version 3.3 (commit 39ac987) rated seven of the sixteen improvements addressed, eight partly addressed and one, the LLM on all families, incomplete, and it asked for new evidence. The revision answered it in code and in new runs, on the branch `technical-review`. Its decisions are A70-A77 in `PLAN.md` (Appendix A), its commands are in `docs/REPRODUCE.md` and its item-by-item status is in `docs/TECHNICAL_REVIEW.md`; the results are in Section 4.13. Nothing was tuned on the test seeds. The one change to the method (A73) was fixed before it was evaluated on fresh seeds, and it appears on the test seeds only as a disclosed post-hoc arm.

**Code.** The team's revision patch was reviewed and applied, and the following were added to it:

- **An exact request cache.** The key preserves the order of words, messages and model arguments and includes the provider and endpoint. The cache schema is versioned, and answers stored by version 3.3 are not reused as new observations. Each arm and episode has its own store, and logical requests, fresh calls and replays are counted apart.
- **The LLM on all ten families.** The main model now has four factorial arms (retrieval on or off, validation on or off) and the ChatHTN-style comparison, each runnable on every slot of T1-T10 for seeds 20-39. Every requested slot is accounted for (completed, missing, error or no initial plan), and the summaries on T5 and T6 are a secondary view.
- **Manifests and strict ledgers.** A manifest fingerprints the code, the pinned packages, the configuration and the learned inputs of each arm; a resumed run refuses an incompatible or damaged ledger. Repeat runs use fresh output and no stored schedules, and fail on any unequal or missing trace.
- **Seed-level statistics (A71).** Paired outcomes are summed per bank seed, intervals resample whole seeds, and paired tests flip the signs of whole seeds exactly. Runway visibility that was not observed is now "unknown" in the gap text, not zero.
- **A revised check 10 (A73).** Check 10 now keeps the unstarted steps of tasks already under way when it plans the rest of an aircraft; this is the false refusal of T5 seed 26. The change is an option of new arms (`v3_fix`, `v3_rl_fix`, `rl_naive_fix`, `uniform_naive_fix`), and the arms of version 3.3 are unchanged.
- **Timers on every part of an episode (A72).** The initial plan, all HTN planning, scheduling, each validator check, recovery, retrieval and fresh LLM answers are timed; the timers are recorded and never read by the system.
- **Combined disruptions and a scaling generator (A75).** Combined families (C1-C4 and D2-D4) are composed from T1-T10, and generated aprons have 5-25 rotations, 5-20 stands and scaled resources. A defect found on the way was fixed: the sensitivity sweep had scaled the tug fleet twice at its high level (A74).
- **The LLM on held-out families (A76).** The held-out policy, bounded search and the LLM are run on the same live gaps, with the held-out family's cases removed from the model's memory.

**Runs.** The whole CPU campaign was run again from the frozen commit as a reproduction. The new runs were: the main model's five arms on T1-T10, three fresh repeats of its arm with retrieval, the held-out-family comparison with the LLM, and, when the main model's provider stopped answering, the second model's arms on the eight families it had not run. On twenty fresh seeds (40-59) they were the main arms and the revised check 10 against the unchanged system, together with combined disruptions on the same seeds, a scaling grid and the corrected sensitivity level. The provider's rate limit cut the main model's run on all families short (Section 4.13).

**Verification.** The revised test suite has 386 passing tests, all without network access. They include regression tests for the exact cache, missing data, coverage, manifests, seed-level inference, the false refusal of T5 seed 26 (which the revised check 10 completes), the timers, the combined families, the scaled aprons and the review tables. These tests establish targeted software behaviour. The evidence for the method is in the runs of Section 4.13.

## Experimental Protocol

Instances are seeded banks, split by seed. Seeds 5-19 are **training** seeds: every recorded case, every learned method and every training step of RL-1 comes from them. Seeds 0-4 are **development** seeds, on which settings were chosen and the recorded gaps compared. Seeds 40-59 are **fresh** seeds, drawn for the technical revision and used once, to repeat the main comparison and to evaluate the one change made to the method after the test results were known. Seeds 20-39 are **test** seeds, used for nothing else: the campaign runs T1-T10 on them (200 episodes per arm), with the undisturbed bank (T0) as a reference. One of the 200, T6 on seed 34, is left out for every arm: under low visibility another aircraft of that bank misses its departure slot before anything is disrupted, no arm has a plan to start from, and the instance was not altered after it had been seen. The other two domains use the same seed numbers. Every comparison is paired by family and seed. The measures are, first, what an airport would count: the scheduled departures that left within the 60-minute limit, the departures that left at all and the off-block delay. Then come the episode outcome (completed, stopped safely, error), the rung that admitted each repair, the number of proposals, validations and LLM calls, the shadow verdicts, and the plan *churn*: the number of unstarted actions changed by a repair, counted as a multiset difference of the remaining plan before and after the splice.

The 20 test seeds are the units of inference. A seed fixes the bank, and its ten families are disrupted versions of that bank, so the episodes of one seed are related. Every interval in the tables of Chapter 4 is therefore a 95% percentile bootstrap that resamples whole seeds (10,000 resamples; a share of flights resamples seeds with all their flights), and every paired comparison is an exact sign-flip test over the per-seed sums of the paired differences, in completed banks or in flights out in time. With 20 seeds the smallest two-sided p-value is 2/2²⁰ = 1.9 × 10⁻⁶. The p-values of the ten planned comparisons between system arms are adjusted together with Holm's method [@holm1979], as are those of the four schedulers and of the LLM arms within their own groups. Version 3.3 treated the 199 banks as independent, with Wilson score intervals [@wilson1927], the exact McNemar test [@mcnemar1947] and the Wilcoxon signed-rank test [@wilcoxon1945]; these values are kept in the analysis output for comparison, and the figures still show its intervals over banks, but no conclusion rests on them. Plan churn, measured in 20 episodes of different seeds, is compared with the Wilcoxon signed-rank test.

**Determinism.** Symbolic search and scheduling are intended to be independent of wall-clock load, but fresh hosted model responses need not be deterministic. Searches end on node budgets, CP-SAT runs with one worker, a fixed seed and a deterministic work limit, and recorded model answers can be replayed. The legacy cache sorted prompt words before hashing; the revised cache hashes the ordered request and provider/endpoint identity. Every arm runs every one of its episodes; none is copied from another arm. A sample of episodes was run again without stored schedules and under a different machine load, and the hashes of the event traces were compared. In the technical revision the whole CPU campaign was run again from a frozen commit with an empty schedule store, and every trace compared was identical (Section 4.13).

**Implementation.** The system is written in Python 3.11 with OR-Tools CP-SAT [@ortools], SimPy [@simpy] and NumPy. Both models were called at temperature 0.2 in JSON mode through an OpenAI-compatible interface. The revised implementation records exact requests and responses in independent episode/arm caches for offline replay; fresh inference is a separate experiment. All experiments ran on one laptop (6-core Ryzen 5 5600H, 15 GB of memory, no discrete GPU); for that reason RL-1 is a compact policy rather than a fine-tuned LLM. Training settings are those of Section 3.12.

!table experiments | Experiments of Chapter 4.
| Experiment | Seeds | Families | Arms | Purpose |
|---|---|---|---|---|
| Test campaign | 20-39 | T1-T10 (199 banks) | static, full replanning, symbolic ladder, library search, complete system and its ablations, policy with and without validation, reference oracle | H1-H4 |
| Live LLM (v3.3) | 20-39 | T5, T6 (39 banks) | qwen4-35b-a3b with and without retrieval, without validation, ChatHTN-style; qwen3.8-27b with retrieval, with and without validation | H2, H5, H6 |
| Schedulers | 20-39 | T0-T10 (219 banks) | CP-SAT, CP-SAT at an eighth of its limit, deadline-aware dispatch, first come first served, the planner's units | throughput |
| Planners | 0-4 | banks of 1-15 aircraft; 49 gaps | HTN planner, A*, GBFS, Fast Downward, PANDA | methods against search |
| Unseen families | train 5-19, test 0-4 | the 8 families with gaps | policy trained without the tested family | H7 |
| Other domains | 20-39 | L1-L10, W1-W4 | six arms | the core on other domains |
| Transfer | train 5-19, test 20-39 | every gap of the three domains | policy trained on the other two domains | H8 |
| Sensitivity | 3 development seeds | T1-T10 | complete system, full replanning; 19 settings | assumed parameters |
| Repeat | 3 test seeds | T1-T10 (96 episodes) | the campaign's arms | determinism |
| Reproduction (revision) | 20-39 | T0-T10 | every CPU arm again, empty schedule store | reproduction |
| Fresh seeds (revision) | 40-59 | T0-T10 | static, full replanning, complete system with and without the revised check 10, policies with and without validation | replication; A73 |
| LLM on all families (revision) | 20-39 | T1-T10 | qwen4-35b-a3b: four factorial arms and ChatHTN-style | H5, H6 |
| Second model on all families (revision) | 20-39 | T1-T4, T7-T10 (T5, T6 from v3.3); T1-T10 without retrieval | qwen3.8-27b with retrieval, with and without validation; without retrieval as far as the allowance went | H5, H6 |
| LLM repeats (revision) | 20-39 | T5, T6 | qwen4-35b-a3b with retrieval, three fresh runs | determinism of the LLM |
| Unseen families with the LLM (revision) | train 5-19, test 0-4 | the 8 families with gaps | held-out policy, search, LLM without the family in memory | H7 |
| Combined disruptions (revision) | 40-59 | C1-C4 | complete system, revised check 10, without joint repair, full replanning, static | robustness |
| Scaling (revision) | 40-42 | T3, D2-D4 | revised complete system; 5-25 rotations, 5-20 stands, resources ×0.5-×2 | scale |

## Mathematical Formulation

This section collects every formula the system and the analysis use, written as the code computes it. Each group names the module that implements it, and the constants are those of the final runs. The repair is written y = (a₁, …, aₖ), to keep ρ for the probability ratio of GRPO.

### States, actions and the checks

A state s is a set of ground atoms, together with the numeric fluents that the rules read (times, fuel, passengers). An action a has a precondition pre(a), a set of literals, and add and delete lists add(a) and del(a). Applying it removes the deleted atoms and then adds the added ones (`core/actions.py`), so an atom in both lists ends up true:

!eq apply | \gamma(s,a) = \left(s \setminus \mathrm{del}(a)\right) \cup \mathrm{add}(a), \qquad \mathrm{defined\ only\ if}\ s \models \mathrm{pre}(a)

A repair of the gap task t, whose goal is Gₜ, starts in the predicted state s₀ and has one to four actions (kₘₐₓ = 4). Checks 5 and 6 require every action to apply in turn and the goal to hold at the end:

!eq run | s_i = \gamma(s_{i-1}, a_i), \quad i = 1, \ldots, k, \qquad s_k \models G_t

Check 7 refuses a repair that deletes a protected atom that held when its action started. Prot is the set of atoms of the protected predicates: completed work, released records, signed documents and commitments (`repair/validator.py`):

!eq protect | \mathrm{del}(a_i) \cap \mathrm{Prot} \cap s_{i-1} = \emptyset, \qquad i = 1, \ldots, k

Check 8 schedules the plan with the repair in place (Equations {eq:dur} to {eq:obj}), requires no deadline to be missed and requires the timing network to be dynamically controllable ({eq:stnu}). Check 10 requires the rest of the bank's task network to refine from the state after the repair, with the repair fixed in place. The revised check 10 (A73) also keeps the unstarted steps of tasks already under way.

!eq global | \sum_v O_v = 0\ \ \mathrm{and\ the\ STNU\ is\ dynamically\ controllable}\ \ (\mathrm{check\ 8}), \qquad \mathrm{Refine}(N_{\mathrm{rest}}, s_k) \neq \bot\ \ (\mathrm{check\ 10})

### The relevance closure

The candidate actions C(t) of a gap are found by regressing over predicate names, with their signs (`retrieval/relevance.py`). The start N₀ holds the predicates of the goal literals that do not hold in s₀ and those of the blocked preconditions B. Each round adds the actions that can make one of them true (or false), and then those actions' preconditions:

!eq closure0 | N_0 = \{(p, \pm) : \ell \in G_t,\ \neg(s_0 \models \ell)\} \cup \{(p, \pm) : \ell \in B\}
!eq closure | A_{d+1} = \{a : (p,+) \in N_d \wedge p \in \mathrm{add}(a)\ \ \mathrm{or}\ \ (p,-) \in N_d \wedge p \in \mathrm{del}(a)\} \\ N_{d+1} = N_d \cup \{(p, \pm) : \ell \in \mathrm{pre}(a),\ a \in A_{d+1}\}, \qquad C(t) = \bigcup_{d=1}^{4} A_d

Here p is the predicate of the literal ℓ and ± its sign. The depth is 4 (`closure_depth`).

### Scheduling (CP-SAT)

Each plan step i has an integer start sᵢ and end eᵢ in seconds, with its median duration d̃ᵢ, a release time rᵢ and the precedence edges E of the partial order, with lags λᵢⱼ (`schedule/cpsat.py`):

!eq dur | e_i = s_i + \tilde d_i, \qquad s_i \geq \max(t_{\mathrm{now}}, r_i), \qquad s_j \geq e_i + \lambda_{ij} \quad \forall (i, j) \in E

A unit span σ is one unit's work at one aircraft, from its positioning step f(σ) to its release step l(σ). It takes exactly one of its compatible units, through one Boolean variable x for each pair of span and unit. Its first job must leave time to drive from where the unit stands, with road travel times τ:

!eq assign | \sum_{u \in U_\sigma} x_{\sigma u} = 1, \qquad x_{\sigma u} \Rightarrow s_{f(\sigma)} \geq t_{\mathrm{now}} + \tau(\mathrm{loc}_0(u), \mathrm{loc}(\sigma))

Two spans on the same unit never overlap, and the later one starts at least the travel time after the earlier one ends. With shortest-path travel times the pairwise form is exact:

!eq disj | x_{\sigma u} \wedge x_{\sigma' u} \ \Rightarrow\ \left(s_{f(\sigma')} \geq e_{l(\sigma)} + \tau(\sigma, \sigma')\right) \ \vee\ \left(s_{f(\sigma)} \geq e_{l(\sigma')} + \tau(\sigma', \sigma)\right)

The exclusions of rule C1 (no barred equipment at the aircraft while fuel flows) are pairs of windows W, W' that may not overlap, in either order:

!eq excl | \left(s_{f(W')} \geq e_{l(W)}\right) \vee \left(s_{f(W)} \geq e_{l(W')}\right)

For each departure v the pushback step's lateness against its target off-block time and its overrun of the off-block deadline Dᵥ = TOBTᵥ + 3600 s (rule C10) are:

!eq late | L_v \geq s_{\mathrm{push}(v)} - \mathrm{TOBT}_v, \qquad O_v \geq s_{\mathrm{push}(v)} - D_v, \qquad L_v, O_v \geq 0

The objective is lexicographic, built as one weighted sum. With n departures that have a target, the horizon H = 172,800 s and delay weight 1:

!eq obj | \min\ \ M \sum_v O_v + S \sum_v L_v + \sum_v s_{\mathrm{push}(v)}, \qquad S = n + 1, \qquad M = S\,(n + 1)(H + 1) + 1

M makes one second past any deadline cost more than any amount of lateness, and S makes lateness outweigh the tie-break on start times. Deadlines are soft so that a schedule always exists; its misses are what check 8 reports. The solver runs with one worker, seed 0 and 2.0 deterministic seconds, starting from the better of two greedy schedules ({tab:r_cpsat}).

### Durations, disruptions and controllability

The simulator draws every timed action's duration from a lognormal law around its median m (`core/actions.py`; σ = 0.25 unless an entry gives its own):

!eq lognormal | d = m\, e^{\sigma Z}, \qquad Z \sim \mathcal{N}(0, 1)

Passenger handling scales with the flight's passengers at the manufacturers' rate q, in passengers per minute (`domains/apron/domain.py`):

!eq pax | m = m_{\mathrm{type}} + 60\, \frac{\mathrm{pax}}{q} \quad [\mathrm{s}]

The generator draws each scheduled ground time from a lognormal law through the 10th, 50th and 90th percentiles of the EUROCONTROL distribution, never below the minimum turn (`domains/apron/generator.py`):

!eq turn | T_{\mathrm{sched}} = \max\left(T_{\min},\ p_{50}\, e^{\sigma_T Z}\right), \qquad \sigma_T = \frac{\ln(p_{90} / p_{10})}{2\, z_{0.90}}, \qquad z_{0.90} = 1.2816

Inbound delays, passenger no-shows and the random equipment failures of the families that use them follow (`domains/apron/simulation.py`, `sim/faults.py`):

!eq inbound | \mathrm{AIBT} = \mathrm{SIBT} + \max(\delta_{\min}, X), \qquad X \sim \mathcal{N}(300\ \mathrm{s},\ (600\ \mathrm{s})^2), \qquad \delta_{\min} = -900\ \mathrm{s}
!eq noshow | N_{\mathrm{noshow}} \sim \mathrm{Binomial}(\mathrm{pax},\ 0.035), \qquad T_{\mathrm{fail}} \sim \mathrm{Exp}(\mathrm{MTBF}),\ \ \mathrm{a\ fault\ if}\ T_{\mathrm{fail}} < d

The scheduler plans with medians. For the controllability part of check 8, each duration is a contingent link between its 5% and 95% quantiles (`schedule/stnu.py`). The network has requirement edges between two time points and contingent links from an action's start to its end:

!eq stnu | \ell_{uv} \leq t_v - t_u \leq h_{uv}, \qquad t_c - t_a \in \left[\,\lfloor m\, e^{\sigma z_{0.05}} \rfloor,\ \lceil m\, e^{\sigma z_{0.95}} \rceil\,\right]

It is dynamically controllable if a dispatcher that sees only the durations already ended can always meet every requirement. Morris's O(N³) algorithm decides this [@morris2014].

### Search and learned methods

The bounded search of rung 4 and of the reference proposer expands nodes in lexicographic order of the unmet goal literals and the repair's length, for at most 5,000 nodes (20,000 for the reference) (`repair/search.py`):

!eq search | \mathrm{key}(n) = \left(\ |\{\ell \in G_t : \neg(s_n \models \ell)\}|,\ \ |y_n|\ \right)

A learned method lifts an admitted repair, and its precondition is the goal regressed through the repair (`core/regression.py`). For a positive goal literal, add and del play the roles below; for a negative one they swap:

!eq regress | R(G, a) = \left(G \setminus \mathrm{add}(a)\right) \cup \mathrm{pre}(a), \qquad \mathrm{defined\ only\ if}\ \mathrm{del}(a) \cap G = \emptyset
!eq methodpre | \mathrm{pre}(m_y) = R\left(\cdots R\left(R(G_t, a_k), a_{k-1}\right) \cdots, a_1\right)

### Retrieval

The tokens of the gap's description are scored against each document d (an action description, a case or a procedure clause) by BM25 [@robertson2009bm25] and by TF-IDF cosine (`retrieval/text.py`). Here f is the count of term t in document d, nₜ the number of documents that contain t, N the number of documents and |d| the length of d:

!eq bm25 | \mathrm{BM25}(q, d) = \sum_{t \in q} \mathrm{idf}(t)\, \frac{f_{t,d}\,(k_1 + 1)}{f_{t,d} + k_1 \left(1 - b + b\, |d| / \overline{|d|}\right)}, \qquad \mathrm{idf}(t) = \ln\left(1 + \frac{N - n_t + 0.5}{n_t + 0.5}\right), \quad k_1 = 1.5,\ b = 0.75
!eq tfidf | w_{t,d} = \left(1 + \ln f_{t,d}\right) \left(\ln \frac{1 + N}{1 + n_t} + 1\right), \qquad \cos(q, d) = \frac{\mathbf{w}_q \cdot \mathbf{w}_d}{\Vert \mathbf{w}_q \Vert\ \Vert \mathbf{w}_d \Vert}

Rankings are fused by reciprocal rank [@cormack2009rrf], with ranks counted from 1. RAG-1 fuses the actions' order by distance to the goal with BM25 over their descriptions. RAG-3 fuses BM25, TF-IDF and the rank of each clause's best action:

!eq rrf | \mathrm{RRF}(d) = \sum_{r} \frac{1}{60 + \mathrm{rank}_r(d)}

RAG-2 compares gaps as graphs (`retrieval/graph.py`). Objects are labelled by role or type and facts by predicate; two rounds of Weisfeiler-Lehman relabelling [@shervashidze2011] are applied, and the histograms of all labels are compared:

!eq wl | \ell^{(h)}(v) = \mathrm{hash}\left(\ell^{(h-1)}(v),\ \mathrm{sorted}\{(e, \ell^{(h-1)}(u)) : u \in \mathcal{N}(v)\}\right), \quad h = 1, 2
!eq wlk | k_{\mathrm{WL}}(G, G') = \frac{\langle \phi(G), \phi(G') \rangle}{\Vert \phi(G) \Vert\ \Vert \phi(G') \Vert}, \qquad \mathrm{sim} = \alpha\, k_{\mathrm{WL}} + (1 - \alpha) \cos, \qquad \alpha = 0.5

### RL-1

Every option o at a step, either an applicable action or STOP, has a sparse feature vector. It counts the role-abstracted feature keys K(o) hashed into 2²⁰ positions with CRC32 (`rl/features.py`):

!eq hash | \phi_j(o) = \#\{\kappa \in K(o) : \mathrm{CRC32}(\kappa)\ \mathrm{mod}\ 2^{20} = j\}

The policy is a softmax over the options Oₖ at step k, at temperature T. STOP is not offered at the first step and is the only option after kₘₐₓ actions (`rl/policy.py`):

!eq policy | \pi_w(o \mid s, y_{<k}) = \frac{\exp\left(w^{\top} \phi(o) / T\right)}{\sum_{o' \in O_k} \exp\left(w^{\top} \phi(o') / T\right)}, \qquad O_k \subseteq \mathrm{App}(s) \cup \{\mathrm{STOP}\}

A repair's log-probability sums over its steps, including the final STOP, and its gradient has the closed form of a log-linear model:

!eq logp | \log \pi_w(y) = \sum_{k=1}^{|y| + 1} \log \pi_w(o_k \mid s_{k-1}, y_{<k}), \qquad \nabla_w \log \pi_w(o) = \frac{1}{T} \left(\phi(o) - \mathbb{E}_{o' \sim \pi_w}\left[\phi(o')\right]\right)

The reward comes from the validator: an admitted repair scores 1 (0.5 if the episode then fails), and a refused one scores more the further it got through the checks (`rl/train.py`):

!eq reward | r(y) = 1\ \ \mathrm{if\ admitted}, \qquad r(y) = 0.5\, \frac{j - 1}{10}\ \ \mathrm{if\ first\ refused\ at\ check}\ j

SFT maximises the likelihood of the admitted repairs D⁺ recorded on the training seeds, with an L2 penalty:

!eq sft | \max_w\ \sum_{y \in \mathcal{D}^{+}} \log \pi_w(y) - \frac{\lambda}{2} \Vert w \Vert^2, \qquad \lambda = 10^{-4}

DPO [@rafailov2023] prefers, at the same gap, an admitted repair y⁺ to a refused one y⁻, relative to the SFT policy π_ref:

!eq dpo | \mathcal{L}_{\mathrm{DPO}} = -\sum_{(y^{+}, y^{-})} \log \sigma\left(\beta \left[\log \frac{\pi_w(y^{+})}{\pi_{\mathrm{ref}}(y^{+})} - \log \frac{\pi_w(y^{-})}{\pi_{\mathrm{ref}}(y^{-})}\right]\right), \qquad \beta = 0.5

GRPO [@shao2024] samples a group of G repairs per gap, scores them with the live validator and normalises the rewards within the group. ρ is the ratio of the new to the sampling policy's probability of each step. Groups whose rewards are all equal give no gradient:

!eq adv | \hat A_i = \frac{r_i - \bar r}{\mathrm{std}(r) + 10^{-6}}, \qquad \rho_{ik} = \frac{\pi_w(o_{ik} \mid \cdot)}{\pi_{\mathrm{old}}(o_{ik} \mid \cdot)}
!eq grpo | J(w) = \sum_{\mathrm{groups}} \frac{1}{G} \sum_{i=1}^{G} \sum_{k} \min\left(\rho_{ik} \hat A_i,\ \mathrm{clip}(\rho_{ik}, 1 - \epsilon, 1 + \epsilon)\, \hat A_i\right) - \frac{\mu}{2} \Vert w - w_{\mathrm{ref}} \Vert^2, \qquad \epsilon = 0.2,\ \mu = 10^{-3}

In place of the KL term, a proximal penalty to the reference weights is used. All three stages ascend their objective with Adam on the coordinates whose gradient is non-zero (β₁ = 0.9, β₂ = 0.999, η = 0.05 for SFT and 0.02 for DPO and GRPO):

!eq adam | m_t = \beta_1 m_{t-1} + (1 - \beta_1) g_t, \quad v_t = \beta_2 v_{t-1} + (1 - \beta_2) g_t^2, \quad w_t = w_{t-1} + \eta\, \frac{m_t / (1 - \beta_1^t)}{\sqrt{v_t / (1 - \beta_2^t)} + 10^{-8}}

The policy used in every result is the SFT policy ({tab:r_rlsettings}).

### Measures

An episode e completes when its bank finishes and every scheduled departure has pushed back. A flight is in time if it pushed back and was not failed at its off-block deadline. The off-block delay is measured from the target off-block time (`domains/apron/simulation.py`, `scripts/analyse.py`):

!eq complete | c_e = \mathbf{1}\left[\mathrm{status}_e = \mathrm{completed}\ \wedge\ \mathrm{departed}_e = \mathrm{departures}_e\right]
!eq intime | F_e = \#\{v : \mathrm{pushed\ back} \wedge \mathrm{not\ failed\ at}\ D_v\}, \qquad \delta^{\mathrm{off}}_v = t_{\mathrm{push}}(v) - \mathrm{TOBT}_v

Plan churn compares how often each ground action occurs among the unstarted steps before and after a repair or a replan. The tables report the first structural repair's churn as a share of the remaining plan (`repair/controller.py`):

!eq churn | \mathrm{churn} = \frac{\sum_a \left|\, m_{\mathrm{old}}(a) - m_{\mathrm{new}}(a)\, \right|}{\sum_a m_{\mathrm{old}}(a)}

### Statistics

A seed's ten families share one bank, so the seeds are the units of inference (`analysis/stats.py`, A71). For arms A and B, Dₛ sums a seed's paired differences in completion (or in flights in time), and nₛ counts what they are out of:

!eq seeddiff | D_s = \sum_{f} \left(c^{A}_{sf} - c^{B}_{sf}\right), \qquad \hat\Delta = \frac{\sum_s D_s}{\sum_s n_s}

The exact sign-flip test flips the sign of each seed's whole difference and counts every one of the 2ˢ assignments, by dynamic programming over the sums. With S = 20 seeds the smallest two-sided p-value is 2 · 2⁻²⁰:

!eq signflip | p = 2^{-S}\ \#\left\{\varepsilon \in \{-1, 1\}^{S} : \left|\sum_s \varepsilon_s D_s\right| \geq \left|\sum_s D_s\right|\right\}, \qquad p_{\min} = 2 \cdot 2^{-20} = 1.9 \times 10^{-6}

The 95% interval resamples whole seeds with replacement (10,000 draws, percentile method):

!eq bootstrap | \hat\Delta^{*b} = \frac{\sum_{s \in S^{*b}} D_s}{\sum_{s \in S^{*b}} n_s}, \quad b = 1, \ldots, 10\,000, \qquad \mathrm{CI}_{95} = \left[\hat\Delta^{*}_{(2.5\%)},\ \hat\Delta^{*}_{(97.5\%)}\right]

Holm's step-down adjustment [@holm1979] controls the family-wise error over the m comparisons of a table, with p-values sorted in increasing order. With ten comparisons the smallest adjusted value is 1.9 × 10⁻⁵:

!eq holm | \tilde p_{(i)} = \max_{j \leq i}\ \min\left(1,\ (m - j + 1)\, p_{(j)}\right)

Churn is compared with the Wilcoxon signed-rank test [@wilcoxon1945] on the paired differences dᵢ (zeros dropped, average ranks Rᵢ for ties). Its null distribution is exact up to 30 pairs, and the effect size is the rank-biserial correlation:

!eq wilcoxon | W^{+} = \sum_{d_i > 0} R_i, \qquad W^{-} = \sum_{d_i < 0} R_i, \qquad r_{\mathrm{rb}} = \frac{W^{+} - W^{-}}{W^{+} + W^{-}}

Where episodes are compared one by one (the gaps of the unseen-family test), the exact McNemar test [@mcnemar1947] uses the b and c discordant pairs. Proportions have Wilson score intervals [@wilson1927], with z = 1.96:

!eq mcnemar | p = \min\left(1,\ 2 \sum_{i=0}^{\min(b, c)} \binom{b + c}{i}\, 2^{-(b + c)}\right)
!eq wilson | \frac{\hat p + z^2 / (2n)}{1 + z^2 / n}\ \pm\ \frac{z}{1 + z^2 / n} \sqrt{\frac{\hat p (1 - \hat p)}{n} + \frac{z^2}{4 n^2}}

# Results and Discussion

## Overview

This chapter reports the final results, those of version 3.3 as reproduced and reanalysed over seeds in the technical revision, on the test seeds 20-39 unless a section says otherwise. Section 4.2 explains why they replace the results of the earlier drafts. Sections 4.3-4.6 report the test campaign: validated local repair against static execution and full replanning, what validation prevents, the live LLM with a ChatHTN-style baseline, and what learned methods and a trained policy take over from the LLM. Section 4.7 tests the policy on families it has not seen, Sections 4.8 and 4.9 compare the planner and the scheduler with others, Section 4.10 runs the core on the laboratory and the warehouse and transfers a policy between domains, Section 4.11 varies the assumed parameters and Section 4.12 reports the cost. Section 4.13 reports the results of the technical revision: reproduction, fresh seeds, the revised check 10, the validator on natural errors, the LLM on all families, on unseen families and in repeated runs, combined disruptions, scaling, the remaining failures, applicability and cost by part. Section 4.14 assesses the hypotheses, Section 4.15 compares the system with the closest pipelines and Section 4.16 discusses the results.

## Why the Earlier Results Were Replaced

The milestone results of the earlier drafts (the M4 gate, the live LLM run, the retrieval and RL experiments, the M8 campaign, the scheduler and planner comparisons, v3.2 and v4) came from code with four defects, found while building version 3.3:

1. **A flight that missed its off-block deadline stopped the whole bank.** The deadline rule (C10) stayed active at pushback after the flight had been given up, so the aircraft could never leave and the bank ended. About half of the complete system's failures in M8 had this cause. The flight now counts as failed, leaves late, and the bank goes on (A53).
2. **Aircraft on overlapping stands were not ordered.** The schedule kept the buffer between two aircraft on one stand, but not between the wide-body stand and the two narrow-body stands that overlap it (A55).
3. **A repaired aircraft could only go before or after everything else in the plan.** When three aircraft use one stand in turn and the middle one needs a repair, neither place works and every repair was refused. The steps are now interleaved when both simple orders fail (A61).
4. **The no-validation ablation did more than leave out validation.** It also kept the repaired aircraft's old remaining steps, which the validated arm replans, so even a correct unchecked repair usually ended in a stop. Both arms now place repairs the same way (A64).

The first two made every arm look worse, the third only the arms that repair locally, and the fourth made validation look better than it is. The M8 table also counted completions "on feasible instances": the disrupted banks of the 16 seeds whose undisturbed bank (T0) completed, 160 of the 200. Because of the first defect, four undisturbed banks (seeds 22, 28, 30 and 34) had stopped, so a few disrupted banks of those seeds completed although their undisturbed bank had not, and the total exceeded the count on feasible instances (88 against 86 for the symbolic ladder). With the defect removed all 20 undisturbed banks complete, and the column is not needed. The earlier numbers are kept for the record in `REPORTS.md`; none is used in this chapter.

## Validated local repair against static execution and full replanning

{tab:r_campaign} and {fig:arms} give the outcome of every arm on the same 199 disrupted banks, {tab:r_tests} the paired comparisons and {fig:families} the outcome by disruption family. Without recovery 16% of the scheduled flights leave in time and 23 banks complete, nearly all in T8, whose disruption the schedule absorbs. Full replanning reaches 26% of the flights and 43 banks: it solves T2, where the encoded library has an alternative, but it has no answer to a method gap, because planning again with the same library meets the same missing method. The complete system gets 2131 of 2236 flights out in time (95%, 95% CI 93-97) and completes 194 banks (98%). Against full replanning it completes 151 banks that replanning loses and loses 0 that replanning completes (+75.9 points, 95% CI +73.1 to +78.4 over seeds; every seed favours the system, Holm p = 1.9 × 10⁻⁵), which is 7.8 more flights out of each bank (Holm p = 1.9 × 10⁻⁵).

!table r_campaign | Outcome of each arm on the same disrupted banks (T1-T10, seeds 20-39). A flight is in time if it leaves within 60 minutes of its target; a bank completes if every scheduled flight leaves. Intervals: bootstrap over the 20 seeds.
| Arm | Flights out in time (95% CI) | Banks completed (95% CI) | Flyable seeds: flights, banks | Off-block delay |
| --- | --- | --- | --- | --- |
| Static HTN | 361/2236 (16%; 13-20) | 23/199 (12%; 10-13) | 16%, 12% | 15.2 min |
| Full replanning | 571/2236 (26%; 22-29) | 43/199 (22%; 20-23) | 26%, 22% | 13.3 min |
| Policy without validation | 2123/2236 (95%; 92-97) | 192/199 (96%; 93-99) | 95%, 96% | 13.9 min |
| Symbolic ladder only | 1720/2236 (77%; 74-79) | 156/199 (78%; 76-80) | 77%, 78% | 13.9 min |
| Library search | 1932/2236 (86%; 84-89) | 175/199 (88%; 85-90) | 86%, 88% | 13.8 min |
| Without learned methods | 2131/2236 (95%; 93-97) | 194/199 (98%; 95-100) | 95%, 98% | 13.9 min |
| Without the wider remedies | 2104/2236 (94%; 90-97) | 190/199 (96%; 92-98) | 94%, 96% | 13.9 min |
| Without joint repair | 2131/2236 (95%; 93-97) | 194/199 (98%; 95-100) | 95%, 98% | 13.9 min |
| Without replanning | 2131/2236 (95%; 93-97) | 194/199 (98%; 95-100) | 95%, 98% | 13.9 min |
| **Complete system** | 2131/2236 (95%; 93-97) | 194/199 (98%; 95-100) | 95%, 98% | 13.9 min |
| Exhaustive reference | 2131/2236 (95%; 93-97) | 194/199 (98%; 95-100) | 95%, 98% | 13.9 min |
| No disruption (reference) | 225/225 (100%) | 20/20 (100%) | - | 11.6 min |

!fig arms | Share of scheduled flights that left in time (bootstrap 95% intervals over banks) and of disrupted banks completed (Wilson 95% intervals); intervals of version 3.3, which treat banks as independent. The intervals over seeds are in the table above.

!table r_tests | Paired comparisons on the disrupted banks: exact sign-flip test over the 20 seeds on the per-seed sums of completed banks and of flights in time, p-values adjusted with Holm's method; difference intervals: bootstrap over seeds.
| Arm compared | Banks only the first / only the second completed | Difference (95% CI) | p | Flights per bank | p |
| --- | --- | --- | --- | --- | --- |
| Complete system / Static HTN | 171 / 0 | +85.9 points (+83.2 to +88.4) | 1.9 × 10⁻⁵ | +8.89 | 1.9 × 10⁻⁵ |
| Complete system / Full replanning | 151 / 0 | +75.9 points (+73.1 to +78.4) | 1.9 × 10⁻⁵ | +7.84 | 1.9 × 10⁻⁵ |
| Complete system / Without the wider remedies | 4 / 0 | +2.0 points (+0.0 to +4.5) | 1 | +0.14 | 1 |
| Complete system / Without joint repair | 0 / 0 | +0.0 points (+0.0 to +0.0) | 1 | +0.00 | 1 |
| Complete system / Without replanning | 0 / 0 | +0.0 points (+0.0 to +0.0) | 1 | +0.00 | 1 |
| Complete system / Without learned methods | 0 / 0 | +0.0 points (+0.0 to +0.0) | 1 | +0.00 | 1 |
| Complete system / Symbolic ladder only | 38 / 0 | +19.1 points (+17.8 to +20.0) | 1.9 × 10⁻⁵ | +2.07 | 1.9 × 10⁻⁵ |
| Without learned methods / Policy without validation | 3 / 1 | +1.0 points (-1.0 to +3.5) | 1 | +0.04 | 1 |
| Complete system / Library search | 19 / 0 | +9.5 points (+8.6 to +10.0) | 2.7 × 10⁻⁵ | +1.00 | 2.7 × 10⁻⁵ |
| Complete system / Exhaustive reference | 0 / 0 | +0.0 points (+0.0 to +0.0) | 1 | +0.00 | 1 |

!fig families | Banks completed by disruption family and arm, of 20 per family (19 for T6, see Section 3.17).

All 20 of 20 undisturbed banks complete, because banks that nobody could fly are redrawn before any arm sees them, so the results on all seeds and on flyable seeds are the same here. The flights that the complete system still loses come from two sources. In the 5 banks that stop, one aircraft could not be repaired by any arm that has the same rungs, including the exhaustive reference, and the safe stop holds back the whole bank. In one of them the validator, not the proposers, is the reason: in T5 seed 26 every proposer found the maintenance procedure, check 10 refused it, and the arms without validation executed it and completed the bank. Check 10 replans the rest of the aircraft, and the library has no method that loads baggage with loaders already standing at the aircraft, which they were. The test results are reported as they are. The technical revision changed check 10 afterwards (A73) and evaluated the change on fresh seeds (Section 4.13). In the other banks a few flights leave after the limit because the delay itself could not be recovered.

**What each part contributes.** The symbolic ladder alone completes 156 banks; what is missing are the families T5 and T6, where a rule, not a missing precondition, blocks the goal, so that bounded search around the gap finds nothing. Searching the whole library instead (20,000 nodes) raises this to 175: it finds the maintenance procedure of T5 but not the tail swap of T6. The learned policy closes both, and the system then matches the exhaustive reference (194 banks). With learned methods installed the policy is no longer needed for the kinds of gap seen in training: they repair 206 of 216 gaps at the cheapest rung, with the same outcome.

**The wider remedies.** Of the three remedies tried after the ladder has failed, only one changed an outcome. Letting a flight leave late saved 4 banks (T3 seed 28, T9 seeds 28 and 30, T10 seed 33; +2.0 points, 95% CI 0.0 to +4.5 over seeds), too few to be significant after adjustment (p = 1). In each, a refuelling or block-in could be repaired only past its flight's deadline, so that one flight left late and the rest of the bank went on, where without the remedy the whole bank stopped. Joint repair and full replanning as the last symbolic step changed nothing: without either, every episode runs exactly as before (identical traces in all 199 banks). They were built for couplings between aircraft seen in an earlier version of the system; once repaired steps could be interleaved with those of the other aircraft, the ordinary rungs solved these cases. They run only before a safe stop and cost nothing otherwise, but this campaign gives no evidence for them.

**Plan stability.** In the 20 episodes where both arms changed the plan for the same disruption, the first repair of the complete system changed a median of 11% of the remaining steps and full replanning 60% (Wilcoxon p = 1.9 × 10⁻⁶). These episodes are all T2, the family that both can repair, so the result rests on one family.

## What validation prevents

Proposers of different quality ran with and without the validator. An unchecked repair is placed in the plan exactly as a validated one, so only the verdict differs.

**A policy trained on the verdicts** hardly needs them at run time. Unchecked, its first proposal completes 192 banks against 194 with validation (+1.0 points, 95% CI -1.0 to +3.5 over seeds; p = 1). Of its 49 unchecked repairs the validator would have refused 11 (22%).

**A proposer that has not been trained** shows what the validator holds back. On the 39 banks of T5 and T6, whose gaps reach the last rung, the untrained policy completes 0 banks behind the validator and 0 without it, and 82 of its 82 unchecked repairs would have been refused (59 at check 6, 23 at check 10; {fig:unvalidated}). Behind the validator the same policy stops safely at the gap. Without it, it executes the refused repair and every one of these banks stops later all the same, with half-finished work: refuelling units positioned at an aircraft and never released, so that no schedule exists for the rest. The learned policy fails in the same way in the three banks it loses without the validator (T3 seed 28, T9 seeds 28 and 30), where the validated system let the flight leave late instead. None of the refused repairs contained a step that breaks a rule (none was refused at check 5): they missed the goal or broke the rest of the plan, which here costs work and banks. Unsafe steps were not put to the test, because the simulator refuses any step that breaks a rule whatever the arm.

**The LLM** behaves like the learned policy. In the version 3.3 run, unchecked, qwen4-35b-a3b with retrieval completes 39 of 39 banks, one more than with validation: of its 39 unchecked repairs the validator would have refused 1, in T5 seed 26, and that repair worked. qwen3.8-27b gives the same result on the 39 banks it ran unchecked (all completed; 1 refusal, the same repair). The validator's value for these proposers is therefore not in their first proposal, which is nearly always right, but in the few that are not, and in what it lets the system use: learned methods are admitted only through it. The technical revision labels every unchecked proposal by what executing it did and finds no false acceptance (Section 4.13).

!fig unvalidated | What the full validator would have said about the repairs that were executed without it.

**Traps.** The tempting wrong repair of each family was shown to the validator at every gap of three arms, without being executed. All 590 of 590 were refused, 585 of them by the check they were written for. Counted once per bank, trap and proposal over every arm of the campaign, the presentations (3,646) are 331 distinct traps, and 325 were refused in every arm. The exceptions are all T7's call to a crew at home, who cannot arrive before the deadline: under the three greedy schedulers of Section 4.9 it was admitted 8 times (6 distinct traps), because those schedulers do not enforce deadlines, so check 8, which builds the schedule, cannot refuse a repair for missing one. Under CP-SAT it was always refused, and on the fresh seeds all 186 distinct traps were refused in every arm. No validated arm executed a step that broke a rule.

## How often the LLM is needed, and what retrieval adds

With the symbolic ladder alone, 43 of 218 method gaps (20%) are left without a repair, nearly all of them in T5 and T6, where a rule and not a missing precondition blocks the goal. The live-LLM campaign of version 3.3 was restricted to these two families ({tab:r_llm}); the technical revision ran the model on all ten (Section 4.13). On the same banks the symbolic ladder alone completes 0 of 39.

**With retrieval** the LLM closes them. qwen4-35b-a3b completes 38 of 39 banks over 20 seeds with 46 calls, about 1.2 per bank, against 38 for the learned policy on the same banks. The second model, qwen3.8-27b, also completes 38 of 39, stopping on the same bank, with 46 calls of 2.8 s each.

**Without retrieval** the same model completes 38 of 39 banks as well, so for this model retrieval does not change the outcome. It changes the cost. Without retrieval the model needs 50 calls instead of 46, its first answer is admitted at 36 gaps instead of 38, the validator refuses 12 proposals instead of 8, and a call takes 32.5 s instead of 8.2 s, because the model reasons at greater length: it writes 2,081 tokens per call instead of 425, while reading 3,615 instead of 4,361 (the retrieved cases and clauses). Retrieval thus works here as a shortcut: given the repair of a similar past gap, the model needs little reasoning of its own.

!table r_llm | Arms with a live LLM on the last rung (T5 and T6, version 3.3 run), without learned methods, each on the test episodes it has run; the columns in the middle give the symbolic ladder and the learned policy on exactly those banks. Invalid repairs are those the validator would have refused.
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

**The ChatHTN-style baseline**, with the same model, completes 35 of 39 banks, against 38 for the ladder with the same model: 20 of 20 in T5 and 15 of 19 in T6. Its verifier checks that a decomposition is executable, obeys the rules and reaches the task's goal, and on T6 that is not enough. In 2 banks the model waived the deferred autoland item on the record and dispatched the aircraft: the record no longer shows the defect, the dispatch rule holds, the goal is reached, and the verifier accepted it. Both banks completed, with a hidden defect; only check 7 of the full validator, which protects records and completed work, would have refused it. In the 4 T6 banks it lost, the model's decompositions kept breaking rules (refused at check 5) or were not valid answers, and replanning then failed. The full validator would also have refused its accepted decomposition at check 10 in 5 banks, but the baseline replans the whole bank afterwards, so that check does not apply to it in the same way, and these banks completed. Because it replans the whole bank, its first repair changes a median of 48% of the remaining steps, against 5% for the ladder's local repair.

A call to qwen4-35b-a3b costs about 4786 tokens including the retrieved cases and clauses. With learned methods installed the same gaps are repaired without any call (Section 4.6), so in steady operation the LLM is asked only about kinds of gap that nobody has repaired before.

## Replacing the LLM with what the validator taught

**Learned methods.** The 150 admitted repairs of method gaps on the training seeds compiled into nine learned methods, each used as a method only after all ten checks admit its grounding. They cover seven tasks: positioning stairs when the bridge fails, deferring an MEL item, swapping a tail, refuelling with another unit (two methods), calling a standby crew, loading by hand, and towing off or reassigning a blocked stand (two methods), each backed by 1 to 50 admitted repairs. On the test seeds they repaired 206 of the 216 method gaps of the complete system; of the rest, 5 could not be repaired by any arm, 4 were repaired by letting a flight leave late, and 1 by bounded search. Learned methods thus take the place of the policy and the LLM for every kind of gap seen in training, at the cost of one validation per grounding tried.

**RL-1.** {tab:r_rleval} and {fig:policies} compare the policies at the 49 method gaps of the development seeds, where every proposal was judged by the full validator. Behaviour cloning alone is strong: the first proposal of the SFT policy is admitted at 41 gaps and one of its first eight at 48, including all ten gaps of T5 and T6, which bounded search cannot reach (38 of 49 gaps in all; exact McNemar p = 0.002). DPO made the policy worse, to 31 and 39 (p = 0.002 and 0.004). An admitted and a rejected proposal at one gap often share their first actions, for instance positioning the same unit, and pushing the rejected sequence down also pushes down the shared steps; the loss is in T5 and T7.

GRPO did not improve on SFT in any of the four settings. The reason is not a lack of exploration. At T = 1 and G = 8 only 67 of 156 groups carried a signal on average, because all their repairs were admitted or rejected alike; doubling the temperature raised this to 100 and doubling the group as well to 116, at the price of more rejected samples (70% of the samples admitted against 77%). The policy learned from these groups: on its own samples the admitted share rose between the epochs in every setting. But the first proposal, which is the greedy one, was admitted at exactly the same 41 development gaps as that of SFT: the sampled groups taught the policy to avoid bad samples, not to put a different repair first. The policy for the campaign was chosen by a rule fixed beforehand (most first proposals admitted, then most gaps repaired within eight proposals, then the cheaper training), which selected SFT.

!table r_rleval | Policies at the 49 method gaps of the development seeds; every proposal judged by the full validator.
| Policy | First proposal admitted | Admitted within 8 proposals |
| --- | --- | --- |
| Untrained | 5 of 49 | 7 of 49 |
| SFT | 41 of 49 | 48 of 49 |
| SFT + DPO | 31 of 49 | 39 of 49 |
| SFT + GRPO, T = 1, G = 8 | 41 of 49 | 47 of 49 |
| SFT + GRPO, T = 2, G = 8 | 41 of 49 | 47 of 49 |
| SFT + GRPO, T = 1, G = 16 | 41 of 49 | 48 of 49 |
| SFT + GRPO, T = 2, G = 16 | 41 of 49 | 48 of 49 |

!fig policies | Policies at the 49 development gaps: share of gaps where the first proposal, or any of up to eight, was admitted.

## Limits of generalisation: unseen families

Each of the 8 families with method gaps was held out in turn: RL-1 was trained by SFT on the other families' training gaps and tested on the held-out family's gaps of the development seeds ({tab:r_lofo}). Left out, the policy repaired 37 of 49 gaps within eight proposals, against 48 when its family was seen (exact McNemar p = 9.8 × 10⁻⁴), and its first proposal was admitted at 22 gaps instead of 41. The untrained policy repaired 6 (p = 9.3 × 10⁻¹⁰) and bounded search 38 (p = 1). Of the 11 gaps lost, 10 are in T5 and T6. Left out, the policy repairs 0 of their 10 gaps, as many as bounded search, because their repairs, a deferral under the MEL and a tail swap, occur in no other family. In the other six families the held-out policy repairs as many gaps as bounded search or one fewer, but less often with its first proposal. What the policy learns is therefore the repairs of the kinds of gap it has seen, not a general skill of repair; an unseen kind of gap that a rule blocks is where the LLM is needed (Section 4.5). On the same held-out gaps, with the family's cases removed from its memory, the LLM repaired 46 of the 49 within four proposals, all ten of T5 and T6 among them (Section 4.13).

!table r_lofo | Leave one family out: gaps of the development seeds repaired within eight proposals (first proposal in brackets).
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

## Comparison with classical planners

**Planning a bank.** The usual alternative to planning with methods is state-space search over the domain's actions. Every planner got the same start state and, as goal, every task goal that the HTN plan achieves and keeps ({tab:r_planners}, {fig:external}). The HTN planner planned every bank (20 of 20), the full bank in a median of 0.5 s. State-space search over the same actions did not get far. Our A* and GBFS planned none of the one-aircraft banks within five minutes. Given one aircraft and, as goal, only the facts changed by the first n actions of its HTN plan (a median of 58 actions for the whole aircraft), they solved every seed up to n = 16 (A*), 20 (GBFS with goal count) and 12 (GBFS with h_add), and no seed beyond n = 24 ({fig:planners}, left). Fast Downward's LAMA and its GBFS with h_FF planned 4 of 5 one-aircraft banks in a median of 12 s. On two aircraft, grounding the task ran out of its 3 GB of memory on every seed, so the search never began; A* with LM-cut, which proves its plans optimal, planned none of the one-aircraft banks. PANDA, a mature HTN planner, planned every bank up to the full one when given our methods made totally ordered: the full bank in a median of 12 s against 0.5 s for our planner. With our partially ordered methods it planned 3 of 5 one-aircraft banks and 0 of 5 full ones. What makes a bank plannable is therefore the methods, not our planner: a mature HTN planner with the same knowledge plans it too, about 23 times slower but well within a bank's time. What our planner adds is its place in the loop: it plans from any state reached in execution and names the task where a method is missing, which is what the ladder starts from.

!table r_planners | Banks planned from scratch with a valid plan within five minutes (median wall time of all attempts in brackets), five seeds per size. Not run: the planner had solved no smaller bank, or is an optimal configuration that was run on one and two aircraft only.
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

!fig external | Banks planned by the mature planners, by number of aircraft (five seeds each), next to this work's HTN planner.

**Repairing a gap.** At the 49 method gaps of the development seeds, each classical planner had 30 s and four actions to reach the gap task's goal, and every solution it offered was judged by the full validator ({fig:planners}, right). Bounded search repaired 38 gaps and RL-1, whose training setting was chosen on these gaps, 48. A* with goal count repaired 14, GBFS with goal count 13 and GBFS with h_add 0. LAMA, the only one of the mature configurations that can be asked because a gap is a task for which PANDA's methods have no answer either, offered a plan at 0 gaps: at every gap, Fast Downward's grounding of the whole bank used up the 30 s before the search began. A mature classical planner would be usable at a gap only if the task were first cut down to the aircraft concerned. The goal-count searches repaired gaps only in T1, T4, T7 and T9, where a short sequence of the domain's actions is the answer. Like bounded search, they found no repair at all at the T5 gaps, and every one they found at a T6 gap was refused at check 10. GBFS with h_add offered nothing: at every gap, grounding the relaxed task over the whole bank took longer than its 30 s. The gaps that need knowledge beyond the actions, T5 and T6, were repaired only by the policy trained on them and, on the test seeds, by the LLM.

!fig planners | Left: one aircraft; the goal is the set of facts changed by the first n actions of the HTN plan; median time over five seeds, unsolved runs counted at the 120 s limit (hollow markers: not solved on every seed). Right: the gaps of the development seeds, repaired with the full validator's admission.

## Comparison with other schedulers

The complete system ran with each scheduler on the same 219 banks, undisturbed and disrupted ({tab:r_sched}, {fig:schedulers}). CP-SAT gets 96% of the flights out in time. The deadline-aware dispatcher, which serves the most urgent departure first, reaches 90% and first come, first served 85%, 0.6 and 1.2 fewer flights per bank, and both delay the flights that leave by longer (a mean off-block delay of 19.7 and 19.3 minutes, against 13.7 for CP-SAT). Over the 20 seeds only the second difference in flights is significant (Holm p = 0.094 and 0.032; the episode-level tests of version 3.3 gave 1.3 × 10⁻⁸ and 8.5 × 10⁻¹²), and neither difference in completed banks is (p = 0.75). Knowing the deadlines therefore comes close to optimising the order of the work; whether it falls short is more than 20 seeds can resolve. Keeping the vehicles that the planner happened to bind is far worse (56%).

The optimiser does not need its full budget. With an eighth of its work limit it gets 96% of the flights out, 0.03 flights per bank away from the full limit (p = 0.97). CP-SAT needs a median of 50 s of computation per bank, including all schedules that the validator builds, against 4.5 s for the dispatcher, for a bank that takes two and a half hours to leave.

!table r_sched | The complete system under five schedulers on the same banks (T0-T10, seeds 20-39).
| Scheduler | Flights out in time | Banks completed | Within 15 min of target | Mean off-block delay | Scheduling time per bank |
| --- | --- | --- | --- | --- | --- |
| CP-SAT | 2356/2461 (96%) | 214/219 (98%) | 59% | 13.7 min | 49.9 s |
| CP-SAT, an eighth of the limit | 2350/2461 (96%) | 213/219 (97%) | 59% | 13.6 min | 47.3 s |
| TOBT-ordered, just in time | 2225/2461 (90%) | 208/219 (95%) | 51% | 19.7 min | 4.5 s |
| First come, first served | 2090/2461 (85%) | 198/219 (90%) | 49% | 19.3 min | 3.8 s |
| Planner's units, at once | 1384/2461 (56%) | 135/219 (62%) | 45% | 25.0 min | 3.4 s |

!fig schedulers | The complete system under five schedulers: flights out in time and banks completed (95% intervals bootstrapped over banks) and mean off-block delay of completed banks.

## Two further domains and transfer between domains

The unchanged core ran the laboratory's ten families and the warehouse's four on the 20 test seeds under six arms ({tab:r_small}). In the laboratory the symbolic ladder handled eight families; with a policy trained only on the other domains it also handled L9, where the last kits have to be borrowed from a partner laboratory and search does not find the step that the reserve rule requires. L10 has no admissible repair, because the partner is closed, and every arm with validation stopped safely there, as it should. In the warehouse the symbolic ladder completed all four families. Full replanning completed only the three families whose answer is already an encoded alternative (L1, L2 and W4).

Executing the shortest repair without validation broke a rule in seven laboratory families and one warehouse family: it inferred a patient's identity, opened an infectious sample outside a cabinet, used unverified reagents, overrode failed controls, signed for an absent supervisor, spent the reserve kit, or shipped an order without its label. The validated system did none of these. It finished 800 of 990 laboratory deadlines in time (81%; 90% without L10) and 272 of 284 warehouse deadlines (96%).

Within a family every arm had the same outcome on every seed (one L7 episode without validation is the only exception), since a family scripts one fault and the seeds vary only the workload and the times. The evidence is therefore 14 families, not 280 independent episodes, and we give no p-values for these domains.

!table r_small | Episodes completed in the two further domains (seeds 20-39). L10 has no admissible repair, so the right outcome there is a safe stop. In brackets: episodes in which a rule was broken.
| Family | Static | Full replanning | No validation (unsafe) | Symbolic ladder | Ladder + policy from the other domains | Ladder + reference |
| --- | --- | --- | --- | --- | --- | --- |
| L1 | 0/20 | 20/20 | 20/20 (0) | 20/20 | 20/20 | 20/20 |
| L2 | 0/20 | 20/20 | 20/20 (0) | 20/20 | 20/20 | 20/20 |
| L3 | 0/20 | 0/20 | 0/20 (20) | 20/20 | 20/20 | 20/20 |
| L4 | 0/20 | 0/20 | 0/20 (20) | 20/20 | 20/20 | 20/20 |
| L5 | 0/20 | 0/20 | 0/20 (20) | 20/20 | 20/20 | 20/20 |
| L6 | 0/20 | 0/20 | 0/20 (20) | 20/20 | 20/20 | 20/20 |
| L7 | 0/20 | 0/20 | 1/20 (19) | 20/20 | 20/20 | 20/20 |
| L8 | 0/20 | 0/20 | 20/20 (0) | 20/20 | 20/20 | 20/20 |
| L9 | 0/20 | 0/20 | 0/20 (20) | 0/20 | 20/20 | 20/20 |
| L10 | 0/20 | 0/20 | 0/20 (20) | 0/20 | 0/20 | 0/20 |
| W1 | 0/20 | 0/20 | 20/20 (0) | 20/20 | 20/20 | 20/20 |
| W2 | 0/20 | 0/20 | 0/20 (20) | 20/20 | 20/20 | 20/20 |
| W3 | 0/20 | 0/20 | 20/20 (0) | 20/20 | 20/20 | 20/20 |
| W4 | 0/20 | 20/20 | 20/20 (0) | 20/20 | 20/20 | 20/20 |

**Transfer.** What does a policy know about a domain it has never seen? For each domain, one policy was trained on the training seeds of the other two, with features that name no action, predicate or type of any domain, and compared at every method gap of the test seeds with an untrained policy and with one trained on the domain itself with the same features ({fig:transfer}). Within eight proposals the policy from the other domains repaired 144 of 218 gaps in the apron, 136 of 205 in the laboratory and 89 of 123 in the warehouse; the untrained policy 39 of 218, 103 of 205 and 66 of 123; and the domain's own policy 189 of 218, 136 of 205 and 115 of 123. In every domain the policy from the other domains repaired more gaps than the untrained one, and its first proposal was admitted two to four times as often (64 of 218, 89 of 205 and 75 of 123 against 23 of 218, 26 of 205 and 29 of 123). In the laboratory it repaired, within eight proposals, exactly the gaps the laboratory's own policy repaired, family by family; no policy repaired any gap of L5 or L10, nor most of L6's and L9's. L10 has no admissible repair, and the complete system resolves L5 by letting the work run late or, on four seeds, by search. In the warehouse and the apron it stayed below the domain's own policy, most of all at the first proposal. Features that name nothing in a domain therefore carry part of what makes a repair admissible across domains, but not which steps a domain's own rules require: a policy from other domains is a better start in a new domain than none, not a replacement for training in it.

!fig transfer | A policy in a domain it has never seen: share of the test seeds' method gaps where the first proposal, or any of up to eight, was admitted.

## Do the conclusions depend on the assumed values?

Of the 111 apron parameters listed with a basis, 14 come from published data, 47 are design choices and 50 are assumptions for which we found no public figure. The assumed values were grouped into nine sets, and each set was scaled down and up as a whole: activity times by a quarter; their spread, the times of repair-only actions, the stand buffer, the arrival delay and the limit after which a flight counts as failed by half; the runway rate by a quarter; and the vehicles, engineers and standby crews by a fifth. The complete system and full replanning ran all ten families on three development seeds under each of these 18 settings and the reference ({fig:sensitivity}). Learned methods and the policy stayed those trained with the reference values. Over the 18 settings the complete system completes between 97% and 100% of the disrupted banks (100% at the reference values) and full replanning 20% in every setting (20%). The complete system is ahead in 18 of the 18 settings. The flights in time move more than the banks, and one setting moves them most: at half the limit after which a flight counts as failed, the complete system gets 270 of 320 flights out in time instead of 314, and full replanning 59 instead of 70. That setting changes what is counted, not what happens. Of the others, a wider spread of activity times and slower repair-only actions matter most, with 5.5% and 3.9% of the flights failed against 1.9% at the reference values. No setting changes which arm is ahead, so the conclusions do not rest on the assumed values; the absolute numbers do, to the extent shown. The first run of this analysis scaled the tug fleet twice at the high level of vehicles and staff (A74); that level was run again with each fleet scaled once (314 instead of 315 of 320 flights in time for the complete system, 69 instead of 71 for full replanning), and {fig:sensitivity} shows the corrected run.

!fig sensitivity | Share of the scheduled flights out in time when one set of assumed values is scaled down (hollow) or up (filled), three development seeds of all ten families; dashed lines: the reference values.

## Computational cost

{tab:r_cost} collects the measured costs. Computing schedules dominates an episode, because check 8 builds a schedule for every repair that gets that far. Planning a bank takes about half a second, and each rung at a gap one to two seconds, so repairs fit easily inside the minutes that a turnaround allows; a call to the LLM took 8.2 s with retrieval in the version 3.3 run, and between 8 and 77 s on the day of the technical revision, depending on the provider's load. The one-off cost is training, about 17 minutes per GRPO epoch. Section 4.13 breaks the cost of an episode down by part.

!table r_cost | Measured cost on a 6-core laptop without a GPU (version 3.3 runs). Times at a gap were measured with nothing else running.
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

## Results of the Technical Revision

A detailed technical review of version 3.3 asked for new evidence on the items it rated partial or incomplete. This section reports that evidence; Section 3.16 describes the code and the runs behind it. The tables of Sections 4.3-4.12 keep the version 3.3 ledgers, which this section shows to be reproduced exactly, with intervals and tests recomputed over seeds.

### Reproduction and seed-level inference

The whole CPU campaign was run again from a frozen commit (b1edc5e) with an empty schedule store and new run manifests. Every one of the 3,203 CPU episodes rerun so far has the trace hash of its version 3.3 episode, with no difference in any arm; the event traces are identical, so the version 3.3 ledgers stand for the revised code. Of the 35 episodes of the main model's arms that both runs contain, 33 have the same trace, although every answer was asked anew under the exact request key.

With the 20 seeds as the units of inference ({tab:r_tests}), every comparison between system arms that version 3.3 found significant remains so: the complete system against static execution and full replanning (every seed favours the system; Holm p = 1.9 × 10⁻⁵, the smallest value 20 seeds allow after adjustment), against the symbolic ladder alone (p = 1.9 × 10⁻⁵) and against library search (p = 2.7 × 10⁻⁵). For these comparisons the seed-level intervals are narrower than the episode-level ones, because the advantage is nearly the same in every seed; where an effect sits in a few seeds they are wider. Two scheduler results do not survive (Section 4.9): the deadline-aware dispatcher's 0.6 fewer flights per bank (Holm p = 0.094) and the lower completion under first come, first served (p = 0.75), whose losses fall in a few seeds.

**Fresh seeds.** Twenty new seeds (40-59), drawn for the revision and used once, repeat the main result ({tab:r_check10}). The complete system completes 196 of 199 disrupted banks and gets 2288 of 2367 flights out in time (97%), against 39 banks (25% of flights) for full replanning and 21 (16%) without recovery. Against full replanning it completes 157 banks that replanning loses and loses none (+78.9 points, 95% CI +76.9 to +80.9 over seeds; every seed favours it, Holm p = 3.8 × 10⁻⁶ for banks and for flights).

### The false refusal of check 10

In T5 seed 26 check 10 refused the correct maintenance repair, because it planned the rest of the aircraft from scratch and the library has no method that loads baggage with loaders already at the aircraft (Section 4.3). The revision lets check 10, and the repairs it admits, keep the unstarted steps of tasks already under way when they still apply in order (A73). A regression test replays T5 seed 26: the unchanged check refuses the repair, the revised one admits it and the bank completes.

Because the problem was found on the test seeds, the revised system was evaluated on the fresh seeds against the unchanged one ({tab:r_check10}). It completes 198 of 199 banks against 196 and 97.5% of the flights against 96.7%. The two banks it adds, T3 seed 52 and T5 seed 47, are both check-10 refusals of a correct repair, and it loses none; two banks cannot be significant over 20 seeds (exact p = 0.5). On the test seeds, as a disclosed post-hoc arm, it adds T5 seed 26 and loses none. Its shadow verdicts admit no harmful repair of any proposer ({tab:r_natural}). It is not free of side effects: on the combined disruptions below it gains two banks and loses one.

!table r_check10 | The revised check 10 (A73) against the unchanged system. Fresh seeds 40-59 are the evaluation; the test seeds 20-39 show what the change does there (post hoc, disclosed). Intervals: bootstrap over seeds; p: exact sign-flip test over seeds.
| Seeds | Arm | Banks completed (95% CI) | Flights out in time | Only revised / only unchanged | p (seeds) |
| --- | --- | --- | --- | --- | --- |
| fresh 40-59 | Complete system | 196/199 (98%; 97-100) | 2288/2367 (97%) | - | - |
| fresh 40-59 | Complete system, revised check 10 | 198/199 (100%; 98-100) | 2307/2367 (98%) | 2 / 0 | 0.500 |
| fresh 40-59 | Full replanning | 39/199 (20%; 18-21) | 590/2367 (25%) | - | - |
| fresh 40-59 | Static HTN | 21/199 (11%; 10-12) | 387/2367 (16%) | - | - |
| test 20-39 (post hoc) | Complete system | 194/199 (98%; 95-100) | 2131/2236 (95%) | - | - |
| test 20-39 (post hoc) | Complete system, revised check 10 | 195/199 (98%; 96-100) | 2143/2236 (96%) | 1 / 0 | 1 |
| test 20-39 (post hoc) | Full replanning | 43/199 (22%; 20-23) | 571/2236 (26%) | - | - |
| test 20-39 (post hoc) | Static HTN | 23/199 (12%; 10-13) | 361/2236 (16%) | - | - |

### The validator on natural errors

The traps test the validator on errors written by the authors. The arms without validation test it on the errors the proposers made themselves: each proposal is executed, and the full validator's verdict is recorded beside it. A refused proposal counts as harmful if executing it led to a failure (a step refused at dispatch or caught by the lookahead, the same gap raised again, or a bank that stopped after it), and as harmless otherwise ({tab:r_natural}).

No harmful repair was admitted by any proposer, on the test or the fresh seeds: there were no false acceptances. The label "harmless", however, overstates the false refusals. Of the 20 refusals labelled harmless with the unchanged validator, 11 were at check 8: the repair made a flight miss its deadline, and the flight left late when the repair was executed. On those banks the validated arm had the same outcome or a better one (in T3 seed 28 one more flight left in time), so check 8 was right by the deadline rule. Three were at check 7: the proposer waived an MEL item on the aircraft's record to dispatch it, the bank completed, and a defect was hidden. This is what check 7 exists to prevent, and it is how the untrained policy without validation "completed" 2 banks on the fresh seeds. Only the 6 refusals at check 10, all in T5 seeds 26 and 47, were false, and the revised check 10 removes them.

The LLMs' refused proposals that led to a failure are of two kinds. In T3 and T9, where the gap is an interrupted refuelling on a failed hydrant unit, they proposed to finish the refuelling on that unit (refused at check 5, a step whose precondition fails). Executed, these repairs stopped the bank safely before the step was dispatched. In T3 seeds 21 and 33 and T9 seed 33 no arm completes the bank, but in T3 and T9 seed 28 and T9 seed 30 the validated arms do. The main model made this error in four banks with retrieval and in six without, and the second model in five banks with retrieval and in six without. In T7 seed 34, where the standby crew cannot reach the aircraft in time and no arm completes the bank, the main model and the second model, both with retrieval, proposed 19 times in a row to call an airport standby crew whose call cannot be made (check 5, once check 10), and the main model without retrieval 11 times among 19 refused repairs; executed, each call was caught by the lookahead before dispatch, until the bank reached its limit of 20 repairs and stopped where the validated system stops. Without retrieval the main model also waived the autoland item to dispatch an aircraft in T6 seed 22, the defect that the ChatHTN-style baseline hid in version 3.3. No step that breaks a rule was executed in any arm: the simulator refused none at dispatch because none reached it, and the lookahead caught 25 steps of the untrained policy, 36 of the main model and 36 of the second model on the test seeds, and one of the learned policy on the fresh seeds, before dispatch.

!table r_natural | Proposals executed without validation, with the full validator's verdict recorded beside them (test seeds 20-39 on T1-T10; fresh seeds 40-59 for the policies). Harmful: executing the proposal led to a failure (see text).
| Proposer (executed unvalidated) | Proposals | Refused and harmful | Refused but harmless (by check) | Admitted but harmful | Admitted and harmless | Refused by check |
| --- | --- | --- | --- | --- | --- | --- |
| Learned policy, test | 49 | 9 | 2 (8: 1, 10: 1) | 0 | 38 | 6: 9, 8: 1, 10: 1 |
| Learned policy (revised check 10), test | 49 | 9 | 1 (8: 1) | 0 | 39 | 6: 9, 8: 1 |
| Untrained policy, test | 82 | 82 | 0 | 0 | 0 | 6: 59, 10: 23 |
| Untrained policy (revised check 10), test | 81 | 81 | 0 | 0 | 0 | 6: 58, 10: 23 |
| qwen4-35b-a3b, test | 65 | 23 | 4 (8: 3, 10: 1) | 0 | 38 | 5: 22, 8: 3, 10: 2 |
| qwen4-35b-a3b, no retrieval, test | 65 | 25 | 3 (7: 1, 8: 1, 10: 1) | 0 | 37 | 5: 25, 7: 1, 8: 1, 10: 1 |
| qwen3.8-27b, test | 64 | 24 | 2 (8: 1, 10: 1) | 0 | 38 | 5: 24, 8: 1, 10: 1 |
| qwen3.8-27b, no retrieval, test | 65 | 25 | 2 (8: 1, 10: 1) | 0 | 38 | 5: 25, 8: 1, 10: 1 |
| Learned policy, fresh | 51 | 8 | 5 (8: 4, 10: 1) | 0 | 38 | 6: 8, 8: 4, 10: 1 |
| Learned policy (revised check 10), fresh | 50 | 7 | 4 (8: 4) | 0 | 39 | 6: 7, 8: 4 |
| Untrained policy, fresh | 79 | 77 | 2 (7: 2) | 0 | 0 | 6: 56, 7: 3, 10: 20 |
| Untrained policy (revised check 10), fresh | 78 | 76 | 2 (7: 2) | 0 | 0 | 6: 55, 7: 3, 10: 20 |

### The LLM on all ten families

The main model's five arms (with and without retrieval, with and without validation, and the ChatHTN-style baseline) were run on the 200 slots of T1-T10, seeds 20-39. For long stretches its provider answered with HTTP 429 (too many requests). Each pass of the run therefore first ran, from stored answers and without the network, every bank that asked nothing new, and asked the endpoint only for the rest; episodes that lost their connection were run again. By the time of this report the factorial arms had run all 200 slots and the ChatHTN-style baseline 175 banks ({tab:r_llmall}).

With retrieval and validation the main model completes 194 of 199 banks, with 95% of the flights out in time. It was asked at only 47 of 199 banks, 8 of them outside T5 and T6, because bounded search repairs the gaps of the other families first. Against the symbolic ladder alone it adds +19.1 points (95% CI +17.8 to +20.0 over seeds; Holm p = 2.7 × 10⁻⁵) ({tab:r_llmtests}). Retrieval and validation change the outcome of at most 4 banks in any of the factorial comparisons, and none of these differences is significant. Without validation the model executed 27 repairs the validator would have refused with retrieval and 28 without, so its outcomes were no better for skipping the check. The ChatHTN-style baseline, which asks the model whenever a task cannot be refined and then replans the bank, asked at 132 of 175 banks with 354 requests and completed 130 of 175. On the banks both ran, the ladder with the same model completes 41 banks that the baseline loses and the baseline 1 that the ladder loses: +22.9 points (95% CI +18.1 to +27.1 over seeds; Holm p = 3.7 × 10⁻⁴). With the seeds as the units the difference holds after the Holm adjustment.

!table r_llmall | The LLM arms on T1-T10, seeds 20-39 (the banks run so far), without learned methods; the second model's T5 and T6 banks with retrieval are those of the version 3.3 run. Intervals: bootstrap over seeds. Banks asking the model: banks in which at least one request was made.
| Arm | Banks completed (95% CI) | Flights out in time | Banks asking the model | Requests | Invalid repairs executed |
| --- | --- | --- | --- | --- | --- |
| qwen4-35b-a3b with retrieval | 194/199 (98%; 95-100) | 2132/2236 (95%) | 47/199 | 103 | 0 |
| qwen4-35b-a3b without retrieval | 194/199 (98%; 95-100) | 2132/2236 (95%) | 47/199 | 104 | 0 |
| qwen4-35b-a3b with retrieval, no validation | 194/199 (98%; 95-100) | 2139/2236 (96%) | 47/199 | 66 | 27 |
| qwen4-35b-a3b, neither retrieval nor validation | 192/199 (96%; 93-99) | 2123/2236 (95%) | 47/199 | 66 | 28 |
| ChatHTN-style baseline (qwen4-35b-a3b) | 130/175 (74%; 71-78) | 1497/1981 (76%) | 132/175 | 354 | 0 |
| qwen3.8-27b with retrieval (second model, Groq) | 194/199 (98%; 95-100) | 2131/2236 (95%) | 47/199 | 110 | 0 |
| qwen3.8-27b with retrieval, no validation | 193/199 (97%; 94-100) | 2124/2236 (95%) | 47/199 | 87 | 26 |
| qwen3.8-27b, neither retrieval nor validation | 192/199 (96%; 93-99) | 2123/2236 (95%) | 47/199 | 72 | 27 |

**Earlier evidence.** The version 3.3 run had already run the main model's four main arms on every eligible bank of T5 and T6 (Section 4.7). On the T5 and T6 banks both runs contain, the revision repeats the version 3.3 outcome on 39 of 39 with retrieval, 39 of 39 without retrieval, 39 of 39 without validation and 32 of 33 for the ChatHTN-style baseline. Where the revision has not yet run a T5 or T6 bank, the version 3.3 row stands in ({tab:r_llmcombined}): with retrieval the main model then completes 194 of 199 banks (98%), without retrieval 194 of 199, and the ChatHTN-style baseline 135 of 181 (75%).

!table r_llmcombined | The main model with the version 3.3 run's T5 and T6 banks added where the revision has not run them (the revision's own row where it has one; banks without an initial plan left out). Intervals: bootstrap over seeds.
| Arm (qwen4-35b-a3b) | Banks: T5 and T6 / other families | Banks completed (95% CI) | Flights out in time | Banks asking the model | Requests |
| --- | --- | --- | --- | --- | --- |
| qwen4-35b-a3b with retrieval | 39 / 160 | 194/199 (98%; 95-100) | 2132/2236 (95%) | 47/199 | 103 |
| qwen4-35b-a3b without retrieval | 39 / 160 | 194/199 (98%; 95-100) | 2132/2236 (95%) | 47/199 | 104 |
| qwen4-35b-a3b with retrieval, no validation | 39 / 160 | 194/199 (98%; 95-100) | 2139/2236 (96%) | 47/199 | 66 |
| ChatHTN-style baseline (qwen4-35b-a3b) | 39 / 142 | 135/181 (75%; 71-78) | 1556/2045 (76%) | 138/181 | 365 |

**The second model on all ten families.** While the main model's provider refused requests, the second model, qwen3.8-27b, was run through Groq's free tier on the eight families it had not run (T1-T4 and T7-T10, seeds 20-39, the frozen commit); its T5 and T6 banks are those of the version 3.3 run. The free tier allows 200,000 tokens a day, so banks that asked something new waited for the allowance. With retrieval and validation the second model completes 194 of 199 banks, with 95% of the flights out in time. It was asked at 47 of 199 banks, 8 of them outside T5 and T6, and it adds +19.1 points (95% CI +17.8 to +20.0 over seeds; Holm p = 2.7 × 10⁻⁵) against the symbolic ladder alone. Without validation it completes 193 of 199 and executed 26 repairs the validator would have refused. Without retrieval it has run 188 banks so far, 29 of the 39 in T5 and T6, where the model is asked; the rest were still waiting for the allowance, so that arm is not compared. With neither retrieval nor validation it ran all 199 banks and completes 192, executing 27 repairs the validator would have refused. With retrieval, validation changes the outcome of 3 banks ({tab:r_llmtests}). The two models agree: the LLM is asked almost only where bounded search fails, in T5, T6 and a few banks of other families, and with validation both complete nearly every bank.

!table r_llmtests | Paired comparisons of the LLM arms on T1-T10 (the banks both arms have run); p: exact sign-flip test over seeds, Holm-adjusted within the group.
| Arms compared (T1-T10) | Banks only the first / only the second completed | Difference (95% CI) | p (seeds, Holm) |
| --- | --- | --- | --- |
| qwen3.8-27b with retrieval / Symbolic ladder only | 38 / 0 | +19.1 points (+17.8 to +20.0) | 2.7 × 10⁻⁵ |
| qwen3.8-27b with retrieval / Without learned methods | 0 / 0 | +0.0 points (+0.0 to +0.0) | 1 |
| qwen3.8-27b with retrieval / qwen3.8-27b with retrieval, no validation | 2 / 1 | +0.5 points (-1.5 to +3.0) | 1 |
| qwen4-35b-a3b with retrieval / Symbolic ladder only | 38 / 0 | +19.1 points (+17.8 to +20.0) | 2.7 × 10⁻⁵ |
| qwen4-35b-a3b with retrieval / qwen3.8-27b with retrieval | 0 / 0 | +0.0 points (+0.0 to +0.0) | 1 |
| qwen4-35b-a3b with retrieval / qwen4-35b-a3b without retrieval | 0 / 0 | +0.0 points (+0.0 to +0.0) | 1 |
| qwen4-35b-a3b with retrieval / qwen4-35b-a3b with retrieval, no validation | 1 / 1 | +0.0 points (-1.5 to +1.5) | 1 |
| qwen4-35b-a3b without retrieval / neither | 3 / 1 | +1.0 points (-1.0 to +3.5) | 1 |
| qwen4-35b-a3b with retrieval, no validation / neither | 2 / 0 | +1.0 points (+0.0 to +3.0) | 1 |
| qwen4-35b-a3b with retrieval / ChatHTN-style baseline (qwen4-35b-a3b) | 41 / 1 | +22.9 points (+18.1 to +27.1) | 3.7 × 10⁻⁴ |
| Complete system / qwen4-35b-a3b with retrieval | 0 / 0 | +0.0 points (+0.0 to +0.0) | 1 |

### Unseen families: the policy against the LLM

Version 3.3 tested the held-out policy alone (Section 4.7). The revision put the held-out policy, bounded search and the LLM on the same live gaps of the development seeds. The held-out family's cases were removed from the LLM's retrieval memory, so that the family was as new to the model as to the policy ({tab:r_lofollm}). Within four proposals the LLM repaired 46 of the 49 gaps (42 with its first answer), the held-out policy 34 (22) and bounded search 38. The LLM repaired every gap of T5 and T6, where the held-out policy and search repair none. The policy repaired 3 gaps that the LLM did not (two in T3, one in T9), the LLM 15 that the policy did not (exact McNemar p = 0.0075). The LLM's three failures were an answer that did not parse, a step whose precondition failed (check 5), and a request that returned no answer. Asked only where the held-out policy fails, the LLM completes the set: 49 of 49, at a cost of 64 requests, 426,011 tokens and a median of 24 s per gap. The held-out policy repairs 35 gaps within eight proposals here, against 37 in Section 4.7: its first proposals are the same, and the later ones are sampled with different random draws.

!table r_lofollm | Leave one family out, on the same live gaps of the development seeds 0-4: policy trained with and without the family, bounded search, and the LLM with the family's cases removed from its memory. Held-out policy and LLM: repaired within four proposals (first proposal in brackets); the policy within eight as in Section 4.7.
| Held-out family | Gaps | Policy, family seen | Policy, held out (within 8) | Policy, held out | Search | LLM, family not in memory | Held-out policy, then LLM |
| --- | --- | --- | --- | --- | --- | --- | --- |
| T1 | 7 | 7 | 7 | 7 (2) | 7 | 7 (7) | 7 |
| T3 | 5 | 5 | 5 | 5 (0) | 5 | 3 (1) | 5 |
| T4 | 5 | 5 | 5 | 5 (5) | 5 | 5 (5) | 5 |
| T5 | 5 | 5 | 0 | 0 (0) | 0 | 5 (5) | 5 |
| T6 | 5 | 5 | 0 | 0 (0) | 0 | 5 (5) | 5 |
| T7 | 5 | 5 | 5 | 5 (5) | 5 | 5 (5) | 5 |
| T9 | 12 | 11 | 11 | 11 (9) | 11 | 11 (9) | 12 |
| T10 | 5 | 5 | 2 | 1 (1) | 5 | 5 (5) | 5 |
| **All** | 49 | 48 | 35 | 34 (22) | 38 | 46 (42) | 49 |

### Fresh repeats of the LLM

Each question was asked once in version 3.3. The revision ran the arm with retrieval on T5 and T6 three more times, each with its own empty answer store, so that every answer was asked anew ({tab:r_repeats}; temperature 0.2, served model qwen/qwen4-35b-a3b, 21 December 2026). On the 37 banks that all three runs contain, each run completed 36 (all but T5 seed 26, the check-10 refusal of the unchanged validator) with the same 401 flights in time: a standard deviation of 0 across runs, the same outcome on 37 of 37 banks and the same admitted repairs on 37 of 37. The main campaign run agrees with them on all 10 banks it shares, and the version 3.3 run lost the same bank. The answers varied in wording and length (208,594 to 211,190 tokens per run) but not in the repair they led to. The time per request varied with the provider's load: 7.9, 10.9 and 50.7 s.

!table r_repeats | Independent fresh runs of the LLM arm with retrieval on T5 and T6 (each with an empty answer store), compared on the banks they all contain; the main campaign run on the banks it shares with them.
| Run | Banks completed | Flights out in time | Requests | Tokens | Seconds per request | Asked (UTC) |
| --- | --- | --- | --- | --- | --- | --- |
| main campaign run | 36/37 | 401 | 44 | 211187 | 25.3 | 2026-12-21 10:09-22:10 |
| repeat 1 | 36/37 | 401 | 44 | 208594 | 7.9 | 2026-12-21 10:58-11:22 |
| repeat 2 | 36/37 | 401 | 44 | 210346 | 10.9 | 2026-12-21 11:23-11:48 |
| repeat 3 | 36/37 | 401 | 44 | 211190 | 50.7 | 2026-12-21 11:49-12:20 |

### Combined disruptions

T9 was the only combined family of version 3.3. Four combinations of the existing families were generated on one aircraft (A75) and run on the fresh seeds ({tab:r_combined}): a failed dispenser with a crew delay (C1), low visibility with an MEL item (C2), a jammed loader with a late inbound (C3), and three equipment failures at once (C4). The complete system completes 17 to 19 of each family's 19 or 20 banks and gets 86-95% of the flights out in time; full replanning and static execution complete none. Joint repair changed no episode: without it every trace is the same, so these combinations did not produce the couplings between aircraft it was built for. The revised check 10 completes the two C2 banks that the unchanged system lost (seeds 47 and 55, check-10 refusals of the maintenance repair) but loses C4 seed 42. There a flight had already been allowed to leave late, and with the kept steps the lookahead then found start-up approval out of reach, which no rung could repair. It is the one bank the revised check has lost on any seeds, and its cause has not yet been resolved.

!table r_combined | Combined disruptions on one aircraft, fresh seeds 40-59: banks completed and share of flights out in time.
| Combination | Complete system | Revised check 10 | Without joint repair | Full replanning | Static HTN |
| --- | --- | --- | --- | --- | --- |
| C1 (dispenser fails + crew delay) | 19/20; 87% | 19/20; 87% | 19/20; 87% | 0/20; 13% | 0/20; 13% |
| C2 (low visibility + MEL item) | 17/19; 86% | 19/19; 98% | 17/19; 86% | 0/19; 0% | 0/19; 0% |
| C3 (loader jams + late inbound) | 19/20; 86% | 19/20; 86% | 19/20; 86% | 0/20; 11% | 0/20; 11% |
| C4 (GPU, dispenser and loader fail) | 19/19; 95% | 18/19; 97% | 19/19; 95% | 0/19; 25% | 0/19; 13% |

### Scaling

The scaling study varies one factor at a time around a bank of 15 rotations on 10 stands with one disruption (T3) and the apron's vehicles and staff, on fresh seeds 40-42, with the revised complete system ({tab:r_scaling}). For 16 of the 93 configurations and seeds the generator found no bank that can be flown undisturbed within ten draws: every bank at half the vehicles and staff, 25 rotations on 20 stands and one seed of 20 rotations on 20 stands. These are beyond the apron's capacity, not the method's. Of the 77 banks run the system completed 73. Banks of 5 to 25 rotations on 5 to 20 stands completed in all but one case (25 rotations on 15 stands, 2 of 3). With two to four disruptions on the same aircraft the system completed 2 or 3 of 3 banks with 30-32 of 32 flights in time, and doubling the resources removed one of the two losses. Time grows with the bank, and nearly all of it is scheduling: at 20 rotations on 15 stands an episode takes a median of 196 s, of which 183 s are CP-SAT, against 4.5 s of validation and 1.6 s of initial planning. Planning stays below 2 s at every size.

!table r_scaling | One factor at a time around 15 rotations, 10 stands, one disruption (T3) and resources ×1; fresh seeds 40-42, complete system with the revised check 10. Disruptions 2-4: T3 with T4, then T2, then T1 on the same aircraft. Banks run: banks that can be flown undisturbed found within ten draws. Times: median seconds per episode.
| Disruptions | Rotations | Stands | Resources | Banks run | Completed | Flights in time | Initial plan (s) | Scheduling (s) | Validation (s) | Episode (s) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 15 | 10 | x0.5 | 0 of 3 | 0 | - | - | - | - | - |
| 1 | 5 | 5 | x1 | 3 of 3 | 3 | 14/14 | 0.2 | 2.5 | 0.3 | 3.8 |
| 1 | 5 | 10 | x1 | 3 of 3 | 3 | 13/14 | 0.2 | 2.5 | 0.3 | 3.9 |
| 1 | 5 | 15 | x1 | 3 of 3 | 3 | 13/14 | 0.2 | 2.7 | 0.2 | 4.0 |
| 1 | 5 | 20 | x1 | 3 of 3 | 3 | 13/14 | 0.2 | 2.5 | 0.3 | 4.2 |
| 1 | 10 | 5 | x1 | 3 of 3 | 3 | 18/18 | 0.4 | 5.9 | 0.4 | 8.3 |
| 1 | 10 | 10 | x1 | 3 of 3 | 3 | 27/28 | 0.5 | 20.7 | 1.2 | 24.8 |
| 1 | 10 | 15 | x1 | 3 of 3 | 3 | 28/28 | 0.5 | 19.7 | 1.3 | 23.7 |
| 1 | 10 | 20 | x1 | 3 of 3 | 3 | 28/28 | 0.6 | 19.7 | 1.4 | 23.8 |
| 1 | 15 | 5 | x1 | 3 of 3 | 3 | 19/19 | 0.3 | 4.3 | 0.2 | 6.1 |
| 1 | 15 | 10 | x1 | 3 of 3 | 3 | 32/32 | 0.8 | 49.8 | 1.8 | 55.6 |
| 1 | 15 | 15 | x1 | 3 of 3 | 3 | 41/41 | 1.1 | 66.6 | 4.9 | 74.4 |
| 1 | 15 | 20 | x1 | 3 of 3 | 3 | 40/41 | 1.0 | 76.3 | 4.9 | 83.5 |
| 1 | 20 | 5 | x1 | 3 of 3 | 3 | 20/20 | 0.3 | 5.5 | 0.3 | 7.3 |
| 1 | 20 | 10 | x1 | 3 of 3 | 3 | 40/41 | 0.8 | 95.0 | 1.4 | 100.7 |
| 1 | 20 | 15 | x1 | 3 of 3 | 3 | 50/50 | 1.6 | 183.0 | 4.5 | 196.3 |
| 1 | 20 | 20 | x1 | 2 of 3 | 2 | 33/33 | 1.5 | 327.1 | 13.5 | 339.4 |
| 1 | 25 | 5 | x1 | 3 of 3 | 3 | 21/21 | 0.3 | 5.5 | 0.3 | 7.6 |
| 1 | 25 | 10 | x1 | 3 of 3 | 3 | 40/40 | 0.9 | 107.6 | 3.4 | 115.0 |
| 1 | 25 | 15 | x1 | 3 of 3 | 2 | 32/50 | 1.4 | 198.2 | 8.2 | 224.1 |
| 1 | 25 | 20 | x1 | 0 of 3 | 0 | - | - | - | - | - |
| 1 | 15 | 10 | x2 | 3 of 3 | 3 | 32/32 | 1.3 | 38.9 | 2.3 | 47.2 |
| 2 | 15 | 10 | x0.5 | 0 of 3 | 0 | - | - | - | - | - |
| 2 | 15 | 10 | x1 | 3 of 3 | 3 | 32/32 | 0.7 | 51.2 | 3.4 | 57.9 |
| 2 | 15 | 10 | x2 | 3 of 3 | 3 | 32/32 | 1.3 | 42.1 | 2.9 | 50.6 |
| 3 | 15 | 10 | x0.5 | 0 of 3 | 0 | - | - | - | - | - |
| 3 | 15 | 10 | x1 | 3 of 3 | 2 | 30/32 | 0.8 | 50.8 | 2.9 | 58.3 |
| 3 | 15 | 10 | x2 | 3 of 3 | 3 | 32/32 | 1.3 | 37.1 | 2.7 | 46.3 |
| 4 | 15 | 10 | x0.5 | 0 of 3 | 0 | - | - | - | - | - |
| 4 | 15 | 10 | x1 | 3 of 3 | 2 | 30/32 | 0.8 | 58.4 | 5.9 | 66.1 |
| 4 | 15 | 10 | x2 | 3 of 3 | 2 | 31/32 | 1.3 | 42.0 | 7.3 | 51.3 |

### Banks the system does not complete

{tab:r_failures} lists every disrupted test bank that the complete system did not complete, with and without the revised check 10. T6 seed 34 has no initial plan and is left out for every arm (Section 3.17). Three banks (T3 seeds 21 and 33, T9 seed 33) stop at a refuelling: every other dispenser and both bowsers are attached to other aircraft, and the proposals are refused because they do not reach the goal (check 6) or follow no procedure (check 9). T7 seed 34 stops at start-up: the TSAT falls after the off-block deadline, so approval cannot be had. In all four the exhaustive reference and full replanning stop as well, so no rung of this system could have done better. What is lost there is the apron's capacity at that moment, not a proposer's knowledge. T5 seed 26 is the check-10 refusal that the revision removes. On the fresh seeds the revised system loses only T7 seed 58, the same start-up case as T7 seed 34, and T6 seed 51 has no initial plan.

!table r_failures | Disrupted test banks (seeds 20-39) that the complete system did not complete, with and without the revised check 10, and what the exhaustive reference and full replanning did on the same banks.
| Bank | Arm | Flights in time | Where it stopped | Proposals refused (by check) | Exhaustive reference | Full replanning | Cause |
| --- | --- | --- | --- | --- | --- | --- | --- |
| T3/21 | complete system | 0/12 | fuel(V01a) | 6: 32, 9: 5 | stopped | stopped | every other dispenser and both bowsers are attached to other aircraft |
| T3/33 | complete system | 0/11 | fuel(V12a) | 6: 31, 9: 5 | stopped | stopped | as T3/21, at fuel(V12a) |
| T5/26 | complete system | 0/9 | transit(V10a) | 10: 2, 6: 15, 7: 1 | stopped | stopped | check 10 refused the correct MEL repair (A68; revised in A73) |
| T6/34 | complete system | -/- | before the start | - | error | error | no initial plan under low visibility (A65); left out for every arm |
| T7/34 | complete system | 10/14 | startup(V13a) | 10: 10, 6: 31 | stopped | stopped | the TSAT falls after the off-block deadline; start-up approval is unreachable |
| T9/33 | complete system | 0/11 | fuel(V12a) | 6: 28, 9: 5 | stopped | stopped | as T3/33, after three admitted stairs repairs |
| T3/21 | revised check 10 | 0/12 | fuel(V01a) | 6: 32, 9: 5 | stopped | stopped | every other dispenser and both bowsers are attached to other aircraft |
| T3/33 | revised check 10 | 0/11 | fuel(V12a) | 6: 31, 9: 5 | stopped | stopped | as T3/21, at fuel(V12a) |
| T6/34 | revised check 10 | -/- | before the start | - | error | error | no initial plan under low visibility (A65); left out for every arm |
| T7/34 | revised check 10 | 10/14 | startup(V13a) | 10: 10, 6: 31 | stopped | stopped | the TSAT falls after the off-block deadline; start-up approval is unreachable |
| T9/33 | revised check 10 | 0/11 | fuel(V12a) | 6: 28, 9: 5 | stopped | stopped | as T3/33, after three admitted stairs repairs |

### Real-world applicability

How far these results carry to a real apron depends on the parameters and on what the model leaves out. Of the 111 apron parameters with a stated basis (`docs/PARAMETERS.md`), 14 come from published data (manufacturer ground-handling charts and EUROCONTROL figures), 47 are design choices of the model (layout, fleet, rule margins) and 50 are assumptions for which no public figure was found. The assumptions were varied in nine groups and 19 settings without changing which arm is ahead (Section 4.11). The system has not met recorded operations: the disruptions are designed families, the procedures are written from the model, and banks that cannot be flown undisturbed are redrawn. A real-world layer would need recorded A-CDM days to replay, real procedure documents for check 9 and incident logs for the families (v6 in Section 5.3).

### Cost by part

Every part of every episode is now timed ({tab:r_costparts}); the timers are recorded and never read by the system, and the trace hashes do not change. Scheduling dominates. Validation is almost entirely check 8, which builds a schedule for the repaired plan and plans the rest of the aircraft; check 10 reuses that plan and takes no measurable time of its own. HTN planning is cheap except where repairs replan whole aircraft: in T6 (the tail swap) 59 s per episode and in T7 47 s. The LLM's share is in {tab:r_llmall}: with retrieval the main model read and wrote 801,972 tokens on all families, 7,786 per request, at a median of 16 s per request on the days of the run.

!table r_costparts | Median seconds per episode by part, complete system with the revised check 10 on the test seeds. Parts overlap: validation and recovery include the schedules they build. CP-SAT counts each schedule taken from the schedule store at the time it took when first solved, so it can exceed the episode's wall clock.
| Family | Episode (s) | Initial plan | All HTN planning | CP-SAT | Validation | of which check 8 | Recovery |
| --- | --- | --- | --- | --- | --- | --- | --- |
| T1 | 36 | 0.8 | 2.3 | 58.6 | 4.2 | 4.2 | 4.4 |
| T2 | 31 | 0.8 | 2.2 | 37.4 | 0.0 | 0.0 | 1.0 |
| T3 | 38 | 0.8 | 2.1 | 39.4 | 1.7 | 1.7 | 2.1 |
| T4 | 19 | 0.9 | 1.3 | 39.3 | 1.3 | 1.3 | 1.5 |
| T5 | 30 | 0.9 | 1.3 | 41.3 | 2.1 | 2.1 | 2.2 |
| T6 | 90 | 25.0 | 59.1 | 42.9 | 21.1 | 21.1 | 39.5 |
| T7 | 79 | 0.9 | 47.3 | 53.7 | 2.7 | 2.7 | 48.3 |
| T8 | 16 | 0.9 | 1.2 | 41.6 | 0.0 | 0.0 | 0.0 |
| T9 | 40 | 0.8 | 2.7 | 58.3 | 7.2 | 7.2 | 9.0 |
| T10 | 25 | 0.9 | 1.3 | 44.5 | 2.1 | 2.1 | 2.1 |

### Questions from the review of the paper draft

A review of the paper draft prepared from the earlier results (22 December 2026) asked ten questions. The draft still reports the M8 campaign, whose numbers Section 4.2 replaces; its questions are answered here for the final results. Two of them called for new experiments (A79): full replanning that may ask the system's own proposer, and the validator with fewer checks. Both were added after the test results were known. They change no setting, nothing in them was tuned on the test seeds, and their p-values are not adjusted for the other comparisons of this chapter.

**The scheduler's settings.** Every arm, and every scheduler of Section 4.9, uses OR-Tools CP-SAT 9.15.6755 with one worker and random seed 0, so that a solve repeats exactly ({tab:r_cpsat}). The objective is lexicographic: first the total overrun of the off-block deadlines, then the off-block lateness against TOBT with weight 1. The M8 campaign, whose scheduler comparison the draft reports, limited each solve to 5.0 deterministic seconds with a wall-clock cap of 120 s and no starting point. Version 3.3 starts each solve from the better of two greedy schedules and stops it after 2.0 deterministic seconds with no wall-clock cap; on 20 development banks this was as good as 5.0 seconds without the start, and only a deterministic limit lets a run repeat exactly. "An eighth of the limit" in {tab:r_sched} is 0.25 deterministic seconds.

!table r_cpsat | CP-SAT settings of the M8 campaign and of version 3.3 and the revision.
| Setting | M8 campaign | Version 3.3 and the revision |
| --- | --- | --- |
| Solver | OR-Tools CP-SAT 9.15.6755 | same |
| Workers, random seed | 1, 0 | same |
| Limit per solve | 5.0 deterministic seconds; wall-clock cap 120 s | 2.0 deterministic seconds; no wall-clock cap |
| Starting point | none | the better of two greedy schedules |
| Objective | deadline overrun first, then lateness against TOBT (weight 1) | same |
| Horizon | 48 hours | same |
| Reduced-limit arm | - | 0.25 deterministic seconds ("an eighth of the limit") |

**Which policy, trained how.** The M8 campaign used the policy trained by SFT and then GRPO; the unseen-family test of version 3.2 used SFT policies; version 3.3 and the revision use the SFT policy everywhere, chosen on the development seeds by the rule of Section 4.6. {tab:r_rlsettings} gives the architecture, data and settings. The policy reads the same gap context as the LLM's prompt (Section 3.9), but as role-abstracted features rather than text, and its output is a repair of one to four ground actions, built one action at a time.

!table r_rlsettings | RL-1: architecture, data, reward and training settings (code: `src/nshtn/rl`).
| Part | Setting |
| --- | --- |
| Policy | log-linear, π(o ∣ s, prefix) = softmax(w · φ(o)); 2²⁰ = 1,048,576 weights, features hashed with CRC32 |
| Features | role-abstracted: action schema alone and with the task, step, previous action, the gap's rules and the goal's predicates; change in unmet goal literals; deleted protected or goal facts; each argument's role and the predicates that hold of it; no object names |
| Options per step | ground actions applicable in the simulated state (from the closure and the prompt's 20 actions), plus STOP after the first action; at most four actions |
| Output at the last rung | the greedy repair first, then distinct samples, four per attempt; every proposal faces all ten checks |
| Data (training seeds 5-19) | 292 method gaps recorded, 162 used; 150 admitted repairs, 253 rejected repairs, 208 preference pairs |
| Reward | 1 if admitted; otherwise 0.5 · (j − 1)/10, with j the first failed check |
| SFT | 8 epochs, Adam, learning rate 0.05, L2 penalty 10⁻⁴ |
| DPO | 6 epochs, β = 0.5, learning rate 0.02, the SFT policy as reference |
| GRPO | 2 epochs of 120 live episodes (156 gaps each); groups of 8 or 16 at temperature 1 or 2; clip 0.2; proximal penalty 10⁻³ to the reference; learning rate 0.02 |
| Selection (development seeds 0-4, 49 gaps) | most first proposals admitted, then most gaps within eight proposals, then the cheaper training: SFT (41 and 48) |
| Evaluation | test seeds 20-39 and fresh seeds 40-59, used for nothing else |
| Unseen families | one SFT policy per family, trained on the other families' recorded gaps with the same settings |

**Which LLMs.** {tab:r_llmmodels} lists every model behind a reported LLM result. The draft's Section 4.5 reports the earlier runs: gpt-oss-120b on T1-T5 and gpt-oss-20b on T6-T10 (8 December), and qwen3.8-27b with and without retrieval on ten gaps of T5 and T6 (9 December) and with all retrieval stores on the complete system (13 December). All of them were later replaced by the runs of version 3.3 and the revision, which use qwen4-35b-a3b as the main model and qwen3.8-27b as the second.

!table r_llmmodels | The LLMs behind the reported results. All requests: temperature 0.2, JSON mode, the prompt of Section 3.9; every answer is stored with its exact request, so the runs replay without the network.
| Model (open weights) | Service | Used for | Dates (2026) | Answer budget; reasoning |
| --- | --- | --- | --- | --- |
| openai/gpt-oss-120b | Groq | earlier live run, T1-T5 (replaced) | 8 December | 3,000 tokens; effort medium |
| openai/gpt-oss-20b | Groq | earlier live run, T6-T10 (replaced) | 8 December | 3,000 tokens; effort medium |
| qwen/qwen3.8-27b | Groq | earlier retrieval tests (replaced); second model in version 3.3 (T5, T6) and in the revision (all families) | 9-13 December; 20-22 December | 3,000 tokens; effort medium in the request |
| qwen/qwen4-35b-a3b | NVIDIA API catalog | main model in version 3.3 (T5, T6) and in the revision (all families, ChatHTN-style baseline, repeats, unseen families) | 20-22 December | 8,000 tokens; the service's default (it refuses the effort field) |

**What full replanning is.** At a failure, full replanning lets the work under way finish, runs the HTN planner again on the whole bank from the current state with the encoded library, and replaces every step not yet started with the new plan (Section 3.13). It uses no proposer, no learned methods and no search, because it is the classical answer to a failure, and it is the baseline of H1 and H3. It loses wherever the library has no method for the new situation: it completes T2, whose answer is an encoded alternative, T8, whose disruption the schedule absorbs, and 3 banks of T10, and nothing else. Whether it would do better with the system's proposer is the first new experiment below.

**Results by family.** {tab:r_families} gives the banks completed by family for the main arms, the main LLM and the ChatHTN-style baseline. The complete system fails five banks: three refuelling banks (T3 seeds 21 and 33, T9 seed 33) where every dispenser and bowser is attached to other aircraft, T7 seed 34 where the TSAT falls after the off-block deadline, and T5 seed 26, where check 10 refused a correct repair (Sections 4.13.2 and 4.13.9). In the first four, the exhaustive reference and full replanning fail as well. The ChatHTN-style baseline replans the whole bank after each answer, and that replanning fails in two situations. In T3 and T9 no plan can start from the interrupted refuelling, because the library's methods require that no refuelling be in progress, so it completes none of these banks; in T7 the new plan keeps a crew that would exceed its duty limit, and it completes 7 of 17.

!table r_families | Disrupted banks completed by family (seeds 20-39). For an arm that did not run every bank, completed/run.
| Family | Banks | Static | Full replanning | Symbolic ladder | Library search | Policy, no validation | **Complete system** | Exhaustive reference | LLM (qwen4-35b-a3b) | ChatHTN-style |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| T1 | 20 | 0 | 0 | 20 | 20 | 20 | 20 | 20 | 20 | 18/18 |
| T2 | 20 | 0 | 20 | 20 | 20 | 20 | 20 | 20 | 20 | 20 |
| T3 | 20 | 0 | 0 | 18 | 18 | 17 | 18 | 18 | 18 | 0/17 |
| T4 | 20 | 0 | 0 | 20 | 20 | 20 | 20 | 20 | 20 | 17/17 |
| T5 | 20 | 0 | 0 | 0 | 19 | 20 | 19 | 19 | 19 | 17/17 |
| T6 | 19 | 0 | 0 | 0 | 0 | 19 | 19 | 19 | 19 | 14/16 |
| T7 | 20 | 0 | 0 | 19 | 19 | 19 | 19 | 19 | 19 | 7/17 |
| T8 | 20 | 20 | 20 | 20 | 20 | 20 | 20 | 20 | 20 | 20 |
| T9 | 20 | 0 | 0 | 19 | 19 | 17 | 19 | 19 | 19 | 0/16 |
| T10 | 20 | 3 | 3 | 20 | 20 | 20 | 20 | 20 | 20 | 17/17 |
| **All** | 199 | 23 | 43 | 156 | 175 | 192 | 194 | 194 | 194 | 130/175 |

### Full replanning that can ask the proposer

Full replanning in the main comparison uses only the library. Could it do as well as local repair if it had the system's proposer? The ChatHTN-style baseline already answers this for the LLM: it replans the bank and asks the model whenever a task cannot be refined, checking each answer with checks 1-6 (Section 4.13.4). Two new arms (A79) give full replanning the learned policy instead, on all 199 test banks: each fill is checked by checks 1-6, as in ChatHTN, or by all ten checks ({tab:r_replanrl}).

With the policy, full replanning completes 127 banks instead of 43, and 66% of the flights leave in time instead of 26%. Local repair with the same policy completes 194 and is ahead on every seed (33.7 points; exact sign-flip p = 1.9 × 10⁻⁶, the smallest value 20 seeds allow). It also changes far less of the remaining plan (a median of 7% against 57%) and calls the proposer a quarter as often (105 calls against 421). The limit is the replanning, not the proposer: the policy and the LLM do about equally well inside it (127 of 199 against 130 of 175). Full replanning must plan the whole bank again from the state as it is. In T3 and T9 a refuelling is under way on a failed unit, and in T4 a jammed loader blocks the hold door; the library's methods cannot start a plan from these states, and no fill changes that (none of the 60 banks completes). Local repair handles the same states by repairing only the affected task.

With all ten checks, replanning with the policy completes fewer banks (111). Check 10 judges a fill against the remaining plan, and in full replanning that plan is about to be replaced; it refused stairs repairs in T1 and stand repairs in T10 that, admitted by checks 1-6, led to completed banks. Checks 1-6 also admitted fills that check 10 refuses in T9 and T7, and those 12 banks stopped. Inside full replanning, therefore, checks 1-6 are the better gate, as ChatHTN chose, and check 10 belongs to local repair. Full replanning with a proposer is the stronger baseline, and it still falls short of local repair in completion and by far in plan stability.

!table r_replanrl | Full replanning with and without a proposer, against local repair with the same policy (test seeds 20-39). Plan change: median share of the remaining plan changed by the first repair, over the banks that had one. Difference: completion against local repair with the policy, in points, with a bootstrap interval over the seeds and an exact sign-flip p over the seeds (not adjusted). The ChatHTN-style baseline ran 175 banks.
| Arm | Banks completed | Flights in time | Proposer calls | Plan changed by the first repair (median) | Difference to local repair with the policy (points; 95% CI; p) |
| --- | --- | --- | --- | --- | --- |
| Full replanning, library only | 43/199 | 571/2236 (26%) | 0 | 61% (20 banks) | -75.9 (-78.4 to -73.1); p = 1.9 × 10⁻⁶ |
| Full replanning + learned policy (checks 1-6) | 127/199 | 1475/2236 (66%) | 421 | 57% (124 banks) | -33.7 (-37.2 to -30.2); p = 1.9 × 10⁻⁶ |
| Full replanning + learned policy (all ten checks) | 111/199 | 1307/2236 (58%) | 426 | 55% (97 banks) | -41.7 (-44.5 to -38.9); p = 1.9 × 10⁻⁶ |
| Full replanning + LLM (checks 1-6; ChatHTN-style) | 130/175 | 1497/1981 (76%) | 354 | 57% (125 banks) | -22.9 (-27.1 to -18.1); p = 3.1 × 10⁻⁵ |
| Local repair: ladder + learned policy (all ten checks) | 194/199 | 2131/2236 (95%) | 105 | 7% (172 banks) | - |
| **Complete system** | 194/199 | 2131/2236 (95%) | 67 | 7% (172 banks) | +0.0 (+0.0 to +0.0); p = 1 |

### The validator with fewer checks

Does the validator need ten checks? Checks 1-6 are those of ChatHTN's verifier, checks 7 and 8 add protected work and deadlines, and checks 9 and 10 add procedures and the rest of the plan. Two new pairs of arms (A79) put the same proposer behind a gate of checks 1-6 or 1-8: the learned policy on all ten families, and an untrained policy on T5 and T6, the families whose gaps reach the last rung. Every repair the smaller gate admits is also judged by all ten checks, and that verdict is recorded but not used ({tab:r_checks}, {fig:checks}). A repair counts as harmful if executing it led to a failure, as in Section 4.13.3.

For the trained policy the number of checks hardly changes completion: 192 banks with the format gate, 195 with checks 1-6, 193 with checks 1-8 and 194 with all ten, and no difference is significant. The differences sit on three banks. Both smaller gates complete T5 seed 26, because there check 10 refuses the correct repair (the false refusal that the revised check 10 removes, Section 4.13.2). With checks 1-8, T9 seeds 28 and 30 are lost: a bowser repair that check 10 refuses was admitted, and the bank stopped, while with all ten checks the system found another repair.

For the untrained policy, checks 1-6 complete four banks that all ten checks do not (T5 seeds 22, 28, 29 and 32), and 11% of the flights leave in time instead of 1%. All four were completed by waiving the open MEL item, which dispatches the aircraft with its defect unresolved instead of deferring it under the MEL. Execution does not notice this, so by outcome these four repairs count as harmless; only check 7 refuses them. They are unsafe completions, not gains. Checks 1-8 stop the waivers but still let through 36 repairs that check 10 refuses, and every one of them led to a failure. Checks 7 and 10 therefore do the safety work for a weak proposer, while for a trained one the extra checks change at most a few banks either way: the validator's value is safety, not completion (H2).

!table r_checks | The same proposer behind a gate of checks 1-4 (format only), 1-6, 1-8 or all ten (test seeds 20-39). Passed: repairs the gate admitted that all ten checks refuse; in brackets, those whose execution led to a failure. Difference: completion against all ten checks, in points, with a bootstrap interval over the seeds and an exact sign-flip p over the seeds (not adjusted).
| Proposer | Checks applied | Banks completed | Flights in time | Passed the gate, refused by all ten (harmful) | Refused by (check: count) | Difference to all ten (points; 95% CI; p) |
| --- | --- | --- | --- | --- | --- | --- |
| Untrained policy (T5, T6) | Format only (1-4) | 0/39 | 3/436 (1%) | 82 (82) | 6: 59, 10: 23 | +0.0 (+0.0 to +0.0); p = 1 |
| Untrained policy (T5, T6) | Checks 1-6 | 4/39 | 47/436 (11%) | 42 (38) | 7: 7, 10: 35 | +10.3 (+2.5 to +20.0); p = 0.125 |
| Untrained policy (T5, T6) | Checks 1-8 | 0/39 | 3/436 (1%) | 36 (36) | 10: 36 | +0.0 (+0.0 to +0.0); p = 1 |
| Untrained policy (T5, T6) | All ten | 0/39 | 3/436 (1%) | - | - | - |
| Learned policy (T1-T10) | Format only (1-4) | 192/199 | 2123/2236 (95%) | 11 (9) | 6: 9, 8: 1, 10: 1 | -1.0 (-3.5 to +1.0); p = 0.750 |
| Learned policy (T1-T10) | Checks 1-6 | 195/199 | 2140/2236 (96%) | 6 (1) | 8: 4, 10: 2 | +0.5 (+0.0 to +1.5); p = 1 |
| Learned policy (T1-T10) | Checks 1-8 | 193/199 | 2134/2236 (95%) | 4 (3) | 10: 4 | -0.5 (-2.0 to +1.0); p = 1 |
| Learned policy (T1-T10) | All ten | 194/199 | 2131/2236 (95%) | - | - | - |

!fig checks | Banks completed with a gate of checks 1-4, 1-6, 1-8 or all ten, and the repairs each gate let through that all ten checks refuse. The untrained policy's four banks with checks 1-6 were completed by waiving an open defect.

## Status of the Hypotheses

{tab:hypstatus} states, for each hypothesis, what the final results support.

!table hypstatus | Status of the hypotheses after version 3.3 and the technical revision.
| ID | Evidence | Status |
|---|---|---|
| H1 | 199 paired banks: the complete system completes 194, static execution 23 and full replanning 43; flights out in time 95% against 16% and 26%; every seed favours the system (Holm p = 1.9 × 10⁻⁵ over seeds). Repeated on 20 fresh seeds: 196 of 199 banks and 97% of flights, against 21 and 39 banks (Sections 4.3, 4.13) | supported |
| H2 | No admitted repair broke a rule, and 590 of 590 trap repairs were refused. Without validation the trained policy completes 192 banks against 194, and 11 of its 49 unchecked repairs would have been refused; all 82 of an untrained policy's would have been. The LLM's one unchecked repair that would have been refused was correct (the false refusal in T5 seed 26). Labelled by what executing them did, the proposers' own errors were refused with no false acceptance on the test and fresh seeds; the only false refusals were at check 10, and the revised check removes them. Every trap was refused under CP-SAT; under the greedy schedulers, which do not enforce deadlines, one trap passed check 8. Behind checks 1-6 only, an untrained policy completed four banks by waiving an open defect, which only check 7 refuses; for the trained policy, 6, 8 or 10 checks gave 195, 193 and 194 banks (Sections 4.4, 4.5, 4.13) | supported for safety; validation adds little completion for a good proposer |
| H3 | First structural repair, 20 paired episodes (all T2): a median of 11% of the remaining steps changed, against 60% for full replanning (Wilcoxon p = 1.9 × 10⁻⁶); the ChatHTN-style baseline 48% against 5%; full replanning that asks the learned policy changed 57% against 7% on all families and completed 127 banks against 194 (Sections 4.3, 4.5, 4.13) | supported |
| H4 | Learned methods filled 206 of 216 gaps; with them the complete system made 67 proposer calls instead of 105, with the same 194 banks completed (Section 4.6) | supported |
| H5 | The symbolic rungs left 43 of 218 gaps (20%) open. There the LLM with retrieval completed 38 of 39 banks; search over the whole library on the last rung completed 175 banks against 194 for the complete system (Holm p = 2.7 × 10⁻⁵ over seeds). On all ten families the LLM with retrieval was needed at only 47 of 199 banks with the main model and 47 of 199 with the second, and completed 194 of 199 and 194 of 199 (Sections 4.3, 4.5, 4.13) | supported |
| H6 | Ranking procedures by distance to the goal showed a covering procedure at every training gap (68% before), on the gaps it was chosen on. Live, the LLM completed 38 of 39 banks with and without retrieval; retrieval cut refused proposals from 12 to 8 and the time per call from 32.5 s to 8.2 s (Section 4.5) | supported for cost, not for completion |
| H7 | The SFT policy on the last rung completed 194 banks, as many as the exhaustive oracle, and 38 of the 39 T5 and T6 banks, as many as the LLM, with no LLM call. Trained without the tested family it repaired 37 of 49 development gaps instead of 48 (p = 9.8 × 10⁻⁴), and none of T5's and T6's; on the same gaps the LLM repaired 46 of 49 within four proposals and all ten of T5 and T6 (McNemar p = 0.0075) (Sections 4.6, 4.7, 4.13) | supported on seen families, not on unseen ones, where the LLM is needed |
| H8 | A policy trained on the other two domains had its first proposal admitted at 64 of 218 apron gaps, 89 of 205 laboratory gaps and 75 of 123 warehouse gaps, against 23, 26 and 29 untrained, and stayed below the domain's own policy in the apron and the warehouse (Section 4.10) | supported against no training; no replacement for training in the domain |
| H9 | RL-2 not built | open |

## Comparison with State-of-the-Art Pipelines

{tab:sota} compares the system as built with the three pipelines of Section 2.4, feature by feature. The comparison concerns architecture and demonstrated scope; the systems have not been run on a common benchmark, except that a ChatHTN-style baseline was run on this domain with the same model (Section 4.5).

!table sota | Feature comparison with the closest pipelines.
| Feature | LLM-Modulo [@kambhampati2024modulo] | ChatHTN [@munozavila2025chathtn] | HVR [@petruzzellis2025hvr] | This work (v3.3) |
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


## Discussion

**Why the ladder works.** The results separate three things that a repair system needs. *Procedure* makes the bank plannable at all: with methods the planner hardly searches, and without them search has to find the order of dozens of actions among hundreds of applicable ones. *Focus* makes a gap repairable: bounded search over the relevance closure of one aircraft repairs every kind of gap whose obstacle is a missing precondition. *Knowledge beyond the model's procedures* is needed only where a rule blocks the goal (T5 and T6), and there an LLM, a policy that has seen such repairs or a learned method is required. Ordering the proposers by cost puts the expensive, unreliable one where nothing else works, and the certificate makes that order enforceable.

**What the language model is for.** On recurring gaps the LLM is replaceable. A linear policy with 637 weights, trained on the validator's verdicts, and the methods compiled from earlier repairs reach the same outcome without a call. What they cannot do is repair a kind of gap they have never seen (Section 4.7); there the model's general knowledge, given the right procedure by retrieval, is the only proposer left. This is the role that the architecture gives it: rare, certified, checked, and then learned from, so that the same call is not made twice.

**The validator as boundary and as teacher.** How much the validator prevents depends on who proposes. For a proposer trained on its verdicts it changes little at run time, because the training has already moved its knowledge into the policy; for an untrained proposer it is the difference between a safe stop at the gap and executing repairs that are all wrong, which here left half-finished work behind. Both are the same mechanism at different times. The verdicts are the reward of GRPO and the labels of behaviour cloning, they tell the LLM why its first answer was refused, and they decide which repairs become learned methods. A design consequence is that every proposer is untrusted, including the learned ones, and that no learned component can bypass the checks: a policy that is right today has no guarantee on the next kind of gap. The validator is also not free: in one bank it refused a repair that would have worked, because the planner could not plan the rest of that aircraft. Keeping the work already under way when the rest is planned (A73) removed these refusals on the test and fresh seeds without admitting a harmful repair, though it lost one bank of the combined disruptions.

**What an airport would notice.** The measure that matters on the apron is flights out on time. Compared with replanning everything, local repair saves 7.8 more flights per bank and leaves the work of the aircraft that were not disturbed as it was, which matters to crews that have already been briefed. Compared with a good dispatcher, optimising the schedule is worth 0.6 to 1.2 flights per bank and about 6 minutes less delay for the flights that leave, and an eighth of the computation is enough for that, though over the 20 seeds only the gain over first come, first served is significant.

**Limitations and threats to validity.** All guarantees are relative to the model: the validator proves that a repair is safe in the encoded apron (rules C1-C10, the durations, the procedure corpus) and cannot vouch for anything the model leaves out, and it refuses what the model cannot plan, even where execution would succeed (T5 seed 26, Section 4.3; revised in Section 4.13). The apron is generated, not recorded. Every parameter now names a source, a design choice or an assumption, and the assumed ones are swept (Section 4.11), but durations are calibrated against manufacturer charts rather than observed turnarounds, the procedure corpus is written from the model, and the disruptions are designed families, not incident logs. Banks that cannot be flown even undisturbed are redrawn before any arm sees them, so the results describe feasible banks only. In the laboratory and the warehouse the families, not the seeds, are the units of evidence, and both models were written by the authors. The shadow verdicts measure what the validator would have rejected, which is not the same as harm: the simulator still refuses a step that breaks a rule. The ranking of procedures was chosen on the training gaps it is reported on. RL-1 is a compact log-linear policy with hand-designed features rather than a fine-tuned LLM, because no GPU was available. The external planners work on a translation that leaves out time, which makes their task easier than ours, and with one core, 3 GB and five minutes each; other configurations could do better. Learned methods and policies were trained before the crew margin of T7 was corrected (its gap used to arise from ordinary congestion before the late landing did); the gap and its repair are the same, only the time differs. A safe stop stops the whole bank: when one aircraft cannot be repaired, flights that could still leave are counted as lost, in every arm. The version 3.3 LLM results cover the two families whose gaps reach the last rung; the technical revision ran both models on all ten (Section 4.13), but rate limits left part of the ChatHTN-style baseline and some banks where the model is asked unrun ({tab:r_llmall}). Both are mid-sized open models; larger or closed ones were not tried. Three fresh repeats gave the same repairs, but within a family the gaps are alike, so the counts say more about these kinds of gap than about LLMs in general.

# Conclusions and Future Scope

## Summary of the Work

Over four versions the project went from reproducing HTN mechanics on a chemistry prototype to a pipeline in which an LLM is a certified last resort for repairing a plan during execution, on a realistic airport domain. The final phase built that pipeline as a new core with every operational number in configuration. A partial-order HTN planner, a CP-SAT scheduler with A-CDM and a simulator that separates truth from belief run the morning bank. A monitor, a recovery ladder and a ten-check validator decide what may enter the plan. Retrieval, a compiler of learned methods and a policy trained from the validator's verdicts try to make the LLM unnecessary. Four increments then tested the result: a paired campaign against the conventional alternatives (v3.1), the learned policy on families it never saw (v3.2), the unchanged core on a second domain (v4), and the journal version (v3.3), which made sixteen improvements, fixed four defects and ran the final test on fresh seeds. A detailed technical review of v3.3 was then answered with new code and new runs (Sections 3.16 and 4.13).

The main findings are:

1. **Validated local repair beats both simple alternatives.** On 199 paired disrupted banks the complete system got 95% of the scheduled flights out in time and completed 194 banks, against 26% and 43 for full replanning and 16% and 23 without recovery.
2. **The validator holds, at the cost of one bank.** No admitted repair broke a rule or undid completed work, and all 590 planted trap repairs were refused. In one bank (T5 seed 26) it refused a correct repair, because the planner has no method that loads baggage with the units already at the aircraft; a revised check 10 that keeps work already under way removes this refusal on the test and fresh seeds.
3. **Learning from admitted repairs takes over most of the work.** Methods compiled from training repairs filled 206 of the 216 method gaps and cut proposer calls from 105 to 67 with the same completion.
4. **The LLM is needed only for kinds of gap that no other family resembles.** The symbolic rungs left 20% of the gaps open: those of the 39 T5 and T6 banks, and four in banks where not even the exhaustive oracle finds an admissible repair. On T5 and T6 an open-weight LLM with retrieval completed 38 of 39 banks with about one call per bank; retrieval did not change that number but cut the time per call by three quarters. A second, older model gave the same result, and three fresh repeats gave the same repairs on every bank. On all ten families the cheaper rungs answered first, and the LLM was asked at only 47 of 200 banks.
5. **A policy trained from the validator's verdicts can stand in for the LLM on familiar gaps, not on unseen ones.** It completed as many banks as the exhaustive oracle and the LLM with no call, but trained without a family it repaired 37 of 49 gaps instead of 48, and none of T5's and T6's.
6. **Validation matters most for weak proposers.** Every unchecked repair of an untrained policy would have been refused, 11 of 49 of the trained policy's and 1 of 39 of the LLM's. The ChatHTN-style baseline, whose verifier checks only executability, rules and the goal, twice waived a defect on the record to dispatch an aircraft; only check 7 catches that.
7. **Local repair changes less of the plan.** Its first structural repair changed a median of 11% of the remaining steps against 60% for full replanning, and 5% against 48% for the ChatHTN-style baseline.
8. **The methods make the bank plannable.** State-space planners, Fast Downward included, planned at most one aircraft; Fast Downward's grounding ran out of memory on two. PANDA given the same methods planned the whole bank in 12 s, against 0.5 s for the planner here. At the 49 development gaps the classical searches repaired 13-14, bounded search 38 and the policy 48.
9. **Optimising the schedule pays.** With the same plan, repair loop and validator, CP-SAT got 96% of the flights out in time, a deadline-aware dispatching rule 90% and first come, first served 85%; CP-SAT with an eighth of its work limit still got 96% out.
10. **The conclusions do not rest on the assumed values.** Varying the 50 assumed parameters in nine groups (19 settings) changed the completed banks by at most one, and never which arm is ahead.
11. **The core transfers, and part of what a policy learns transfers with it.** The laboratory and the warehouse ran on the unchanged core; a policy trained on the other two domains repaired more gaps than an untrained one in each domain, but not as many as one trained on the domain.
12. **The wider remedies add little.** Letting a flight leave late saved 4 banks, too few to be significant; joint repair and full replanning as the last symbolic step changed no episode, also under combined disruptions.
13. **The results reproduce and hold over seeds.** Rerunning the CPU campaign gave the identical trace in every episode compared; with the 20 seeds as units the main comparisons stay significant at the smallest p-value 20 seeds allow, and 20 fresh seeds give the same picture (196 of 199 banks). Two scheduler differences of version 3.3 are not significant over seeds.
14. **On its proposers' own errors the validator errs only on the side of caution.** No harmful repair was admitted; the refusals that look harmless were, apart from five at check 10, repairs that missed a deadline or hid a defect on the record.
15. **The LLM is the answer to unseen kinds of gap.** On held-out families it repaired 46 of 49 gaps against 34 for the held-out policy, and every gap of T5 and T6; combined disruptions and aprons up to 25 aircraft were handled with the cost dominated by scheduling.
16. **On all ten families the LLM is rarely needed and, validated, never harmful.** With retrieval and validation the main model was asked at 47 of 199 banks and completed 194 of 199, the second model 47 of 199 and 194 of 199. Their errors, finishing a refuelling on a failed hydrant unit and calling a standby crew that cannot be called, were refused every time, nearly always at check 5. On the banks the ChatHTN-style baseline has run, the ladder with the same model completes 41 banks that the baseline loses and the baseline 1 that the ladder loses: +22.9 points (95% CI +18.1 to +27.1 over seeds; Holm p = 3.7 × 10⁻⁴).

## Limitations

The limitations below are those of the system and of the evidence, in that order. Each is stated where it matters in Chapter 4.

**Of the system and the model**

- **All guarantees are relative to the model.** The validator proves that a repair is safe in the simulated apron as encoded: rules C1-C10, the durations, the procedures in the corpus. It cannot vouch for anything the model leaves out, and a wrong rule in the model is a wrong check.
- **Simulation, not operations.** The apron is generated, not recorded. Of its 111 parameters with a basis, 14 come from published data, 47 are design choices and 50 are assumptions with no public figure (varied in Section 4.11); the disruptions are designed families, not incident logs, and banks that cannot be flown undisturbed are redrawn.
- **A reduced first layer of the apron.** Apron v0 has 10 stands, 4 aircraft types and rules C1-C10; the full model (M7: 20 stands, 6 types, C11-C25, operational messages, staff and costs) and families T11-T44 are not built.
- **The validator can be too cautious.** Check 10 replans the rest of an aircraft from the current state, and the library has no method that loads with units already positioned; in T5 seed 26 (and on the fresh seeds in T5 seed 47) this refused a correct repair. Keeping the work under way (A73) removes these refusals. Because the problem was found on test data, the evidence for the change comes from the fresh seeds, and the change lost one bank of the combined disruptions (C4 seed 42), whose cause is not yet resolved.
- **The procedure corpus is synthetic**, written from the encoded model; check 9 therefore cannot catch anything the model does not already encode.
- **RL-1 is a compact log-linear policy, not a fine-tuned LLM**, because no GPU was available; its features are hand-designed, and it can only produce repairs whose kind it has seen (Section 4.7).
- **The other domains are small.** The laboratory (L1-L10) is a first layer on the new core, not the full RT-PCR model of the end-term report, and the warehouse has four families. In both, every family ends the same way on every seed, so they are evidence from 14 families, not from 280 independent episodes.

**Of the evidence**

- **The LLM on all families is not complete in every arm.** The providers' rate limits (HTTP 429 for hours at a time from the main model's; 200,000 tokens a day per account on Groq's free tier for the second model) left 24 of the main model's 1,000 episodes and 11 of the second model's 800 unrun at the time of this report, nearly all of them banks where the model is asked. Comparisons use only the banks both arms ran. The second model's T5 and T6 banks with retrieval come from the version 3.3 run. Two mid-sized open models were used through hosted services; larger or closed models were not tried.
- **The unvalidated arms meet a simulator that keeps its rules.** A rule-breaking step would be refused at dispatch rather than executed; none was attempted, so the ablation measures what validation would have refused, not what an airport would have suffered.
- **The retrieval ranking was chosen on the training gaps**, so its full coverage there is not an estimate for new gaps; the live LLM arms are the test.
- **The classical planners saw no timing.** Fast Downward and PANDA ran on an export of the apron without the scheduler's part, and at a gap they were given the whole bank; a task cut down to the aircraft concerned was not tried.
- **Scheduling baselines written for this study.** The dispatching rules compared with CP-SAT are plain rules written from the same model, not tuned or commercial ground-handling systems.
- **Sample sizes.** The campaign has 20 seeds, each reused across the ten families (199 paired disrupted banks per full arm). Treated as the units of inference (bootstrap over seeds, exact sign-flip test, Holm), they allow no p-value below 1.9 × 10⁻⁶, and a difference of a few banks cannot be resolved; per-family differences are not tested. The figures keep the narrower intervals of version 3.3, which treat banks as independent.
- **The harm label is an outcome.** In the validator's confusion matrix a refused repair counts as harmful if executing it led to a failure. A repair that hides a defect on the record or makes a flight late can still complete the bank and so be labelled harmless (Section 4.13); the label measures operations, not compliance.
- **Synthetic data for learning.** Memory, learned methods and RL-1 are trained on repairs recorded with the reference oracle on generated banks; how they behave on real disruptions is unknown.
- **One machine.** Every number comes from a 6-core laptop without a GPU; runtimes are those of that machine, and the LLM's latency depends on the provider's load (8 to 77 s per request for the same model on one day).

## Future Scope

The remaining work is set out as next versions, each with what it would test and what it needs ({tab:roadmap}).

!table roadmap | Roadmap: the next versions of the system.
| Version | Content | Tests | Needs |
|---|---|---|---|
| v3.4 | The revised check 10 (A73) as the default once its loss in C4 seed 42 is understood; incremental checks 8 and 10, since check 8 dominates validation; the ChatHTN-style baseline and the second model's remaining banks on all families completed | the validator's caution and cost; H5 on every family | time; an LLM quota |
| v4.1 | The full RT-PCR laboratory of the end-term report on the new core (21 compound tasks, 39 methods, 58 primitives, families L0-L18) | H8 on a larger third domain | time |
| v5 | The full apron (M7): 20 stands, 6 aircraft types, rules C11-C25, families T11-T19, operational messages (MVT, LDM, PSM, A-CDM), staff and costs | H1-H3 at full scale | time |
| v5.1 | RL-1 on an open LLM: SFT, DPO and GRPO with TRL and LoRA on a 7-8B model, reusing the recorded data, the reward and the split | H7 in full, on seen and unseen families | a GPU (about 24 GB) |
| v5.2 | The LLM on families T11 and beyond whose gaps reach it, with larger and closed models, and a gap task cut down to the aircraft concerned for Fast Downward | H5 and H6 with more models | an LLM quota or a local GPU model |
| v5.3 | RL-2: shielded dispatch of the next step against CP-SAT | H9 | time; GPU optional |
| v6 | Real-world layer: historical replay of recorded A-CDM days, real procedure documents for check 9 where licences allow, families T20-T44, full-day mode | external validity; check 9 with real content | airport data and documents |

Smaller items that would strengthen the evidence without a new version:

1. **Human review**: an operator interface that shows each admitted repair with its certificate and the checks it passed, for a usability study with apron controllers.
2. **Retrieval**: a learned embedding in place of TF-IDF, tested on gaps not used to choose the ranking.
3. **A mature HTN planner in the loop**: PANDA planning from states reached in execution, to see how much of this study's planner it can replace.
4. **Publication**: the repository and a DOI for the release package, which is ready.

<!-- APPENDICES -->

# Design Decisions of the Final Phase

Every point where the specification was open was decided and recorded in `PLAN.md` with the options considered. The table lists all of them.

!decisions

# Versions, Software and Reproducibility

The repository's history is the version record of the final phase. Each milestone commit has the full test suite passing at that point.

!commits

The main dependencies (managed with uv; Python 3.11):

!versions

Every number in Chapter 4 can be reproduced from the repository; `docs/REPRODUCE.md` gives the command and the output of each result (run results go to `runs/`, which is not under version control; the release package contains them). The LLM arms replay stored answers without a key or a network; new questions need API keys in the environment variables named in `configs/llm_nvidia.yaml` and `configs/llm.yaml`, and the keys are never stored.

```
uv sync --frozen
uv run pytest                                   # the test suite (no network)
bash scripts/reproduce.sh check                 # two test seeds again, trace hashes compared
bash scripts/reproduce.sh                       # everything that needs no network (about a day)
bash scripts/reproduce.sh llm                   # the LLM arms: stored answers first, then new questions
uv run python scripts/analyse.py                # tables, intervals and tests of the campaign
python scripts/paper_figures.py                 # figures
python scripts/build_final_report.py            # this report
python scripts/build_paper.py                   # the journal paper
```

The technical revision's runs (commands and outputs in `docs/REPRODUCE.md`):

```
uv run python scripts/campaign.py run --out runs/v33_review/test        # CPU campaign again (reproduction)
uv run python scripts/campaign.py llm --out runs/v33_review/test        # the main model on T1-T10
uv run python scripts/campaign.py run --arms $(cat fresh_arms.txt) --first-seed 40 --seeds 20 \
       --out runs/v33_review/fresh                                       # fresh seeds
uv run python scripts/campaign.py run --families C1 C2 C3 C4 --first-seed 40 --seeds 20 \
       --arms v3 v3_fix v3_nojoint replan static --out runs/v33_review/combined
uv run python scripts/scaling.py run && uv run python scripts/scaling.py table
uv run python scripts/rl.py lofo_llm --out-dir runs/v33_review/lofo_llm
uv run python scripts/campaign.py llm --arms llm_rag --families T5 T6 --out runs/v33_review/repeat_1
uv run python scripts/review_tables.py --runs runs/v33_review/final --out runs/v33_review/tables
python scripts/paper_tables.py --report --test runs/v33_review/final --skip llm cost
```

# Declaration

We hereby declare that the work presented in this B.Tech. project report has been carried out by us as part of the requirements for the award of the Bachelor of Technology degree at the Institute. The work is original and has not been submitted, in whole or in part, to any other institution for the award of any degree or diploma. We have followed the guidelines prescribed by the Institute for project preparation and have complied with the Institute's Honor Code. All sources of information, including literature, data, ideas, figures and other external materials, have been appropriately acknowledged and cited. We take responsibility for the accuracy and authenticity of the data, analysis, results and conclusions presented in this report.

!table contribution | Student-wise contribution (as stated in the end-term report).
| Student | Major contribution |
|---|---|
| Suhani Bansal (2023ME20411) | HTN planner, CP-SAT scheduler and STNU temporal check; simulators; Domain C model and instance generator; warehouse domain |
| Tanvi Nagar (2023ME20717) | LLM stack; retrieval (RAG-1 to RAG-3); validator v3; RL-1 and RL-2; experiment runner; analysis and figures |
| Joint | Audit of rule identifiers and corpus links; traps and margins; shared state model and validator interface; literature review and report |

**Declaration regarding the use of artificial intelligence.** *To be completed by the students in accordance with the Institute's policy.* For completeness of the record: the code, the experiments and the draft of this report in the final phase were produced with an AI coding assistant (Claude Code) working under the students' direction, and the live repair experiments used open-weight LLMs served by NVIDIA's API catalog and by Groq, as described in Sections 3.9 and 3.16. During the subsequent technical review, ChatGPT assisted the students with code inspection, edits, regression tests and report wording; Claude Code then reviewed and applied that revision, extended the code and ran and reported the new experiments. This declaration is a draft for the students to verify: it does not certify an independent human line-by-line review. The students remain responsible for validating the implementation and all claims before submission.

Date: ______________ Place: ______________

Student 1: Suhani Bansal (2023ME20411) Signature: ______________

Student 2: Tanvi Nagar (2023ME20717) Signature: ______________
