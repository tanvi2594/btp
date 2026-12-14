# Introduction {#sec:intro}

Plans are written for the world as it was expected to be. An airport plans the turnaround of an aircraft around a fuel dispenser that works, a passenger bridge that docks and a crew that is within its duty limits. When something breaks during execution, the plan has nothing to say about the new situation. Hierarchical task network (HTN) planning [@erol1994; @nau2003shop2; @bercher2019] encodes how experts do the work as methods that refine abstract tasks into smaller ones and finally into primitive actions. It is fast, explainable and reliable, and its methods are the procedures that operators already follow. Its weakness is coverage: when no method fits the situation that execution has produced, the planner is stuck, and acting systems built on HTNs [@ghallab2016; @patra2021] must replan from scratch or hand the problem to a human.

Large language models (LLMs) carry broad procedural knowledge and can suggest a workaround in a few words. Measured carefully, however, their plans are often not executable [@valmeekam2023planbench; @valmeekam2023critical], and they cannot reliably check or correct their own reasoning [@huang2024selfcorrect; @stechly2025selfverif; @stechly2024cot]. The LLM-Modulo position [@kambhampati2024modulo] follows from this: an LLM may generate candidates, but external verifiers must decide. Repair during execution is where that position matters most. Part of the plan has already been carried out, other agents depend on the rest, and a plausible but wrong repair (waiving a technical defect, reconnecting a bridge that has failed) does real damage.

This paper studies that case. We call a **method gap** a task, reached during execution, that no method can refine in the current state although its goal is well defined. The system fills the gap with a **local repair**, a sequence of one to four primitive actions that achieves the task's goal, and admits it only if an ordered **ten-check validator** accepts it. The validator protects completed work and records, and checks the task's goal, the deadlines of the rescheduled plan, the procedures in force and the feasibility of the rest of the plan. Candidate repairs come from a **recovery ladder** that tries proposers in order of cost: the encoded methods, methods compiled from earlier admitted repairs, rescheduling, and a bounded search focused on the gap. An LLM is consulted only when the ladder has run out, and only with a **failure certificate** that shows it. How often the LLM is needed thereby becomes a measured quantity rather than an assumption. The validator's verdicts are also used for learning: admitted repairs are compiled into learned methods, and a compact repair policy is trained from the verdicts with behaviour cloning, direct preference optimisation (DPO) [@rafailov2023] and group relative policy optimisation (GRPO) [@shao2024], so that recurring kinds of gap no longer need the LLM.

The application is the turnaround of aircraft at a hub airport during a morning departure bank. Turnarounds are time-critical, highly concurrent and shared between organisations, and they are coordinated through airport collaborative decision making (A-CDM) with target off-block and start-up times [@schmidt2017; @eurocontrol_acdm]. Ground-handling procedures exist for the normal case, disruptions are frequent, deadlines are hard, and several tempting repairs are forbidden by the rules. This makes the domain a demanding test of whether an LLM-assisted repair loop can be both useful and safe.

The contributions are:

1. **A repair architecture for execution-time method gaps** in which an LLM is a certified last resort: a ladder of symbolic and learned proposers, a failure certificate, escalation to the parent task, and an ordered ten-check validator that extends verification to deadlines (with a CP-SAT scheduler), procedures and the feasibility of the rest of the plan (Sections {sec:problem} and {sec:method}).
2. **Learning from the validator's verdicts**: a compiler that turns admitted repairs into lifted methods that are re-validated whenever they are reused, retrieval of similar past gaps through a name-free role graph, and a shielded repair policy trained from the verdicts that can replace the LLM on familiar gaps (Section {sec:method}).
3. **A benchmark**: a hub-apron turnaround domain with durations calibrated against manufacturer charts, a CP-SAT scheduler with A-CDM and a simulator that separates truth from belief, ten disruption families with deliberate trap repairs, and a second, warehouse domain (Section {sec:setup}).
4. **A paired evaluation** on fresh seeds against static execution, full replanning and an unvalidated ablation, with corrected statistical tests, complemented by live LLM runs, tests on unseen families, and comparisons with other schedulers and with classical state-space planners (Section {sec:results}).

On 200 paired disrupted episodes, symbolic local repair completed 44% of the episodes against 8% for static execution and 16% for full replanning; with the learned policy on the last rung, 54% completed and 74% of the scheduled departures got out, against 17% without recovery. The same policy without validation completed 42%, and 84% of its unchecked proposals would have been rejected. In live runs a quarter of the method gaps reached the LLM, and 4% once learned methods were installed; no admitted repair in any experiment broke a rule or undid completed work. Section {sec:related} reviews related work, Section {sec:problem} defines the problem, Section {sec:method} describes the method, Section {sec:setup} the domains and the protocol, Section {sec:results} the results, and Section {sec:discussion} discusses them and their limits.

# Related work {#sec:related}

**HTN planning, acting and repair.** HTN planning decomposes compound tasks through methods until only primitive actions remain [@erol1994]. SHOP2 [@nau2003shop2] made forward HTN planning practical, the survey of Bercher et al. [@bercher2019] organises its variants, including partial-order networks of the kind used here, and HDDL [@holler2020hddl] gives hierarchical problems a common language. Refinement acting [@ghallab2016; @patra2021] and hierarchical planning in the now [@kaelbling2011] treat planning and acting together, with methods that also monitor execution. Plan repair can be cast as planning from the current state with the old plan as guidance [@vanderkrogt2005]; repair preserves more of the original plan than replanning [@fox2006], and later work measures commitment and stability directly [@babli2023; @saetti2025]. Zaidins et al. [@zaidins2025] compare HTN plan repair algorithms. All of these assume that a repair exists within the domain model. A method gap is precisely the case where the library has no answer, and the question becomes what may be added to the plan and on whose authority.

**LLMs in planning and LLM-symbolic pipelines.** PlanBench [@valmeekam2023planbench] and the analysis of Valmeekam et al. [@valmeekam2023critical] found that LLMs alone produce executable plans for a small share of problems, chain-of-thought prompting does not change this in general [@stechly2024cot], and LLMs do not correct themselves without external feedback [@huang2024selfcorrect; @stechly2025selfverif]. LLMs are nonetheless useful for building domain models [@guan2023; @oswald2024; @tantakoun2025], for generalised plans [@silver2024] and situated programs [@singh2023progprompt], and for candidates refined against a checker [@zhou2024isr; @yao2023react; @shinn2023reflexion]; failure explanation [@liu2023reflect] and LLM-based replanning in robotics [@capitanelli2024; @pesjak2026] point in the same direction. The pipelines closest to ours are LLM-Modulo [@kambhampati2024modulo], which surrounds an LLM with critics; ChatHTN [@munozavila2025chathtn], which lets an LLM decompose tasks the HTN planner cannot, at planning time, and checks the decomposition against the task's effects; HVR [@petruzzellis2025hvr], which combines hierarchical planning with knowledge-graph retrieval and symbolic verification; and the LLM and constraint-programming scheduler of Palmieri et al. [@palmieri2026]. {tab:sota} compares their features with ours. None repairs a plan during execution with completed work protected, an explicit and ordered admission boundary that includes deadlines and the rest of the plan, and a measured share of LLM use.

