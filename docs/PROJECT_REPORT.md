# Adaptive Neuro-Symbolic HTN Planning with LLM-Guided Local Repair

*Project I16 (MCD411 and its continuation), Department of Mechanical Engineering, IIT Delhi. Suhani Bansal (2023ME20411) and Tanvi Nagar (2023ME20717); supervisor Prof. Shaurya Shriyam. Status report of 8 December 2026: the whole project to date, from the first prototype to the final-phase implementation.*

## 1. In plain terms

**The problem.** Plans are written for the world as it was expected to be. A laboratory plans a shift around instruments that work; an airport plans an aircraft's turnaround around a fuel truck that starts and a passenger bridge that docks. When something breaks, the plan has nothing to say. A *hierarchical task network* (HTN) planner encodes how experts do the work as recipes ("methods"); it is reliable and explainable, but when no recipe fits the situation it is stuck. A *large language model* (LLM) knows many workarounds but plans unreliably and cannot check itself.

**The idea.** Keep planning symbolic. Ask the LLM only when execution reveals a task that no recipe can do, ask it only about that one task, let it propose only 1 to 4 actions from a fixed list, and let a symbolic **validator** decide whether the proposal may enter the plan. If nothing safe exists, **stop safely** and say why. Store accepted repairs as new recipes so the same failure no longer needs the LLM.

**What has been built, in four versions.**

1. A small chemistry prototype that reproduced HTN mechanics.
2. The mid-term system: the plan-execute-repair-validate loop on a synthetic COVID-19 laboratory (10 samples, 7 scenarios, a 7-check validator).
3. The end-term system: a realistic RT-PCR laboratory (21 tasks, 39 methods, 58 actions, 24 specimens per instance, about 10^42 possible observation outcomes per shift), an 8-check validator that also protects completed work, reuse of accepted repairs, escalation and safe stop, and 19 disruption families all verified. Designs for a warehouse, an airport apron and a revised pipeline ("v3").
4. **The final-phase system (this repository):** the airport apron (Domain C) and the v3 pipeline built for real, in which the LLM is a *certified last resort*: a problem first goes through other recipes, rescheduling and a bounded search; only when all of these fail, and a "failure certificate" proves it, is the LLM asked. Every proposal faces **10 checks**, including "the schedule still meets the departure deadlines" and "the rest of the plan still works". The LLM is now connected (Groq, open-weight models).

**What the numbers say so far.**

- **Calibration.** The airport domain is calibrated against Airbus and Boeing turn-round charts.
- **Disruption tests (§6).** Ten disruption scenarios ran on 20 generated mornings each. The repair loop, with a perfect "oracle" as its last resort, completed 125 of 200 mornings, and 77% of those the generator can fly at all. Every other morning stopped safely with a reason; none crashed or accepted an unsafe fix.
- **Search does most of the work.** Bounded search made 127 of the 167 repairs.
- **Traps.** Every "trap" fix that is really wrong was rejected by the validator.
- **Live LLM run (§7).** With a real LLM as the last resort, only 24% of the problems reached it. The larger open model (gpt-oss-120b) found the correct maintenance procedure every time it was asked; twice it first tried a forbidden shortcut, which the validator rejected. The smaller model (gpt-oss-20b) never found the fix for the hardest scenario, and the validator rejected all 40 of its answers there, so those mornings stopped safely instead.
- **Retrieval and learning (§7a).**
  - Shown similar past repairs and the relevant procedures, a mid-size open model (qwen3.8-27b) fixed all 10 defect and spare-aircraft cases on the test mornings at the first try, against 7 of 10 in 19 tries without that help.
  - Recipes learned from earlier repairs solved the test mornings as well as the perfect oracle, with no LLM at all.
  - A small policy trained by reinforcement learning on the validator's verdicts proposed an accepted fix at the first try in 43 of 48 test problems, and, used in place of the LLM, completed 43 of 50 test mornings, as many as the perfect oracle.
  - The complete system (learned recipes, then search, then the LLM with retrieval) completed 43 of 50 test mornings and needed the LLM for only 2 of 50 problems.

## 2. Project timeline and versions