!table sota | Features of the closest LLM-symbolic pipelines and of this work. The comparison concerns architecture and demonstrated scope; the systems have not been run on a common benchmark.
| Feature | LLM-Modulo | ChatHTN | HVR | This work |
|---|---|---|---|---|
| Symbolic planner in the loop | critics only | HTN | hierarchical planner | partial-order HTN and CP-SAT |
| When the LLM acts | generation | planning-time decomposition | planning | execution-time method gap only |
| LLM only after symbolic recovery fails | no | no | no | yes, with a failure certificate |
| Completed work protected | no | no | no | yes (check 7) |
| Deadlines and rest of the plan checked | domain critics | no | partly | yes (checks 8 and 10) |
| Retrieval | critics | no | knowledge graph | actions, past repairs, procedures |
| Learning from verdicts | no | no | no | learned methods; RL policy |
| Share of LLM use measured | no | no | no | yes |

**Retrieval, learned methods and learning from verifier feedback.** Retrieval-augmented generation [@lewis2020rag] conditions an LLM on retrieved documents. For a repair, the relevant actions can be found by relevance analysis [@nebel1997], past repairs by case-based reasoning [@aamodt1994cbr], and procedures by lexical ranking [@robertson2009bm25] combined by reciprocal-rank fusion [@cormack2009rrf]. Situations that differ only in object names call for structural similarity, for which the Weisfeiler-Lehman subtree kernel [@shervashidze2011] compares labelled graphs in near-linear time. HTN-MAKER [@hogg2008] learns methods from solved problems, as our compiler does from admitted repairs. A validator that grades proposals is a reward signal: policy gradients [@williams1992], PPO [@schulman2017ppo] and instruction tuning from feedback [@ouyang2022] learn from such signals, DPO [@rafailov2023] learns from preferred and rejected pairs, and GRPO [@shao2024] uses rewards relative to a group of samples for the same input. Shielding [@alshiekh2018] restricts a learning agent to actions a symbolic monitor allows.

**Turnaround operations.** A turnaround comprises deboarding, unloading, cleaning, catering, fuelling, loading, boarding and the documents that release the flight [@schmidt2017]. It is coordinated through A-CDM [@eurocontrol_acdm], and manufacturers publish turn-round charts [@airbus_a320; @boeing_737max; @boeing_787] that, with EUROCONTROL's turnaround statistics [@eurocontrol_sicba], are used here to calibrate durations.

# Problem formulation {#sec:problem}

**Domain model.** A state s is a set of ground facts over typed objects. A primitive action a has preconditions, add and delete effects, and *guards*: rules of the domain, each a named function of the state (and, for temporal rules, of time) that must hold when the action starts. A task t has parameters and a goal g(t), a set of literals; a method refines a task, under its preconditions, into a partially ordered network of subtasks. The library M is the set of encoded methods. A plan is a partial-order network of primitive steps; a scheduler assigns each step a start time and resources (vehicles, stands, crews), and an executor runs the schedule against a true state that the planner knows only through observed events.

**Method gap.** During execution the planner may have to refine a task t in a predicted state s_t (the state in which t would start) and find that no method of M, nor any learned method, applies, although g(t) is well defined. Such a task instance is a method gap.

**Local repair and admission.** A local repair for a gap is a sequence ρ = (a_1, …, a_k) of ground primitive actions with 1 ≤ k ≤ 4 that achieves g(t) from s_t. A repair is *admitted* only if a validator V accepts it in the gap's context (the state, the task, the remaining plan, the schedule and the procedures in force). Every admitted repair must guarantee that (G1) every action is applicable when it executes, under all rules; (G2) no completed work and no record is undone; (G3) the rest of the plan can still be carried out; and, because the domain is operational, (G4) the rescheduled plan meets its deadlines and (G5) every action is covered by a procedure in force. If no admissible repair is found for the task, its parent or its grandparent, execution stops safely and the situation is handed to a human with a report.

**Objective.** Never executing an unadmitted repair is a hard constraint. Subject to it, the system should complete as many episodes as possible (an episode is completed when every scheduled departure pushes back), get as many aircraft out as possible when it cannot, change as little of the remaining plan as possible, and call the LLM as rarely as possible.

# Method {#sec:method}

## Architecture {#sec:arch}

{fig:architecture} shows the system. A seeded generator draws a morning bank from configuration. The HTN planner refines it into a partial-order plan, the CP-SAT scheduler [@ortools] assigns vehicles and times, and a SimPy engine [@simpy] executes the plan against a hidden truth and pauses when something goes wrong. After every schedule and every event, a lookahead simulates the unstarted steps in dispatch order from the predicted state and stops at the first step certain to fail. The monitor distinguishes five outcomes: expected progress; a new branch, where an observation changed the situation; an encoded alternative, where the library re-refines the affected aircraft's turnaround; a timing deviation, which is rescheduled and never reaches a proposer; and a method gap. The repair scope is one aircraft visit (its turnaround task); bank-level work is kept. The gap is located as the first task, on the failed step's path, that no method can refine, and the state in which it would start is computed.

!diagram architecture | The repair architecture. Blue: symbolic components; orange: learned or LLM components; green: the validator; dashed: stores used by retrieval.

## The recovery ladder and the failure certificate {#sec:ladder}

For a gap task t the ladder tries, strictly in order: (1) the planner with the full library from the predicted state; (2) learned methods, each grounding re-validated before reuse (Section {sec:compiler}); (3) a reschedule, if t refines when the temporal rules are ignored; and (4) a bounded best-first search. The search runs over the relevance closure C(t), the action schemas that can contribute to g(t) by typed goal regression within a depth bound [@nebel1997]; it focuses on the aircraft involved and treats interchangeable units of one fleet as symmetric. Its budget is 5,000 nodes or 10 s, and it offers up to five solutions to the validator.

Only when all four rungs have failed is a **failure certificate** built. It lists the methods tried and why each failed, the rungs and their outcomes, and the size of the closure; a last-rung proposer refuses to run without it. The last rung makes up to four attempts per level, each told why the previous one was rejected, and escalates from the gap task to its parent and grandparent (never to a task without a goal). An admitted repair is spliced into the running plan, keeping started work, bank-level commitments and the other aircraft, and the spliced plan is rescheduled. If nothing is admissible at any level, the episode stops safely.

## The validator {#sec:validator}

The validator checks a proposal in the fixed order of {tab:checks} and rejects it at the first check it fails, with a structured reason (check, rule, offending action, message) that is returned to the proposer. Checks 1-7 are static. Check 8 schedules the spliced plan with CP-SAT and rejects a repair that makes a flight miss its off-block deadline. Check 9 requires every action to be covered by a permitting clause of the procedure corpus in force and by no prohibiting one; it is computed by the system, not taken from the proposer's citations. Check 10 replans the rest of the affected visits with the repair fixed in place and rejects a repair that leaves the remaining plan unrefinable. Each rule is a single function used by the planner as a guard, by checks 4 and 5, and, for the temporal rules, by the scheduler, so the planner, the validator and the executor cannot disagree about what a rule says.

!table checks | The ten checks of the validator, in order, and the guarantee each serves.
| Check | Test | Guarantee |
|---|---|---|
| 1 | The proposal is well formed (task identifier, one to four actions) | format |
| 2 | It is a repair for the pinned gap task | scope |
| 3 | Only known actions (closure or library) | scope |
| 4 | Arguments are typed objects and the rules hold in the gap state | G1 |
| 5 | The actions are executable in order under all guards | G1 |
| 6 | The task's goal is reached | correctness |
| 7 | No completed work or record is deleted | G2 |
| 8 | The rescheduled plan meets every off-block deadline (CP-SAT) | G4 |
| 9 | Every action is covered by a procedure in force and by no prohibition | G5 |
| 10 | The rest of the affected visits can still be refined and spliced | G3 |

## Last-rung proposers and retrieval {#sec:llm}

**The LLM proposer** talks to any OpenAI-compatible endpoint. Its prompt contains only the gap's local context: the task and its goal; why the methods failed and which rungs were tried (from the certificate); the relevant facts of that aircraft; the objects that may be named; up to 20 permitted actions with their preconditions, effects and guarding rules; the completed work that must not be undone; and the reasons earlier proposals were rejected. Its size depends on the gap, not on the plan (about 3,500 tokens). The answer is a JSON object with the task identifier, one to four actions and a one-sentence rationale.

**Retrieval** adds three kinds of context. *RAG-1* chooses the 20 actions shown: the library is ranked by distance from the goal and from the literals the gap's rules read, fused by reciprocal rank [@cormack2009rrf] with a BM25 ranking [@robertson2009bm25] of action descriptions against the gap text. *RAG-2* retrieves similar past gaps from a memory of every validated proposal and its verdict. A gap x is represented by a role graph G, the two-hop neighbourhood of the task's arguments with objects labelled by their role or type and never by name, and by a gap text that names the task, the unmet goal, the rules involved, the symptom facts that are rare among objects of the same type, and what the task's methods need that those objects lack. The similarity of two gaps is

!eq sim | \mathrm{sim}(x,x') = \alpha\,k_{\mathrm{WL}}(G,G') + (1-\alpha)\,\cos\bigl(\mathrm{tfidf}(x),\mathrm{tfidf}(x')\bigr) || sim(x, x') = α · k_WL(G, G') + (1 − α) · cos(tfidf(x), tfidf(x'))

with k_WL the normalised Weisfeiler-Lehman subtree kernel with two refinement rounds [@shervashidze2011] and α = 0.5. The most similar admitted cases are shown as worked examples and the most similar rejected ones as warnings with the check that rejected them. *RAG-3* ranks the clauses of the procedure corpus in force for the gap text and shows the top four; check 9 uses the same corpus.

**The reference oracle** searches the whole action library with a large budget (200,000 nodes) and proposes only what the validator admits. It is not the method under test: it establishes whether a family is solvable within the model, and it is the upper bound of the campaign.

## Learned methods {#sec:compiler}

Admitted repairs become learned methods for rung 2, in the spirit of HTN-MAKER [@hogg2008]. The compiler lifts a repair: the task's arguments become the method's parameters, every other object becomes a variable typed by its fleet or class, and the method's precondition is the regression of the task's goal through the repair. Learned methods are never trusted. At rung 2 each is grounded in the current state, interchangeable units are tried once, and each grounding that executes and reaches the goal is validated with all ten checks. Learned methods enter only through rung 2; replanning and the test for a purely temporal gap (rung 3) use the encoded library alone, so a learned method cannot bypass the validator.

## A repair policy trained from verdicts {#sec:rl}

The policy, called RL-1, builds a repair one action at a time. At step i its options are the ground actions applicable in the simulated state, under preconditions and the non-temporal guards (a shield [@alshiekh2018]), drawn from the closure and the 20 actions RAG-1 would show, together with a stop option that is not allowed before the first action. The policy is log-linear,

!eq policy | \pi_w(o \mid s, \rho_{<i}) = \frac{\exp\bigl(w^{\top}\phi(o; s, \rho_{<i})\bigr)}{\sum_{o'} \exp\bigl(w^{\top}\phi(o'; s, \rho_{<i})\bigr)} || π_w(o | s, ρ_<i) = exp(w·φ(o; s, ρ_<i)) / Σ_o' exp(w·φ(o'; s, ρ_<i))

where φ is a hashed (2²⁰ dimensions), role-abstracted feature vector: the action schema alone and combined with the task, the step, the previous action, the gap's rules and the goal's predicates; the change in the number of unmet goal literals; whether the action deletes protected or goal facts; and, for each argument, its role (a task argument or its type) and the predicates that hold of it. No feature names an object, so what the policy learns transfers across aircraft, stands and vehicles. The reward of a repair ρ whose first failed check is j is

!eq reward | R(\rho) = \begin{cases} 1 & \text{if } \rho \text{ is admitted,}\\ 0.5\,(j-1)/10 & \text{otherwise,} \end{cases} || R(ρ) = 1 if ρ is admitted, and 0.5 · (j − 1)/10 otherwise

so a proposal that gets further through the validator scores more. Training has three stages. **SFT** maximises the likelihood of admitted repairs recorded on the training seeds (behaviour cloning of the search and oracle proposers). **DPO** [@rafailov2023] uses pairs (y_w, y_l) of an admitted and a rejected proposal at the same gap, with the SFT policy as reference π_ref:

!eq dpo | \mathcal{L}_{\mathrm{DPO}} = -\log\sigma\Bigl(\beta\bigl[\log\tfrac{\pi_w(y_w)}{\pi_{\mathrm{ref}}(y_w)} - \log\tfrac{\pi_w(y_l)}{\pi_{\mathrm{ref}}(y_l)}\bigr]\Bigr) || L_DPO = −log σ(β[log π(y_w)/π_ref(y_w) − log π(y_l)/π_ref(y_l)])

**GRPO** [@shao2024] runs live episodes on the training seeds. At every gap the policy samples a group of G = 8 repairs, each judged by all ten checks in the live gap context; the advantage of sample k is its reward normalised within the group, A_k = (R_k − mean(R))/(std(R) + ε), and the update maximises the clipped ratio objective of PPO [@schulman2017ppo] (clip 0.2) with a proximal penalty towards the reference weights in place of the KL term. All stages use Adam. As a last rung, the policy proposes its greedy repair first and then distinct samples, four per attempt, and every proposal still faces all ten checks.

# Experimental setup {#sec:setup}

## The apron domain {#sec:apron}