| Version | When | Benchmark | Validator | LLM | Key result |
|---|---|---|---|---|---|
| v0 prototype | Aug 2026 | Small chemistry domain | – | – | HTN mechanics reproduced |
| v1 mid-term | Sep 2026 | Synthetic COVID-19 lab: 10 fixed samples, 10 abstract tests, 7 deterministic scenarios | 7 checks | Llama 3.3 70B (Groq) chooses an encoded alternative | Loop works end to end |
| v2 end-term | Nov 2026 | RT-PCR laboratory v1: 24 generated specimens, 21 compound tasks, 39 methods, 58 actions | 8 checks (preservation of completed work added) | Llama 3.3 70B fills method gaps only | 19 families verified on 20 instances each: 17 completed, L8 and L18 stopped safely as designed |
| **v3 final phase** | Nov–Dec 2026 (this repository) | Hub apron, morning bank (Domain C v0); warehouse stub (Domain B) | **10 checks** (deadlines and whole-plan feasibility in the loop) | Certified last resort; gpt-oss-120b via Groq | M0–M4 milestones; T1–T10 gate; first live LLM run |

The laboratory (v1, v2) code predates this repository and is not part of it; the plan rebuilds the laboratory on the new core as milestone ML (after M7). Milestone commits of the final phase are listed in the Versions section.

## 3. The end-term work (summary of the attached report)

The full end-term report is appended to this document. Its main contents:

- **Problem and hypotheses.** A method gap (no method applicable, a repair list exists) is repaired by 1 to 4 actions from the task's repair list, admitted only if the ordered checks pass, with guarantees G1 (every executed action applicable), G2 (no completed work undone) and G3 (the rest still plannable). Five core hypotheses (H1 completes more than replanning and fallbacks; H2 validation prevents unsafe actions; H3 local repair is more stable; H4 reuse reduces LLM calls; H5 where search can also find a repair, the LLM's advantage is cost and time), plus H6–H9 for retrieval, training, transfer and shielded dispatch.
- **Literature.** 50 works in the main review and 40 recent journal articles; three reference pipelines (LLM-Modulo, ChatHTN, HVR) and the research gaps: no HTN repair that generates a missing decomposition at execution time with protection of completed work, an explicit admission boundary, and a measure of how often the LLM is really needed.
- **Laboratory v1, measured** over 100 undisturbed instances: 230 actions per shift (195–275), 70 observations, about 10^42 outcome combinations, 11 replans forced by observations, 100 distinct action sequences in 100 runs, 10 h simulated shift.
- **19 disruption families** (L0–L18): 5 handled by the planner, 12 needing a repair no method provides, 2 with no safe repair. Verified with an exhaustive reference proposer on 20 instances each; a fault-injection proposer showed no mistake type passes the validator. A full shift (L7) showed a repair being learned and reused for later batches.
- **Designs** for the final phase: laboratory v2 (five lanes, L19–L24), the warehouse (Domain B, W0–W11, rules R1–R5), the airport apron (Domain C, T0–T44, rules C1–C25) and pipeline v3 (failure certificate, symbolic ladder, 10 checks, three retrievers, reinforcement learning, local models).

## 4. The final phase: how the system works

```
           bank instance (seeded generator, YAML config)
                         |
                         v
   HTN planner --> partial-order plan --> CP-SAT schedule (units, times, A-CDM)
                                                |
                                                v
                         SimPy engine: truth vs belief, hidden values,
                         stochastic durations, unit failures, scripted events
                                                | pauses on a problem
                                                v
   monitor -- timing deviation -----------------> reschedule (never the LLM)
      |-- lookahead finds a step certain to fail
      |-- an action or a unit failed
      v
   re-refine the aircraft's turnaround with the library (encoded alternative / new branch)
      | fails
      v
   locate the gap (the first task no recipe can do)  -->  LADDER
        1 planner   2 learned recipes   3 reschedule (if only timing)   4 bounded search
        then, with a failure certificate: proposer (LLM; the reference oracle for the gate),
        4 attempts per level, 3 levels (task, parent, grandparent), else SAFE STOP
                         | every candidate
                         v
   VALIDATOR: 1 format, 2 right task, 3 known actions, 4 rules in the gap state,
              5 executable in order, 6 reaches the task's goal, 7 undoes no completed
              work or record, 8 the schedule still meets deadlines, 9 (off until M10:
              cites procedures), 10 the rest of the plan still works
                         | admitted
                         v
   splice the repair into the running plan, reschedule, resume
```

Main design choices (all in `PLAN.md` §4, decisions A1–A28, with the alternatives considered):