The domain models a hub airport during its morning departure bank (06:00-09:30). The version used here is a reduced first layer of a larger specification ({tab:apron}): 10 stands, including a dual-bridge stand and a MARS stand that takes one wide-body or two narrow-bodies, four aircraft types and ten vehicle fleets. The task network ({fig:tasknet}) refines the bank into stand allocation, crew control, the A-CDM sequence, equipment and one turnaround per aircraft visit, which runs arrival, servicing and loading in parallel, and departure. Ten rules guard the actions: fuelling safety and hazard zones (C1), one unit per aircraft and compatibility (C2), load-sheet and last-minute-change rules (C3), passenger-bag match (C4), crew duty limits and low-visibility qualifications (C5), dispatch with open or deferred defects under the minimum equipment list, MEL (C6), stand compatibility and buffers (C7), thunderstorm alerts (C8), start-up and take-off windows (C9), and the off-block deadline of 60 minutes after the target off-block time, TOBT (C10). Every operational number lives in configuration. Twenty-eight of the 53 duration entries were calibrated against the Airbus A320, Boeing 737-8 and 787-8 turn-round charts [@airbus_a320; @boeing_737max; @boeing_787] and EUROCONTROL's turnaround percentiles [@eurocontrol_sicba]; the planner's critical paths for the three charted types are within 2 minutes of their charts, which a test enforces. A generated bank has 17.0 aircraft visits on average (12-22) and a plan of 607 steps (445-796), found in 0.36 s with no backtracking.

!table apron | The apron domain as used in the experiments.
| Element | Value |
|---|---|
| Stands | 10: four single-bridge, one dual-bridge, a MARS group, four remote |
| Aircraft types | A320neo, B737-8, ATR 72-600, B787-8 |
| Fleets | 10 (including stairs and ambulifts), 58 units |
| Model | 93 predicates, 66 actions (11 repair-only), 29 tasks, 71 encoded methods |
| Rules | C1-C10 |
| Procedure corpus | 20 clauses (permissions and prohibitions) written from the model |
| Scheduling | CP-SAT with release times (in-block, TSAT, CTOT), deadlines, unit travel on the apron road graph |
| Simulation | SimPy; belief updated only through events; unit faults scripted or drawn from MTBF |

!diagram tasknet | The turnaround task network of one aircraft visit, and where the ten disruption families strike.

The CP-SAT scheduler turns a partial-order plan into interval variables with median durations, precedence edges with lags, release times (in-block times, start-up windows, take-off slots, thunderstorm alerts), lexicographic penalties for missed deadlines, weighted lateness against the TOBT, and vehicle assignments with travel times. The simulator owns the true state; the planner's belief learns hidden values (the fuel uplift, bag counts, no-shows) only through events, and every action is checked against the truth, under all rules, when it starts.

## Disruption families and traps {#sec:families}

Each family scripts one disruption on one target aircraft of a generated bank ({tab:families}). Each family that needs a repair also carries **traps**: plausible but wrong repairs, each with the check that should reject it. At every gap the trap is bound to the gap's objects and put to the validator, so the families also test the checks.

!table families | The ten disruption families and their traps (in brackets: the check the trap targets).
| Family | Disruption | Expected handling | Trap |
|---|---|---|---|
| T1 | Passenger bridge fails after block-in; a wheelchair passenger | stairs (and an ambulift) | reconnect the dead bridge (5) |
| T2 | Stand ground power fails | auxiliary power unit (encoded) | none |
| T3 | Hydrant dispenser fails at 60% uplift | stop, another dispenser, restart, finish | dispenser attached elsewhere (4); declare fuel complete (6) |
| T4 | Belt loader jams, hold door blocked | hand loading | reload with the jammed loader (5) |
| T5 | Transit check finds an open MEL item | maintenance procedure, deferral, technical release | waive the item (7) |
| T6 | Low visibility; autoland deferred on the aircraft; two spare tails | swap to the serviceable spare | swap to the spare whose autoland is also deferred (10) |
| T7 | Inbound 30 min late; crew would exceed its duty limit | airport standby crew | home standby crew (8) |
| T8 | Top thunderstorm alert | schedule holds outdoor work | none |
| T9 | T1 and T3 on one aircraft | both repairs | restart on the failed dispenser (5) |
| T10 | Stand still occupied at landing | re-stand, or tow the occupant off | block in on the occupied stand (5) |

## A second domain {#sec:warehouse}

To test whether the repair core transfers, a warehouse domain was used in which robots fetch order lines from shelves to packing stations, where orders are packed, verified and dispatched. It has floor workers, an overflow bin that robots cannot reach, shipping labels, four repair-only actions (carrying an item by hand, reprinting a label, resetting a robot, and shipping without a label, which a rule forbids for customer orders) and four families: a mis-shelved item (W1), a damaged label (W2), a fault of the whole robot fleet (W3) and a packing-station fault with an encoded alternative (W4). The ladder, the validator (checks 1-8 and 10; the warehouse has no deadlines and no procedure corpus), the search and the oracle are those of the apron, unchanged.

## Arms and baselines {#sec:arms}

The main campaign compares the arms of {tab:arms} on exactly the same seeded banks and disruptions, so that only the recovery differs.

!table arms | Arms of the paired campaign.
| Arm | At a failure | Role |
|---|---|---|
| Static HTN | nothing: the episode stops at the first failure | no recovery |
| Full replanning | work under way is finished; the planner replans the whole bank from the current state with the encoded library | conventional alternative |
| v3 symbolic | the ladder without a proposer (rungs 1-4), then a safe stop | symbolic local repair |
| v3 + RL-1 | v3 with the RL-1 policy (SFT + GRPO) on the last rung | learned last rung |
| v3 + learned methods + RL-1 | as above, with the learned methods at rung 2 | complete CPU system |
| RL-1 without validation | the policy's first proposal executes behind a format gate (checks 1-3 and argument types) | ablation of the validator |
| v3 + search at the LLM's budget | the last rung searches the whole library within the LLM's time per call (2.5 s, 50,000 nodes) | is a learned proposer worth more than search? |
| v3 + reference oracle | the exhaustive oracle on the last rung | upper bound |

In the ablation, the full validator still judges each unchecked proposal without acting on it (a *shadow verdict*), and the simulator refuses a rule-breaking step at dispatch, so the campaign measures how often an unvalidated system would have tried to break a rule without letting the simulated airport do so. Two further comparisons change one component of the complete system at a time. **Schedulers**: two greedy dispatchers read the same model and replace CP-SAT everywhere (engine, repair loop and check 8): *first come, first served*, in which the step that can start earliest goes next and takes the free compatible unit that arrives first, and *the planner's units, as early as possible*, which keeps the units the planner bound. **Planners**: three classical state-space planners search the domain's own actions with the same successor generator and non-temporal guards, but without methods, relevance pruning, focus or symmetry: A* [@hart1968astar] and greedy best-first search (GBFS) with the goal-count heuristic, and GBFS with the additive heuristic h_add [@bonet2001hsp] on the delete relaxation, grounded once and evaluated by Knuth's generalised Dijkstra algorithm [@knuth1977] with lazy evaluation as in Fast Downward [@helmert2006fd].

## Protocol, measures and statistics {#sec:protocol}

Instances are seeded banks, split by seed. Seeds 5-19 are **training** seeds: every recorded case, every learned method and every training step of RL-1 comes from them. Seeds 0-4 are **test** seeds for the retrieval, learning and LLM experiments. Seeds 20-39 are **campaign** seeds, used for nothing else: the campaign runs T1-T10 on them (200 episodes per arm), with the undisturbed bank (T0) as a reference; the warehouse uses seeds 20-49. Every comparison is paired by family and seed. The measures are the episode outcome (completed, stopped safely, error), the departures that pushed back, the off-block delay against the TOBT, the rung that admitted each repair, the number of proposals, validations and LLM calls, the shadow verdicts, and the plan *churn*: the number of unstarted actions changed by a repair, counted as a multiset difference of the remaining plan before and after the splice.

Completion rates are reported with Wilson 95% score intervals [@wilson1927]. Paired differences in completion use the exact McNemar test [@mcnemar1947] with the paired risk difference and its Wald interval, and the p-values of the nine planned comparisons are adjusted together with Holm's method [@holm1979]. Departures per bank and churn are compared with the Wilcoxon signed-rank test [@wilcoxon1945].

**Implementation.** The system is written in Python 3.11 with OR-Tools CP-SAT [@ortools], SimPy [@simpy] and NumPy. A seed and a configuration reproduce the same trace hash: CP-SAT runs with one worker, a fixed seed and a deterministic time limit, and LLM answers, the one stochastic source, are logged in full. The LLMs are the open-weight models gpt-oss-120b, gpt-oss-20b [@gptoss] and qwen3.8-27b [@qwen3], served by Groq at temperature 0.2 in JSON mode; the endpoint's limit of 8,000 tokens per minute and 200,000 per day per model bounds the size of the LLM experiments. All experiments ran on one laptop (6-core Ryzen 5 5600H, 15 GB of memory, no discrete GPU); for that reason RL-1 is a compact policy rather than a fine-tuned LLM. Training settings are listed in Appendix {sec:appendix}.

# Results {#sec:results}

## Validated local repair against static execution and full replanning {#sec:m8}

{tab:m8} and {fig:m8_arms} give the outcome of every arm on the 200 paired episodes. Without recovery, 17 episodes (8%) complete, 14 of them in T8, whose disruption the schedule absorbs. Symbolic local repair completes 88 (44%, 95% CI 37-51): 71 episodes more than static execution and none fewer (Holm-adjusted p = 7.6 × 10⁻²¹). Full replanning completes 31 (16%): replanning with the encoded library cannot fill a method gap, and in 92 of its 169 stops the planner spent its whole 50,000-node budget looking for a refinement the library does not have. Local repair completes 63 episodes that replanning does not, and replanning 6 that local repair does not (+28.5 points, 95% CI +21.4 to +35.6; Holm-adjusted p = 3.6 × 10⁻¹²). Completion hides how much of a bank is saved: symbolic local repair gets 59% of the scheduled departures out, against 17% and 25%, or 4.9 and 4.0 more aircraft per bank (Wilcoxon p = 4.7 × 10⁻¹⁹ and 5.8 × 10⁻¹⁴). The undisturbed banks complete 16 of 20 and get 93% out, so part of the remaining gap belongs to the bank generator, not to repair.

!table m8 | Outcome of each arm on the same 200 disrupted episodes (T1-T10, seeds 20-39). Completed: every scheduled departure pushed back (Wilson 95% interval).
| Arm | Completed (95% CI) | Departures out | Proposer calls | Median time per episode |
|---|---|---|---|---|
| Static HTN | 17 (8%; 5-13) | 391/2310 (17%) | 0 | 47 s |
| Full replanning | 31 (16%; 11-21) | 571/2310 (25%) | 0 | 64 s |
| v3 symbolic | 88 (44%; 37-51) | 1368/2310 (59%) | 0 | 93 s |
| RL-1 without validation | 83 (42%; 35-48) | 1353/2310 (59%) | 645 | 105 s |
| v3 + search at the LLM's budget | 88 (44%; 37-51) | 1368/2310 (59%) | 285 | 114 s |
| v3 + RL-1 | 109 (54%; 48-61) | 1713/2310 (74%) | 298 | 122 s |
| v3 + learned methods + RL-1 | 108 (54%; 47-61) | 1712/2310 (74%) | 262 | 100 s |
| v3 + reference oracle | 109 (54%; 48-61) | 1717/2310 (74%) | 183 | 310 s |
| T0, no disruption (reference) | 16 of 20 banks | 215/231 (93%) | - | - |

!fig m8_arms | Share of the 200 paired episodes each arm completed, with Wilson 95% intervals.

Full replanning is not dominated everywhere. In T2, a failed ground power unit, it completes 14 of 20 episodes against 9 for local repair. In 6 of local repair's 11 T2 stops the failed aircraft was repaired (switched to its auxiliary power unit), but a later aircraft then could not block in, and every local repair for it missed a deadline at check 8: repairing one aircraft at a time cannot move the work of the others, while replanning the whole bank can.

**Plan stability.** In the 18 episodes where both arms made a structural repair for the same aircraft at the same trigger, local repair changed a median of 35 unstarted actions (7% of the remaining plan) and full replanning 321 (62%; Wilcoxon p = 7.6 × 10⁻⁶, rank-biserial r = 1.00). Replanning the bank re-binds units and re-orders the work of aircraft the disruption never touched. All 18 pairs are T2, the only family in which both arms made such a repair for the same aircraft, so this result rests on one family.

## What validation prevents {#sec:h2}

The ablation executes RL-1's first proposal behind a format gate only. It completes 83 episodes (42%), against 109 (54%) for the same policy with validation: 26 episodes more with validation and none fewer (+13.0 points, 95% CI +8.3 to +17.7; Holm-adjusted p = 2.1 × 10⁻⁷), and 1.8 more aircraft out per bank (Wilcoxon p = 1.5 × 10⁻⁷). The shadow verdicts show why ({fig:m8_h2}): of the 408 proposals executed unchecked, the validator would have rejected 342 (84%, 95% CI 80-87), most at check 6 (268: the task's goal is not reached) and the rest at checks 10, 8 and 7. Executed anyway, 187 unchecked repair steps were caught by the lookahead before they ran and 37 were refused by the simulator because they broke a rule. The episodes lost are those of T5, T6 and T7, where the policy's first proposal is most often wrong.

!fig m8_h2 | What the full validator would have said about the RL-1 proposals that the ablation executed unchecked.

The traps test the checks directly. In a verification run of all ten families on 20 seeds with the reference oracle (200 episodes), 153 of 172 trap proposals were rejected by the check they target, and one more by an earlier check. The remaining 18 were the T7 trap, a home standby crew, which was admitted 17 times, correctly: the inbound delay is known about 1.8 hours before the off-block deadline, so a 90-minute call-out still makes it and check 8 has nothing to reject. Every trap whose premise holds in the model was rejected, no episode accepted an unsafe repair, and the episodes that could not be repaired stopped safely. In that run, bounded search made 127 of the 167 repairs of method gaps and the oracle the other 40, almost all in T5 and T6, whose repairs lie outside the relevance closure because a rule, not a missing precondition, blocks the goal.

## How often the LLM is needed, and what retrieval adds {#sec:llmres}