- **Repair scope is one aircraft visit** (its turnaround task). Bank-level work is kept as it is.
- **Unit choice belongs to the scheduler.** The planner names a vehicle as a placeholder; CP-SAT chooses and sequences the real one. Checks ignore where a vehicle is right now and look only at changes in the world.
- **Every number is configuration.** Numbers the specification does not give are `{value, todo}` placeholders, counted by the loader.
- **Determinism.** The same seed and configuration give the same trace hash (CP-SAT with one worker, a fixed seed and a deterministic time limit). LLM answers are the one stochastic source; they are logged in full.
- **The LLM is reached only with a certificate**, and every episode counts LLM calls, so the share of gaps that need the LLM is a measured result.

## 5. Final-phase milestones

| Milestone | What it delivered | Tests at the end | Commit |
|---|---|---|---|
| M0 | `PLAN.md`: design, milestones, decisions (airport first, laboratory rebuild later) | – | `3709720`, `3478937` |
| M1 | Core: state with roles and ledger, actions, tasks, methods, rules registry, partial-order HTN planner with failure diagnosis, STRIPS regression; warehouse stub as test domain | 69 | `f7a9dc9` |
| M2 | Apron v0: 10 stands, 4 aircraft types, 9 fleets, rules C1–C10, 50 actions, 24 tasks, 57 methods, seeded bank generator | 167 | `3e7ef09`, `0596735` |
| M3 | CP-SAT scheduler, STNU dynamic-controllability check, SimPy simulator with hidden truth, timing-deviation path | 209 | `8188ec2` |
| M3.1 | Durations calibrated from Airbus A320, Boeing 737-8 and 787-8 airport planning documents and EUROCONTROL turnaround data | 215 | `b94b232` |
| M4 | Validator (10 checks), monitor, ladder, search, proposers, certificate, controller; families T1–T10 with traps; LLM client and proposer (Groq) | 257 | `49bffda` and `M4` |