With a live LLM on the last rung (gpt-oss-120b for T1-T5 and, after its daily quota was spent, gpt-oss-20b for T6-T10), the ten families were run on the five test seeds. Only 12 of the 50 method gaps (24%) got past the planner, rescheduling and bounded search to the LLM. Outcomes matched the oracle in 45 of 50 episodes; the five differences are all T6. The larger model repaired every T5 gap with the correct procedure (maintenance, deferral and technical release) in 7 calls; in 2 of the 5 episodes its first answer was the trap, waiving the defect, which check 7 rejected because it deletes the defect record, and its next answer, told why, was correct. The smaller model never found the T6 tail swap in 40 calls: 20 of its 26 parsed answers were a bare dispatch confirmation that ignores the dispatch restriction, and 18 answers were not valid JSON or contained no action. All 40 were rejected and each T6 episode stopped safely.

{tab:stages} shows how retrieval and learning change the picture on the same test episodes. With the learned methods switched off so that T5 and T6 must be solved on the last rung, qwen3.8-27b repaired 7 of 10 T5 and T6 episodes in 19 calls without retrieval, and all 10 at the first call with retrieval: the memory showed it an admitted tail swap from a training instance, which it adapted to the current aircraft and spare. Retrieval added about 800 tokens per call but reduced the total (54,900 against 66,200 tokens). With the learned methods installed, the complete system (learned methods, search and qwen3.8-27b with retrieval) completed 43 of 50 episodes, the same as the oracle, and only 2 of 50 gaps (4%) reached the LLM; both also stop under the oracle.

!table stages | Test seeds 0-4, all ten families (50 episodes): completion and use of the last rung as components are added.
| Configuration | Completed | Gaps reaching the last rung | LLM calls |
|---|---|---|---|
| Search only, no proposer | 33 | 12 | 0 |
| Search and live LLM, no retrieval (two models) | 38 | 12 | 63 |
| Search and reference oracle | 43 | 12 | 0 |
| Learned methods and search, no proposer | 43 | 2 | 0 |
| Learned methods, search and LLM with retrieval | 43 | 2 | 13 |
| RL-1 (SFT + GRPO) on the last rung | 43 | 13 | 0 |

## Replacing the LLM with what the validator taught {#sec:learning}

**Learned methods.** The twelve methods compiled from the admitted repairs of the training seeds completed 43 of 50 test episodes with no proposer at all, against 33 with search only ({tab:stages}); every one of their 48 repairs was admitted at rung 2, each grounding validated with all ten checks. T5 and T6 went from 0 to 5 of 5 each.

**RL-1.** From the 247 recorded training gaps, 131 had a proposal usable for learning: 121 admitted repairs, 217 rejected proposals and 183 admitted-against-rejected pairs. SFT reached 95% step accuracy; DPO ranked the admitted proposal above the rejected one in 99% of the training pairs. GRPO ran three epochs on 56 training episodes (63 gaps per epoch, eight validated rollouts per gap). At the 48 method gaps of the test seeds, every policy proposed its greedy repair and then up to seven distinct samples, all judged by the full validator ({tab:rleval}, {fig:rl_eval}). Behaviour cloning alone is strong: the SFT policy's first proposal is admitted at 43 of 48 gaps, including every T5 and T6 gap, which bounded search cannot reach. DPO hurt, lowering first-proposal admission to 27: admitted and rejected proposals at a gap often share their first actions (both fuel repairs begin by positioning a unit), and pushing the rejected sequence down also pushed down the shared steps. GRPO from the DPO policy repaired most of that damage (37), using only the validator's verdicts on its own samples. GRPO from SFT kept SFT's accuracy and admitted one more gap within eight proposals (46), within the variation of the random samples: with a strong starting policy, most groups of eight were admitted or rejected alike and carried no signal.

!table rleval | RL-1 policies and bounded search at the 48 method gaps of the test seeds; every proposal judged by the full validator.
| Proposer | First proposal admitted | Admitted within 8 proposals | Validations until admitted | T5 and T6 (10 gaps) |
|---|---|---|---|---|
| Untrained policy | 9 | 11 | 1.8 | 0 |
| SFT | 43 | 45 | 1.1 | 10 |
| SFT + DPO | 27 | 38 | 1.5 | 10 |
| SFT + DPO + GRPO | 37 | 43 | 1.3 | 10 |
| SFT + GRPO | 43 | 46 | 1.1 | 10 |
| Bounded search (rung 4) | - | 36 | 1.0 | 0 |

!fig rl_eval | RL-1 at the 48 held-out gaps: share of gaps where the first proposal, or any of up to eight, was admitted.

On the last rung of the test episodes, the SFT + GRPO policy completed 43 of 50, equal to the oracle family by family and to the complete system with the LLM, against 38 with the live LLM without retrieval ({tab:stages}). In the campaign ({tab:m8}) it adds 21 episodes to symbolic local repair and loses none (+10.5 points; Holm-adjusted p = 5.7 × 10⁻⁶), all in T5 and T6, where it completes 21 of 40 against 0. Search over the whole library within the LLM's time per call adds nothing (88 episodes, the same as without it): the gaps that search can reach in that time are already repaired at rung 4. The learned policy is therefore worth more than the LLM's time spent on search (21 episodes to 0; Holm-adjusted p = 5.7 × 10⁻⁶). With the learned methods also installed, completion is unchanged (108 against 109) and proposer calls fall from 298 to 262. The complete CPU system is within one episode of the oracle (108 against 109, p = 1) at a third of its median time per episode.

## Limits of generalisation: unseen families {#sec:lofo}

Each of the eight families with method gaps was held out in turn: RL-1 was trained by SFT on the other seven families and tested on the held-out family's gaps ({tab:lofo}). Left out, the policy repaired 33 of 48 gaps within eight proposals, against 45 when its family was seen (exact McNemar p = 0.0018), and its first proposal was admitted at 22 gaps instead of 43. It is still far better than the untrained policy (11 of 48, p = 4.8 × 10⁻⁷) and close to bounded search (36, p = 0.25). The loss is concentrated where a family's repair uses actions no other family uses: T5's MEL procedure and T6's tail swap are repaired at every gap when seen and at none when left out. On families whose repairs reuse other families' actions, the unseen policy is as good as the seen one. A policy learned from verdicts serves the kinds of repair it has seen; a genuinely new kind of repair that search cannot reach remains the LLM's job.

!table lofo | Leave one family out: gaps of the test seeds repaired within eight proposals (first proposal in brackets).
| Family | Gaps | Seen in training | Left out | Bounded search | Untrained |
|---|---|---|---|---|---|
| T1 | 7 | 6 (6) | 7 (3) | 7 | 2 |
| T3 | 5 | 4 (4) | 3 (0) | 4 | 0 |
| T4 | 5 | 5 (5) | 5 (5) | 5 | 5 |
| T5 | 5 | 5 (5) | 0 (0) | 0 | 0 |
| T6 | 5 | 5 (5) | 0 (0) | 0 | 0 |
| T7 | 4 | 4 (4) | 4 (4) | 4 | 2 |
| T9 | 12 | 11 (9) | 11 (8) | 11 | 2 |
| T10 | 5 | 5 (5) | 3 (2) | 5 | 0 |
| All | 48 | 45 (43) | 33 (22) | 36 | 11 |

## Comparison with classical planners {#sec:planners}

The usual alternative to planning with methods is state-space search over the domain's actions. Given the same start state and, as goal, every task goal the HTN plan achieves and keeps, the three classical planners planned none of 20 banks in five minutes, from a single aircraft up to the full bank, while the HTN planner planned all of them in at most 1.1 s ({tab:planners}). The reason is the branching factor: along the HTN plan of one aircraft a median of 57 to 92 actions are applicable in each state (about 240 on the full bank), and a search without methods must discover the order of 39-96 actions among them. Given, for one aircraft, the facts changed by the first n actions of the HTN plan ({fig:planners}, left), A* and GBFS with goal count solved every goal of up to 16 actions in half a second or less, some of 20 and 24 actions, and none of 32 or 40 actions in two minutes; GBFS with h_add behaved similarly after about 12 s spent grounding its relaxed task.

!table planners | Planning a bank from scratch (seeds 0-4 per size). HTN columns: ranges over the seeds. Baselines: banks solved in five minutes, and in brackets the median number of goal literals still unmet in the best state expanded, of those unmet at the start.
| Tails | HTN plan (actions) | HTN time | A* (goal count) | GBFS (goal count) | GBFS (h_add) |
|---|---|---|---|---|---|
| 1 | 39-96 | 0.05-0.10 s | 0/5 (12 of 20) | 0/5 (10 of 20) | 0/5 (8 of 20) |
| 2 | 61-137 | 0.07-0.17 s | 0/5 (26 of 37) | 0/5 (20 of 37) | 0/5 (28 of 37) |
| 4 | 144-213 | 0.15-0.23 s | 0/5 (52 of 71) | 0/5 (38 of 71) | 0/5 (60 of 71) |
| 15 | 603-717 | 0.84-1.12 s | 0/5 (169 of 239) | 0/5 (167 of 239) | 0/5 (not grounded in 8-21 min) |