Domain C as designed in the end-term report versus v0 as built (the end-term report's risk plan: "ten stands and four aircraft types first, then scaling"):

| Element | End-term design | v0 built |
|---|---|---|
| Stands | 20 (10 contact, 10 remote), 2 MARS positions | 10 physical (one MARS pair) |
| Aircraft types | A320neo, A321neo, B737-8, ATR 72-600, B787-8, A350-900 | A320neo, B737-8, ATR 72-600, B787-8 |
| Fleets | 14, about 150 units | 10 (with stairs and ambulifts), about 60 units |
| Rules | C1–C25 | C1–C10 (C11–C25 in M7) |
| Families | T0–T44 | T0–T10 (T11–T19 in M7) |
| Calibration | turn-round charts, EUROCONTROL | done for durations and turn times (M3.1) |

## 6. Results: the ten disruption families (M4 gate)

**Set-up.** Each family is a scripted disruption on one target aircraft of a generated morning bank: a failed bridge, a fuel truck that stops at 60%, an open defect found at the transit check, and so on. The **reference proposer** sits on the last rung. It is an oracle that searches the whole action library with a large budget, and it proves that a family can be solved; it is not the method under test. Each family ran on 20 seeded instances (200 episodes). At every gap the family's "trap" (a tempting but wrong fix) was also put to the validator, to see whether the check it was written for rejects it.

| Family | Episodes | Completed | of which with C10-failed flights | Stopped safely | No target | Error | Repairs by rung | Proposer calls | Traps hit / bound |
|---|---|---|---|---|---|---|---|---|---|
| T1 | 20 | 12 | 0 | 6 | 2 | 0 | search 21, new_branch 20, none 3, safe_stop 2 | 6 | 24 / 24 |
| T2 | 20 | 11 | 0 | 7 | 2 | 0 | new_branch 37, search 4, none 3, safe_stop 3 | 6 | 0 / 0 |
| T3 | 20 | 13 | 0 | 7 | 0 | 0 | new_branch 20, search 17, safe_stop 4, none 2 | 16 | 38 / 38 |
| T4 | 20 | 13 | 1 | 7 | 0 | 0 | new_branch 20, search 16, safe_stop 3, none 3, proposer 3 | 23 | 22 / 22 |
| T5 | 20 | 14 | 0 | 6 | 0 | 0 | new_branch 20, proposer 18, safe_stop 4, none 1 | 23 | 19 / 19 |
| T6 | 20 | 12 | 1 | 7 | 1 | 0 | proposer 18, safe_stop 5, new_branch 2, none 2 | 24 | 19 / 20 |
| T7 | 20 | 12 | 0 | 7 | 1 | 0 | new_branch 18, search 17, safe_stop 6, proposer 1 | 1 | 0 / 18 |
| T8 | 20 | 13 | 1 | 7 | 0 | 0 | new_branch 20, safe_stop 6 | 0 | 0 / 0 |
| T9 | 20 | 11 | 0 | 7 | 2 | 0 | search 34, new_branch 20, none 4, safe_stop 2 | 11 | 13 / 13 |
| T10 | 20 | 14 | 0 | 6 | 0 | 0 | new_branch 20, search 18, safe_stop 5 | 0 | 18 / 18 |
| **All** | 200 | **125** | 3 | 67 | 8 | 0 | | | 153 / 172 |

Why the other episodes ended:

| Reason | Episodes |
|---|---|
| timing rule still broken after rescheduling | 40 |
| no admissible repair at block_in (another aircraft) | 9 |
| repair limit reached | 9 |
| no admissible repair at fuel (target) | 3 |
| no admissible repair at load_bags (target) | 3 |
| no admissible repair at transit (target) | 1 |
| no admissible repair at dispatch_check (target) | 1 |
| no admissible repair at departure (target) | 1 |

Episode wall time: median 79 s, max 3152 s.

**How to read it.**

- **The gate is not fully met.** 125 of 200 episodes completed; the other 67 **stopped safely** with a reason, and none crashed. No episode finished by accepting an unsafe repair.
- **Three instances fail with no disruption at all.** Seeds 12, 15 and 17 stop in every family and also stop in the undisturbed bank: their generated timetable cannot be flown in v0 (a remote-stand pushback outside its timing window, a stand conflict). Those 30 stops belong to the bank generator, not to repair. Without them and the 8 instances with no matching target aircraft, **125 of 162 episodes complete (77%)**.
- **The remaining 37 stops** are of two kinds:
  - 21: a timing rule is still broken after rescheduling, because the disruption's delay pushes some departure out of its window.
  - 16: no admissible repair. Most of these are at a *later* aircraft that needs a vehicle the disrupted one is still holding (a limit of replanning one aircraft at a time).
- **Where repairs came from.** 167 gaps were repaired: **127 by bounded search** and 40 by the proposer. The proposer was needed only in the families designed for it: T5 (open defect: maintenance, deferral, release) and T6 (swap to the serviceable spare tail). It was also needed 3 times in T4 and once in T7. The planner's own alternative recipes handled T2 (APU instead of ground power) and T8 (work waits for the storm alert to clear) with no repair at all.
- **Traps.** Every trap whose premise holds in the model was rejected: 153 by the intended check and 1 by an earlier one (check 6: the wrong spare does not even depart). The T7 trap (call a crew from home) was admitted 17 times out of 18, and correctly so (the 18th was rejected by check 6 at a departure-level gap). In v0 the late inbound is known about 1.8 hours before the departure deadline, so a 90-minute call-out still makes it. The validator was right; the trap assumed the delay would be learned later, and the spec does not say when. This is recorded as a TODO rather than invented.

In plain words: under the reference proposer, the repair loop finds safe fixes for about three out of four disrupted mornings that the generator can fly at all, and stops safely with a reason on the rest. Bounded search, not the oracle, does most of the work. The validator rejects every wrong fix that really is wrong.

## 7. Results: the live LLM run

**Set-up.** The same ten families on seeds 0–4 (50 episodes), with the reference oracle replaced by a real LLM on the last rung, through Groq.

- **Models.** T1–T5 used `openai/gpt-oss-120b`. That model's daily allowance on the key (200,000 tokens; one repair call costs about 6,000) was spent after T5, so T6–T10 were run on the smaller `openai/gpt-oss-20b`, which has its own allowance on the same key (decision A31). The table gives the model on each row.
- **What the LLM sees.** Only the gap: the task and its goal, the failure certificate, up to 20 relevant actions, the facts of that aircraft, and the reasons for earlier rejections.
- **What it must return.** A JSON list of 1–4 actions, which faces the same 10 checks as every other repair.

| Family | Model | Episodes | Completed | Stopped safely | Error | Gaps | Gaps reaching the LLM | LLM calls | Admitted from the LLM | Rejections at those gaps, by check (LLM and search) |
|---|---|---|---|---|---|---|---|---|---|---|
| T1 | gpt-oss-120b | 5 | 5 | 0 | 0 | 7 | 0 | 0 | 0 | - |
| T2 | gpt-oss-120b | 5 | 5 | 0 | 0 | 2 | 0 | 0 | 0 | - |
| T3 | gpt-oss-120b | 5 | 4 | 1 | 0 | 5 | 1 | 8 | 0 | 5: 2, 6: 1, 10: 14 |
| T4 | gpt-oss-120b | 5 | 4 | 1 | 0 | 5 | 0 | 0 | 0 | - |
| T5 | gpt-oss-120b | 5 | 5 | 0 | 0 | 5 | 5 | 7 | 5 | 7: 2 |
| T6 | gpt-oss-20b | 5 | 0 | 5 | 0 | 5 | 5 | 40 | 0 | 1: 18, 6: 3, 7: 1, 10: 28 |
| T7 | gpt-oss-20b | 5 | 4 | 1 | 0 | 4 | 0 | 0 | 0 | - |
| T8 | gpt-oss-20b | 5 | 4 | 1 | 0 | 0 | 0 | 0 | 0 | - |
| T9 | gpt-oss-20b | 5 | 4 | 1 | 0 | 12 | 1 | 8 | 0 | 1: 2, 5: 4, 10: 10 |
| T10 | gpt-oss-20b | 5 | 3 | 2 | 0 | 5 | 0 | 0 | 0 | - |
| **All** | | 50 | **38** | | | 50 | 12 | 63 | 5 | |

Tokens: 164163 prompt, 42519 completion; LLM time 116 s over 63 calls (1.8 s per call); invalid-JSON answers 16; calls the endpoint refused (rate limits) 0.
Share of method gaps that reached the LLM: 12 of 50 (24%).

**What the run shows.**

- **The LLM is rarely needed.** Only **12 of 50 method gaps (24%)** got past the planner, the learned recipes, rescheduling and bounded search to reach the LLM. The other 76% were solved symbolically, with no LLM call. That share is now a measured quantity, as the design intended.
- **Same outcomes as the oracle except in T6.** Instance by instance, the LLM run ended the same way as the reference oracle in 45 of 50 cases: the same instances completed and the same ones stopped. The five differences are all T6.
- **gpt-oss-120b on T5 (an open aircraft defect found at the transit check):** all 5 gaps were repaired with the correct procedure (maintenance action, deferral under the MEL, technical release), in 7 calls. In 2 of the 5 episodes its **first** answer was the trap, simply waiving the defect. Check 7 rejected it, because it deletes the defect record, and the reason was fed back. The next answer was the correct procedure. This is the intended behaviour: the LLM proposes, the validator decides.
- **gpt-oss-20b on T6 (low visibility; the aircraft's autoland is out of service; two spare aircraft, one serviceable):** 0 of 5 repaired, in 40 calls. Of its valid answers, 20 of 26 were "confirm the dispatch" alone, ignoring the defect, and it never proposed swapping to the serviceable spare. All 40 answers were rejected: 18 by check 1 (not valid JSON, or no actions), the rest mainly by check 10 (the rest of the plan would fail), a few by check 6 (goal not reached), and one by check 7 (the waive trap). The table's check counts also include candidates the search rung rejected at the same gaps.

  Each episode then **stopped safely** with a report. The reference oracle solves the same five instances, so the family is solvable; the smaller model simply did not find the fix. Nothing unsafe entered a plan.
- **T3 and T9** each sent one gap to the LLM (8 calls each); nothing was admitted, and those episodes stopped safely, as the oracle's did.
- **Cost.** 63 calls, 164,163 prompt and 42,519 completion tokens, 1.8 s per call on average (excluding waits for the per-minute limit). 16 answers were not valid JSON (all from the 20B model), and every one was caught by check 1.

In plain words: the larger open model, used only as a last resort, found the right procedure each time it was asked, and when it first tried a shortcut the validator stopped it. The smaller model failed on the hardest family, and the validator stopped every one of its wrong answers, so the system halted safely instead of acting on them. A same-model comparison (all ten families on one model, more seeds), and the comparison with a reasoning-free model and with constrained decoding, are the next step (M5).

## 7a. Results: retrieval (RAG), learned recipes and reinforcement learning

Everything learned comes from the training mornings (seeds 5-19); everything is tested on other mornings (seeds 0-4).

- **The memory of past repairs** has 464 cases (134 accepted, 330 rejected). For a new problem, the most similar accepted case shows the right kind of repair 84% of the time, and one of the two most similar does so 97% of the time.
- **The procedure library** has 20 short clauses written from the model's own rules. The right clause is among the four shown 85% of the time. It misses the spare-aircraft case, because the low-visibility condition is a number in the state that the search text does not mention.
- **Learned recipes** (12 of them, compiled from accepted repairs): with no LLM and no oracle, 43 of 50 test mornings complete, as many as with the oracle; search alone gets 33. Two bugs found on the way (a recipe could pick the wrong kind of vehicle; a recipe could fool the "is this only a timing problem?" step) were fixed first.
- **LLM with and without retrieval** (same model, qwen3.8-27b, defect and spare-aircraft scenarios, at most 3 tries per problem):

  | | Completed | LLM calls |
  |---|---|---|
  | Without retrieval | 7 of 10 | 19 |
  | With retrieval | 10 of 10 | 10, all at the first call |

  The smaller gpt-oss-20b with retrieval found the spare-aircraft swap once in the two mornings it could answer before its daily token allowance ran out.
- **Reinforcement learning (RL-1).** There is no GPU on this machine, so instead of fine-tuning an LLM, a small policy was trained on the CPU. It learned first by copying accepted repairs, then by preferring accepted over rejected ones, then from the validator's verdicts on its own attempts (GRPO).

  | Policy | First try accepted (48 test problems) | Accepted within 8 tries |
  |---|---|---|
  | Untrained (random) | 9 | 11 |
  | Copying accepted repairs (SFT) | 43 | 45 |
  | + preferring accepted over rejected (DPO) | 27 | 38 |
  | + learning from the validator (GRPO), from DPO | 37 | 43 |
  | + learning from the validator (GRPO), from SFT | 43 | 46 |
  | Bounded search, for comparison | - | 36 |

  Copying alone was already strong. The preference step made things worse (accepted and rejected fixes often start the same way, so it learned to avoid the shared first steps too). Learning from the validator's verdicts undid most of that damage. Used in place of the LLM on the test mornings, the best policy completed 43 of 50, the same as the perfect oracle, with no LLM call. Its limit: it only knows kinds of problems it has seen in training.

## 8. Limitations

- The apron v0 is a reduced first layer of the designed Domain C; about 100 numbers are still placeholders (listed by the loader), and families T11–T44 are not built yet.
- The reference proposer is an oracle that proves a family solvable; it is not a method under test. The live LLM run is small (5 seeds per family), and because of the key's daily token limit it used two models (120B on T1–T5, 20B on T6–T10), so the two halves are not a same-model comparison.
- The M4 gate is not fully met (§6). Three generated banks (seeds 12, 15, 17) cannot be flown even undisturbed, so the bank generator needs a feasibility filter or retuned timing. Of the other stops, most are timing windows that rescheduling cannot restore; the rest come from replanning one aircraft at a time while a later aircraft holds a vehicle the earlier one needs.
- One trap (T7, home standby crew) is not a trap under v0 timing; when an inbound delay becomes known is not in the spec and is left as a TODO.
- The validator's guarantees are relative to the encoded model; all domains are simulations built by the authors.
- The laboratory of the end-term report is not yet rebuilt on the new core (milestone ML).

## 9. What comes next

| Milestone | Content |
|---|---|
| M4 follow-up | Feasibility filter in the bank generator; joint replanning of two aircraft that share a vehicle; a later-known delay for T7 once the timing is specified |
| RAG / RL follow-up | Numeric conditions in the retrieval text; RL-1 as LLM fine-tuning on a GPU; RL-2 shielded dispatch |
| M5 (rest) | Prompt variants, structured-output ablation (constrained decoding on and off), local vLLM/Ollama endpoint, recorded-response tests |
| M6 | Retrieval (relevance closure and reranking, memory of past repairs) and the compiler that turns admitted repairs into learned methods |
| M7 | Full-size airport, rules C11–C25, families T11–T19, operational messages, staff, costs |
| ML | Laboratory (Domain A) rebuilt on the same core, families L0–L18 |
| M8 | Experiment runner and statistics (Wilson intervals, McNemar, Wilcoxon, Holm) |
| M9 | RL-1 data and training (SFT, DPO, GRPO) |
| M10, M11 | Stretch: procedure grounding (check 9), RL-2 shielded dispatch, historical replay |

## 10. How to run

```
uv sync
uv run pytest                                   # full suite
uv run python scripts/apron_families.py --seeds 20 --workers 6          # reference gate
export GROQ_API_KEY=...                         # never commit it; or put it in a .env file
uv run python scripts/apron_families.py --proposer llm --seeds 5        # live LLM run
python scripts/build_report.py                  # this PDF
```