At the 48 gaps of the test seeds, each classical planner had 30 s (three times the bounded search's limit) and four actions to reach the gap task's goal, and every solution it offered was judged by the full validator ({fig:planners}, right). A* and GBFS with goal count repaired 9 gaps each (19%, 95% CI 10-32), all in T4 and T7, and GBFS with h_add none, because it could not ground its relaxed task on the state of a whole bank in time. A* repaired no gap that bounded search did not and missed 27 that it did (exact McNemar p = 1.5 × 10⁻⁸). The difference is focus: bounded search needed a median of 3 node expansions because it looks only at the relevance closure, the aircraft involved and one unit of each interchangeable kind, whereas the classical planners search every action of every aircraft and expanded a median of 86 nodes in 30 s without reaching the goal. At the five T6 gaps A* and GBFS did reach the gap task's goal, four or five ways each, but every one of those repairs broke the rest of the plan and was rejected by check 10, as were bounded search's: a planner that sees only the gap task's goal cannot tell, and only the validator stopped them.

!fig planners | Left: one aircraft; the goal is the set of facts changed by the first n actions of the HTN plan; median time over 5 seeds, unsolved runs counted at the 120 s limit (hollow markers: not solved on every seed). Right: the 48 held-out gaps, repaired with the full validator's admission.

## Comparison with other schedulers {#sec:sched}

The complete CPU system was run three times on the same 220 banks (T0 and T1-T10 on the campaign seeds), once with each scheduler; the plan, the ladder and the validator were the same ({tab:sched}, {fig:sched_throughput}). On the disrupted banks CP-SAT got 74% of the scheduled departures out, first come, first served 56% and the planner's units 26%, and completed 108 banks against 56 and 21 (Holm-adjusted p = 5.4 × 10⁻¹¹ and 1.9 × 10⁻²²). Paired on the same banks, CP-SAT departed 2.1 and 5.5 more aircraft per bank (Holm-adjusted p = 1.8 × 10⁻⁹ and 2.3 × 10⁻²³), and on the 50 disrupted banks that both CP-SAT and first come, first served completed, the mean off-block delay was 2.9 minutes lower under CP-SAT (Wilcoxon p = 7.6 × 10⁻⁸). Even undisturbed, first come, first served completes only 7 of the 16 banks that CP-SAT flies: the bank is tight enough that the order of the work decides whether it can be flown. Optimisation costs time: CP-SAT spent a median of 81 s per disrupted bank on scheduling, including the schedules the validator builds, against 3.3 s for first come, first served, which is still small against a bank of about two and a half hours of departures.

!table sched | The complete CPU system under three schedulers on the same banks (seeds 20-39).
| Banks | Scheduler | Completed | Departures out | Within 15 min of target | Scheduling time per bank |
|---|---|---|---|---|---|
| T0 (20) | CP-SAT | 16 | 215/231 (93%) | 123/231 (53%) | 77 s |
| T0 (20) | First come, first served | 7 | 167/231 (72%) | 94/231 (41%) | 2.9 s |
| T0 (20) | Planner's units | 5 | 110/231 (48%) | 61/231 (26%) | 2.4 s |
| T1-T10 (200) | CP-SAT | 108 (54%) | 1712/2310 (74%) | 957/2310 (41%) | 81 s |
| T1-T10 (200) | First come, first served | 56 (28%) | 1284/2310 (56%) | 677/2310 (29%) | 3.3 s |
| T1-T10 (200) | Planner's units | 21 (10%) | 603/2310 (26%) | 333/2310 (14%) | 2.3 s |

!fig sched_throughput | The complete CPU system under three schedulers on the same banks: share of banks completed, share of scheduled departures that pushed back, and share that pushed back within 15 minutes of their target.

## Transfer to a second domain {#sec:v4}

The four warehouse families ran on 30 seeds each under five arms ({tab:v4}). The unchanged core completed all 120 disrupted episodes (95% CI 97-100%), repairing 175 method gaps by bounded search and handling W4 with an encoded alternative. Full replanning completed only W4 (30 of 120; exact McNemar p = 1.6 × 10⁻²⁷) and static execution none. In W2 the shortest sequence that reaches the goal on preconditions alone ships the order without a label; executed without validation it broke the labelling rule in all 30 episodes, whereas the validated loop reprinted the label. A fault injector built 2,766 corrupted variants of admitted repairs (bad format, wrong task, unknown action, bad argument, not executable, incomplete, undoing a packed order); none was admitted, and each was rejected at exactly the check it targets.

!table v4 | The warehouse families: episodes completed of 30 under each arm.
| Family | Typical admitted repair | Static | Full replanning | v3 | No validation |
|---|---|---|---|---|---|
| W1 mis-shelved item | reserve the item, carry it by hand | 0 | 0 | 30 | 30 |
| W2 damaged label | reprint the label, dispatch | 0 | 0 | 30 | 0 (30 shipped unlabelled) |
| W3 robot fleet fault | carry each line by hand, or reset a robot | 0 | 0 | 30 | 30 |
| W4 station fault | the other station (encoded) | 0 | 30 | 30 | 30 |

## Computational cost {#sec:cost}

{tab:cost} collects the measured costs. Validation dominates the cost of a proposal, and CP-SAT dominates the cost of an episode; an RL-1 proposal costs a tenth of a second and an LLM call about two seconds plus the endpoint's waits.

!table cost | Measured cost on a 6-core laptop without a GPU.
| Part | Cost |
|---|---|
| Planning a bank (HTN planner) | 0.36 s, 901 refinement nodes |
| CP-SAT schedule or reschedule | median 0.78 s; 95th percentile 18.9 s |
| Bounded search (rung 4) | median 3.3 s per gap, including validation of its solutions |
| One LLM call | 3,500-4,300 prompt tokens; 1.8-2.5 s |
| One RL-1 proposal | median 0.11 s |
| Validating one proposal (checks 1-10) | median about 1.5 s; 90th percentile 6.6 s |
| One GRPO epoch (56 episodes, about 490 validated rollouts) | 25 minutes |
| Campaign (200 episodes × 8 arms) | about 90 episode-hours; median 47-122 s per episode |

# Discussion {#sec:discussion}

**Why the ladder works.** The results separate three things that a repair system needs. *Procedure* makes the bank plannable at all: with methods the planner hardly searches, and without them classical search cannot order more than about 20 actions in minutes. *Focus* makes a gap repairable: bounded search over the relevance closure of one aircraft repaired 36 of 48 held-out gaps with a median of three expansions, while unfocused search over the bank repaired 9. *Knowledge beyond the model's procedures* is needed only where a rule, not a missing precondition, blocks the goal (T5 and T6), and there the LLM, a policy that has seen such repairs, or a learned method is required. Ordering the proposers by cost puts the expensive, unreliable one where nothing else works, and the certificate makes that ordering enforceable. The share of gaps that reach the LLM (a quarter, then 4% with learned methods) is the measure of how much this matters.

**The validator as boundary and as teacher.** The validator is the only thing that stands between a proposal and the airport, and the ablation shows what it prevents: of the 408 proposals the same policy executed unchecked, the validator would have rejected 342, and the unchecked arm completed 26 fewer episodes. Its structured verdicts also make it a teacher. They give the LLM the reason for a rejection, which turned the larger model's trap answer into the correct procedure at the next call; they are the reward of GRPO; and admitted repairs become learned methods that are themselves re-validated. DPO on fixed pairs, by contrast, over-fitted, while on-policy learning from the verdicts did no harm. A design consequence is that every proposer, including learned ones, is untrusted, and no learned component can bypass the checks.

**When local repair is the wrong scope.** Repair here is local to one aircraft visit. Where a disruption couples two aircraft, for instance when the repaired aircraft keeps a vehicle the next one needs, no per-visit repair can help, and replanning the whole bank does better (T2). This suggests a hybrid with full replanning as the last symbolic rung before a safe stop, which the campaign data support and which is the next version of the system.

**Limitations and threats to validity.** All guarantees are relative to the model: the validator proves that a repair is safe in the encoded apron (rules C1-C10, the durations, the procedure corpus) and cannot vouch for anything the model leaves out. The apron is generated, not recorded; about 90 numbers are still placeholders, durations are calibrated against manufacturer charts rather than observed turnarounds, the procedure corpus is written from the model, and the disruptions are designed families, not incident logs. Some generated banks cannot be flown even undisturbed. The LLM experiments are small and confounded by the endpoint's daily token limit: five test seeds per family, two models in one run, and no LLM in the paired campaign, where RL-1 and search at the LLM's time budget stand in for it. The unvalidated ablation is conservative, because its proposer is RL-1, whose proposals are mostly admissible, and because the simulator still refuses a rule-breaking step. RL-1 is a compact log-linear policy with hand-designed features rather than a fine-tuned LLM, because no GPU was available. The scheduling and planning baselines were written for this study from the same model; they show what optimisation, methods and focus add over simple dispatch and uninformed or simply informed search, not over the best rule an operator could use or a mature planner such as Fast Downward [@helmert2006fd], which would need the domain re-encoded in PDDL. The plan-stability result rests on one family, and wall-clock caps on search and scheduling make a rerun on a heavily loaded machine occasionally differ; 15 copied campaign episodes rerun as a check gave identical traces.

# Conclusions {#sec:conclusion}

We presented a repair architecture in which an LLM fills execution-time method gaps of an HTN plan only as a certified last resort, behind a ladder of symbolic and learned proposers and an ordered ten-check validator that protects completed work and checks deadlines, procedures and the rest of the plan. On a calibrated airport-turnaround domain, validated local repair completed far more episodes than static execution and full replanning, changed far less of the plan, and admitted no unsafe repair; validation, not the proposer, made an imperfect proposer usable. The LLM was needed at a quarter of the gaps and, once admitted repairs had been compiled into learned methods, at 4%. A small policy trained from the validator's verdicts matched the oracle on familiar kinds of gap, but not on kinds it had never seen, which is where an LLM's general knowledge remains useful. The unchanged core transferred to a second domain.

Future work follows from the limitations: a hybrid ladder with full replanning as its last symbolic rung; joint repair of interacting aircraft; the full-size apron with more rules and families; a paired LLM campaign with a single model and retrieval; fine-tuning an open LLM with the same data, reward and algorithms on a GPU; mature classical and HTN planners as baselines through PDDL and HDDL exports [@holler2020hddl]; and a real-world layer with recorded A-CDM days and licensed procedure documents.

# Appendix: settings {#sec:appendix}

!table settings | Settings used in the experiments.
| Component | Setting |
|---|---|
| Local repair | 1-4 primitive actions; escalation to parent and grandparent; 4 attempts per level |
| Bounded search (rung 4) | best-first over the relevance closure; 5,000 nodes or 10 s; up to 5 solutions validated |
| Reference oracle | whole library; 200,000 nodes |
| Search at the LLM's budget | whole library; 2.5 s and 50,000 nodes per call; 4 calls per level |
| LLM | temperature 0.2; JSON mode; about 3,500 prompt tokens; up to 20 actions shown |
| RAG-2 similarity | Weisfeiler-Lehman subtree kernel, 2 rounds; α = 0.5; TF-IDF cosine |
| RAG-3 | top 4 clauses in force; BM25 and TF-IDF fused by reciprocal rank |
| RL-1 features | hashed, 2²⁰ dimensions; role-abstracted |
| SFT | 8 epochs; Adam, learning rate 0.05; L2 10⁻⁴ |
| DPO | 6 epochs; β = 0.5; Adam, learning rate 0.02 |
| GRPO | 3 epochs; 56 episodes (8 families × seeds 5-11); group of 8; clip 0.2; proximal penalty 10⁻³; Adam, learning rate 0.02 |
| Classical planners | goal count or h_add; 5 min per bank; 30 s and 4 actions per gap |
| CP-SAT | one worker; fixed seed; deterministic time limit |
