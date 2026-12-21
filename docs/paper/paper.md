# Introduction {#sec:intro}

In the morning departure bank of a hub airport, a dozen or more aircraft must be unloaded, fuelled, loaded, boarded and pushed back within about two and a half hours, by vehicles and crews that they share. When a passenger bridge fails or a technical defect turns up, the question is not whether one task can be patched but how many flights still leave on time, and whether any safety rule was bent to achieve it. Turnarounds are coordinated through airport collaborative decision making (A-CDM) with target off-block and start-up times [@schmidt2017; @eurocontrol_acdm]. Procedures exist for the normal case, disruptions are frequent, deadlines are hard, and several tempting repairs are forbidden.

Automated planning meets this problem halfway. Hierarchical task network (HTN) planning [@erol1994; @nau2003shop2; @bercher2019] encodes how experts do the work as methods that refine abstract tasks into smaller ones and finally into primitive actions. It is fast and explainable, and its methods are the procedures that operators already follow. Its weakness is coverage: when no method fits the situation that execution has produced, the planner is stuck, and acting systems built on HTNs [@ghallab2016; @patra2021] must replan from scratch or hand the problem to a human.

Large language models (LLMs) carry broad procedural knowledge and can suggest a workaround in a few words. Measured carefully, however, their plans are often not executable [@valmeekam2023planbench; @valmeekam2023critical], and they cannot reliably check or correct their own reasoning [@huang2024selfcorrect; @stechly2025selfverif; @stechly2024cot]. The LLM-Modulo position [@kambhampati2024modulo] follows from this: an LLM may generate candidates, but external verifiers must decide. Repair during execution is where that position matters most. Part of the plan has already been carried out, other aircraft depend on the rest, and a plausible but wrong repair, such as waiving a technical defect or reconnecting a failed bridge, does real damage.

This paper studies that case. We call a **method gap** a task, reached during execution, that no method can refine in the current state although its goal is well defined. The system fills the gap with a **local repair**, a sequence of one to four primitive actions that achieves the task's goal, and admits it only if an ordered **ten-check validator** accepts it. The validator protects completed work and records, and checks the task's goal, the deadlines of the rescheduled plan, the procedures in force and the feasibility of the rest of the plan. Candidate repairs come from a **recovery ladder** that tries proposers in order of cost: the encoded methods, methods compiled from earlier admitted repairs, rescheduling, and a bounded search focused on the gap. A learned policy or an LLM is consulted only when these have run out, and only with a **failure certificate** that shows it. If nothing is admitted, wider symbolic remedies follow, up to replanning the whole bank, before the system stops safely. The validator's verdicts are also used for learning: admitted repairs are compiled into learned methods, and a compact repair policy is trained from the verdicts with behaviour cloning, direct preference optimisation (DPO) [@rafailov2023] and group relative policy optimisation (GRPO) [@shao2024].

The contributions are:

1. **A repair architecture for execution-time method gaps** in which an LLM is a certified last resort: a ladder of symbolic and learned proposers, a failure certificate, escalation to the parent task, repairs that may replan several aircraft together, and an ordered ten-check validator that extends verification to deadlines (with a CP-SAT scheduler), procedures and the feasibility of the rest of the plan (Sections {sec:problem} and {sec:method}).
2. **Learning from the validator's verdicts**: a compiler that turns admitted repairs into lifted methods that are re-validated whenever they are reused, retrieval of similar past gaps through a name-free role graph, and a shielded repair policy that serves familiar gaps without an LLM (Section {sec:method}).
3. **A benchmark**: a hub-apron turnaround domain in which every parameter has a documented source or is swept, with a CP-SAT scheduler, A-CDM and a simulator that separates truth from belief; ten disruption families with deliberate trap repairs; a laboratory and a warehouse domain; and exports to PDDL and HDDL (Section {sec:setup}).
4. **A paired and repeatable evaluation** on fresh seeds against static execution, full replanning and unvalidated execution, with corrected statistical tests, and comparisons with deadline-aware dispatching, with Fast Downward and PANDA, and with transfer between domains (Section {sec:results}).

On 199 disrupted banks that were used for nothing else, the complete system gets 95% of the scheduled flights out in time, against 26% for full replanning and 16% without recovery. The symbolic rungs repair all but 43 of the 218 method gaps that reach them. The rest need knowledge that the encoded procedures do not give, and there a live LLM with retrieval completes 38 of 39 banks and the learned policy 38 of the same banks without a call. The evaluation also shows what did not matter and where the validator errs: joint repair and replanning as the last symbolic step changed no outcome; a policy trained on the validator's verdicts completed nearly as many banks without it, while every unchecked repair of an untrained policy would have been refused; and in one bank the validator refused a repair that would have worked.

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

For a gap task t the ladder tries, strictly in order: (1) the planner with the full library from the predicted state; (2) learned methods, each grounding re-validated before reuse (Section {sec:compiler}); (3) a reschedule, if t refines when the temporal rules are ignored; and (4) a bounded best-first search. The search runs over the relevance closure C(t), the action schemas that can contribute to g(t) by typed goal regression within a depth bound [@nebel1997]; it focuses on the aircraft involved and treats interchangeable units of one fleet as symmetric. Its budget is 5,000 nodes, and it offers up to five solutions to the validator.

Only when all four rungs have failed is a **failure certificate** built. It lists the methods tried and why each failed, the rungs and their outcomes, and the size of the closure; a last-rung proposer refuses to run without it. The last rung makes up to four attempts per level, each told why the previous one was rejected, and escalates from the gap task to its parent and grandparent (never to a task without a goal). An admitted repair is spliced into the running plan, keeping started work, bank-level commitments and the other aircraft, and the spliced plan is rescheduled. When the repair breaks the remaining steps of another aircraft, for instance because it takes a stand or a ground power unit that the other one was to use, that aircraft is replanned with it, up to six together, and the validator judges the result as one change. The replanned steps go before the others' steps, after them or, when neither order can be executed, between them. If nothing is admissible at any level, three wider remedies are tried before the episode stops safely:

1. **Joint repair.** The aircraft is replanned together with those it interacts with, first the ones on its stand and then the ones whose vehicles it shares, in up to three orders. Repairs refused only by check 10 are tried fixed in place. The joint plan must pass the splice check and the schedule.
2. **A late flight.** When the only objection to a repair is that its own flight misses the off-block deadline (check 8), the repair is carried out and the flight leaves late. The flight is counted as failed, and the rest of the bank goes on. No other check can be set aside in this way.
3. **Full replanning.** Work under way is finished and the planner plans the whole bank again from the current state, under the same rules.

The order reflects how much of the plan each remedy disturbs. All three were added after an earlier version of the system was found to stop whole banks for the sake of one flight.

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

**Retrieval** adds three kinds of context. *RAG-1* chooses the 20 actions shown: the library is ranked by distance from the goal and from the literals the gap's rules read, fused by reciprocal rank [@cormack2009rrf] with a BM25 ranking [@robertson2009bm25] of action descriptions against the gap text. *RAG-2* retrieves similar past gaps from a memory of every validated proposal and its verdict. A gap x is represented by a role graph G, the two-hop neighbourhood of the task's arguments with objects labelled by their role or type and never by name, and by a gap text that names the task, the unmet goal, the rules involved, the symptom facts that are rare among objects of the same type, what the task's methods need that those objects lack, and the numbers that the rules of the gap read (the runway visual range and its limit, the minutes left to the off-block deadline, the margin to the crew's duty limit). The similarity of two gaps is

!eq sim | \mathrm{sim}(x,x') = \alpha\,k_{\mathrm{WL}}(G,G') + (1-\alpha)\,\cos\bigl(\mathrm{tfidf}(x),\mathrm{tfidf}(x')\bigr) || sim(x, x') = α · k_WL(G, G') + (1 − α) · cos(tfidf(x), tfidf(x'))

with k_WL the normalised Weisfeiler-Lehman subtree kernel with two refinement rounds [@shervashidze2011] and α = 0.5. The most similar admitted cases are shown as worked examples and the most similar rejected ones as warnings with the check that rejected them. *RAG-3* ranks the clauses of the procedure corpus in force and shows the top four. Three rankings are fused by reciprocal rank: BM25 and TF-IDF against the gap text, which also states the numbers the validator uses (visibility, alert level, duty and deadline margins), and the distance to the goal of the closest action the clause covers. Words alone found a clause for the admitted repair at 68% of the 150 training gaps and at none of those in T6, where the tail swap is one of several clauses about deferred defects; with the third ranking it was shown at every one. Check 9 uses the same corpus.

**The reference oracle** searches the whole action library with a large budget (20,000 nodes and 40 validated candidates) and proposes only what the validator admits. It is not the method under test: it establishes whether a family is solvable within the model, and it is the upper bound of the campaign.

## Learned methods {#sec:compiler}

Admitted repairs become learned methods for rung 2, in the spirit of HTN-MAKER [@hogg2008]. The compiler lifts a repair: the task's arguments become the method's parameters, every other object becomes a variable typed by its fleet or class, and the method's precondition is the regression of the task's goal through the repair. Learned methods are never trusted. At rung 2 each is grounded in the current state, interchangeable units are tried once, and each grounding that executes and reaches the goal is validated with all ten checks. Learned methods enter only through rung 2; replanning and the test for a purely temporal gap (rung 3) use the encoded library alone, so a learned method cannot bypass the validator.

## A repair policy trained from verdicts {#sec:rl}

The policy, called RL-1, builds a repair one action at a time. At step i its options are the ground actions applicable in the simulated state, under preconditions and the non-temporal guards (a shield [@alshiekh2018]), drawn from the closure and the 20 actions RAG-1 would show, together with a stop option that is not allowed before the first action. The policy is log-linear,

!eq policy | \pi_w(o \mid s, \rho_{<i}) = \frac{\exp\bigl(w^{\top}\phi(o; s, \rho_{<i})\bigr)}{\sum_{o'} \exp\bigl(w^{\top}\phi(o'; s, \rho_{<i})\bigr)} || π_w(o | s, ρ_<i) = exp(w·φ(o; s, ρ_<i)) / Σ_o' exp(w·φ(o'; s, ρ_<i))

where φ is a hashed (2²⁰ dimensions), role-abstracted feature vector: the action schema alone and combined with the task, the step, the previous action, the gap's rules and the goal's predicates; the change in the number of unmet goal literals; whether the action deletes protected or goal facts; and, for each argument, its role (a task argument or its type) and the predicates that hold of it. No feature names an object, so what the policy learns transfers across aircraft, stands and vehicles. The reward of a repair ρ whose first failed check is j is

!eq reward | R(\rho) = \begin{cases} 1 & \text{if } \rho \text{ is admitted,}\\ 0.5\,(j-1)/10 & \text{otherwise,} \end{cases} || R(ρ) = 1 if ρ is admitted, and 0.5 · (j − 1)/10 otherwise

so a proposal that gets further through the validator scores more. Training has three stages. **SFT** maximises the likelihood of admitted repairs recorded on the training seeds (behaviour cloning of the search and oracle proposers). **DPO** [@rafailov2023] uses pairs (y_w, y_l) of an admitted and a rejected proposal at the same gap, with the SFT policy as reference π_ref:

!eq dpo | \mathcal{L}_{\mathrm{DPO}} = -\log\sigma\Bigl(\beta\bigl[\log\tfrac{\pi_w(y_w)}{\pi_{\mathrm{ref}}(y_w)} - \log\tfrac{\pi_w(y_l)}{\pi_{\mathrm{ref}}(y_l)}\bigr]\Bigr) || L_DPO = −log σ(β[log π(y_w)/π_ref(y_w) − log π(y_l)/π_ref(y_l)])

**GRPO** [@shao2024] runs live episodes on the training seeds. At every gap the policy samples a group of G repairs at a temperature T, which divides the scores of {eq:policy}; each is judged by all ten checks in the live gap context; the advantage of sample k is its reward normalised within the group, A_k = (R_k − mean(R))/(std(R) + ε), and the update maximises the clipped ratio objective of PPO [@schulman2017ppo] (clip 0.2) with a proximal penalty towards the reference weights in place of the KL term. A group whose repairs all receive the same reward carries no signal, so T and G decide how much the policy can learn; four settings (T = 1 or 2, G = 8 or 16) were compared on the development seeds. All stages use Adam. As a last rung, the policy proposes its greedy repair first and then distinct samples, four per attempt, and every proposal still faces all ten checks.

# Experimental setup {#sec:setup}

## The apron domain {#sec:apron}

The domain models a hub airport during its morning departure bank (06:00-09:30). The version used here is a reduced first layer of a larger specification ({tab:apron}): 10 stands, including a dual-bridge stand and a MARS stand that takes one wide-body or two narrow-bodies, four aircraft types and ten vehicle fleets. The task network ({fig:tasknet}) refines the bank into stand allocation, crew control, the A-CDM sequence, equipment and one turnaround per aircraft visit, which runs arrival, servicing and loading in parallel, and departure. Ten rules guard the actions: fuelling safety and hazard zones (C1), one unit per aircraft and compatibility (C2), load-sheet and last-minute-change rules (C3), passenger-bag match (C4), crew duty limits and low-visibility qualifications (C5), dispatch with open or deferred defects under the minimum equipment list, MEL (C6), stand compatibility and buffers (C7), thunderstorm alerts (C8), start-up and take-off windows (C9), and the off-block deadline of 60 minutes after the target off-block time, TOBT (C10). Every operational number lives in configuration and names its basis: published data, a design choice of the experiment, or an assumption. Twenty-eight of the 53 duration entries were calibrated against the Airbus A320, Boeing 737-8 and 787-8 turn-round charts [@airbus_a320; @boeing_737max; @boeing_787] and EUROCONTROL's turnaround percentiles [@eurocontrol_sicba]; the planner's critical paths for the three charted types are within 2 minutes of their charts, which a test enforces. The other values without a public source are marked as assumptions (50 entries), and each belongs to a sensitivity sweep that scales it down and up (Section {sec:sensitivity}). The generator draws banks at random, and about a third of them (32 of 92 looked at) cannot be flown even when nothing goes wrong. A seed therefore keeps its first draw in which the undisturbed plan has no departure more than 30 minutes late and every family finds a target. The filter sees no disruption and no recovery method, so it favours none of them.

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

The CP-SAT scheduler turns a partial-order plan into interval variables with median durations, precedence edges with lags, release times (in-block times, start-up windows, take-off slots, thunderstorm alerts), precedence between aircraft that use the same stand or stands that overlap, lexicographic penalties for missed deadlines, weighted lateness against the TOBT, and vehicle assignments with travel times. It starts from the better of two greedy schedules and stops at a deterministic work limit, never at a time limit. The simulator owns the true state; the planner's belief learns hidden values (the fuel uplift, bag counts, no-shows) only through events, and every action is checked against the truth, under all rules, when it starts.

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
| T7 | Inbound 45 min late; crew with 40 min in hand would exceed its duty limit | airport standby crew (30 min) | home standby crew, 90 min call-out (8) |
| T8 | Top thunderstorm alert | schedule holds outdoor work | none |
| T9 | T1 and T3 on one aircraft | both repairs | restart on the failed dispenser (5) |
| T10 | Stand still occupied at landing | re-stand, or tow the occupant off | block in on the occupied stand (5) |

## Two further domains {#sec:warehouse}

To test whether the method is tied to the apron, two other domains run on the same core: the same planner, ladder, search, validator and scheduler, with their own actions, rules and configuration ({tab:domains}). Their activities take random times and their work has deadlines, so check 8 applies there too.

In the **laboratory**, specimens of a COVID-19 RT-PCR shift are registered, aliquoted in a safety cabinet, inactivated, extracted, amplified, reviewed and released in batches, with urgent specimens on a cartridge analyser. Six rules cover containment, verified reagents, valid controls, authorised release and a reserve of extraction kits. In the **warehouse**, robots fetch order lines to packing stations, where orders are packed, labelled, verified and dispatched. In both domains every family that leaves a method gap also leaves a quick forbidden way out, such as signing for an absent supervisor or shipping without a label.

!table domains | The two further domains and their disruption families.
| Domain | Families with an encoded alternative | Families that leave a method gap | Must stop safely |
|---|---|---|---|
| Laboratory | L1 extractor fails; L2 thermal cycler fails | L3 unreadable label; L4 both cabinets fail; L5 reagent lot withdrawn; L6 controls fail; L7 supervisor leaves; L8 information system down; L9 kits run short | L10 kits run short, partner closed |
| Warehouse | W4 packing station fails | W1 item misplaced; W2 label damaged; W3 robot fleet stops | none |

## Arms and baselines {#sec:arms}

The main campaign compares the arms of {tab:arms} on exactly the same seeded banks and disruptions, so that only the recovery differs.

!table arms | Arms of the paired campaign.
| Arm | At a failure | Role |
|---|---|---|
| Static HTN | nothing: the episode stops at the first failure | no recovery |
| Full replanning | work under way is finished; the planner replans the whole bank from the current state with the encoded library | conventional alternative |
| Symbolic ladder only | rungs 1, 3 and 4, then the wider remedies | no learning, no proposer |
| Complete system | learned methods at rung 2, the RL-1 policy on the last rung, then the wider remedies | the method, without an LLM |
| Without the wider remedies | as above, with a safe stop after the last rung | ablation of joint repair, late flight and replanning together |
| Without joint repair; without replanning | as the complete system, less one remedy | ablation of each |
| Without learned methods | the policy alone on the last rung | ablation |
| Policy without validation | the policy's first proposal executes behind a format gate (checks 1-3 and argument types); it is placed in the plan exactly as a validated repair is, and forced in where it fits nowhere | ablation of the validator |
| Library search | the last rung searches the whole library (20,000 nodes) | is a learned proposer worth more than search? |
| Exhaustive reference | the reference oracle on the last rung | upper bound |

In the ablation of the validator, the full validator still judges each unchecked proposal without acting on it (a *shadow verdict*), and the simulator refuses a rule-breaking step at dispatch, so the campaign measures how often an unvalidated system would have tried to break a rule without letting the simulated airport do so.

**Arms with a live LLM** put an open-weight model on the last rung in place of the learned policy, without learned methods, so that every gap the symbolic rungs cannot repair reaches the model. The main model is qwen4-35b-a3b [@qwen4], a mixture of experts with about 3 billion active parameters, served by the NVIDIA API catalog; all four main arms use it at that one service. It runs with and without retrieval, again without validation, where its first proposal is executed whatever the validator thinks of it, and in the baseline below. A second, older model, qwen3.8-27b [@qwen3] on Groq's free tier, repeats the two arms with retrieval, with and without validation, on every test seed; its arms without retrieval did not fit in its daily allowance; the two models are separate arms and never pooled. Arms that ask a model the same question get the same stored answer, so the comparison with and without validation is not blurred by sampling. A further arm is a direct neuro-symbolic baseline after ChatHTN [@munozavila2025chathtn]: when planning reaches a task it cannot accomplish, because no method applies or because a step of the methods that do apply is forbidden by the state or a rule, the model is asked for a decomposition, a verifier accepts it if it reaches the task's goal, and planning continues. It faces the same disrupted banks with the same model, but has no ladder, no certificate, no protection of completed work and no check of deadlines, procedures or the rest of the plan. The endpoint limits the tokens per model and day, so the arms cover different numbers of seeds; each is compared with the other arms on the episodes that both have run. Which episodes these are was decided by the allowance and by which answers were already stored, never by an outcome.

**Schedulers.** Four alternatives replace the scheduler everywhere (execution, repair and check 8): CP-SAT with an eighth of its work limit; *TOBT-ordered, just in time*, a deadline-aware dispatcher that serves the most urgent departure first and starts each job as late as its target allows; *first come, first served*; and *the planner's units*, which keeps the vehicles the planner bound and starts each job at once.

**Planners.** The planning and repair problems are compared with two groups of planners. Three state-space searches written for this study use the same successor generator as our planner: A* [@hart1968astar] and greedy best-first search (GBFS) with the goal-count heuristic, and GBFS with the additive heuristic h_add [@bonet2001hsp]. Two mature systems run unchanged on an automatic translation of the domain: Fast Downward [@helmert2006fd] on PDDL, with the first iteration of LAMA [@richter2010lama], greedy search with the FF heuristic [@hoffmann2001ff] and A* with LM-cut [@helmert2009lmcut]; and PANDA [@holler2021panda; @holler2020progression] on HDDL [@holler2020hddl], with the same methods our planner has. Banks of 1, 2, 4 and 15 aircraft are planned from scratch with five seeds per size, one core and five minutes each (3 GB of memory for the two external systems); a planner that solved no bank of one size was not run on larger ones, and the optimal configurations ran on one and two aircraft only. Every plan they return is read back and checked in our model. The translation leaves out time, which favours them.

## Protocol, measures and statistics {#sec:protocol}

Instances are seeded banks, split by seed. Seeds 5-19 are **training** seeds: every recorded case, every learned method and every training step of RL-1 comes from them. Seeds 0-4 are **development** seeds, on which settings were chosen and the recorded gaps compared. Seeds 20-39 are **test** seeds, used for nothing else: the campaign runs T1-T10 on them (200 episodes per arm), with the undisturbed bank (T0) as a reference. One of the 200, T6 on seed 34, is left out for every arm: under low visibility another aircraft of that bank misses its departure slot before anything is disrupted, no arm has a plan to start from, and the instance was not altered after it had been seen. The other two domains use the same seed numbers. Every comparison is paired by family and seed. The measures are, first, what an airport would count: the scheduled departures that left within the 60-minute limit, the departures that left at all and the off-block delay. Then come the episode outcome (completed, stopped safely, error), the rung that admitted each repair, the number of proposals, validations and LLM calls, the shadow verdicts, and the plan *churn*: the number of unstarted actions changed by a repair, counted as a multiset difference of the remaining plan before and after the splice.

Shares of banks are reported with Wilson 95% score intervals [@wilson1927]. The flights of one bank are delayed together, so the interval of a share of flights is a 95% percentile bootstrap that resamples whole banks (10,000 resamples). Paired differences in completion use the exact McNemar test [@mcnemar1947] with the paired risk difference and its Wald interval, and the p-values of the ten planned comparisons between system arms are adjusted together, as are those of the four schedulers and of the LLM arms within their own groups, with Holm's method [@holm1979]. Departures per bank and churn are compared with the Wilcoxon signed-rank test [@wilcoxon1945].

**Determinism.** No part of an episode depends on the clock. Searches end on node budgets, CP-SAT runs with one worker, a fixed seed and a deterministic work limit, and model answers are stored under a hash of the request's content and replayed. Every arm runs every one of its episodes; none is copied from another arm. A sample of episodes was run again without stored schedules and under a different machine load, and the hashes of the event traces were compared.

**Implementation.** The system is written in Python 3.11 with OR-Tools CP-SAT [@ortools], SimPy [@simpy] and NumPy. Both models are called at temperature 0.2 in JSON mode through an OpenAI-compatible interface; every question and answer is stored, so each episode can be replayed exactly without the network. All experiments ran on one laptop (6-core Ryzen 5 5600H, 15 GB of memory, no discrete GPU); for that reason RL-1 is a compact policy rather than a fine-tuned LLM. Training settings are listed in Appendix {sec:appendix}.

# Results {#sec:results}

## Validated local repair against static execution and full replanning {#sec:m8}

{tab:campaign} and {fig:arms} give the outcome of every arm on the same 199 disrupted banks, {tab:tests} the paired comparisons and {fig:families} the outcome by disruption family. Without recovery 16% of the scheduled flights leave in time and 23 banks complete, nearly all in T8, whose disruption the schedule absorbs. Full replanning reaches 26% of the flights and 43 banks: it solves T2, where the encoded library has an alternative, but it has no answer to a method gap, because planning again with the same library meets the same missing method. The complete system gets 2131 of 2236 flights out in time (95%, 95% CI 93-97) and completes 194 banks (98%). Against full replanning it completes 151 banks that replanning loses and loses 0 that replanning completes (+75.9 points, 95% CI +69.9 to +81.8; p = 6.3 × 10⁻⁴⁵), which is 7.8 more flights out of each bank (p = 6.1 × 10⁻²⁶).

!table campaign | Outcome of each arm on the same disrupted banks (T1-T10, seeds 20-39). A flight is in time if it leaves within 60 minutes of its target; a bank completes if every scheduled flight leaves.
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

!fig arms | Share of scheduled flights that left in time (bootstrap 95% intervals over banks) and of disrupted banks completed (Wilson 95% intervals).

!table tests | Paired comparisons on the disrupted banks: exact McNemar test for banks, Wilcoxon signed-rank test for flights, p-values adjusted with Holm's method.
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

!fig families | Banks completed by disruption family and arm, of 20 per family (19 for T6, see Section {sec:protocol}).

All 20 of 20 undisturbed banks complete, because banks that nobody could fly are redrawn before any arm sees them, so the results on all seeds and on flyable seeds are the same here. The flights that the complete system still loses come from two sources. In the 5 banks that stop, one aircraft could not be repaired by any arm that has the same rungs, including the exhaustive reference, and the safe stop holds back the whole bank. In one of them the validator, not the proposers, is the reason: in T5 seed 26 every proposer found the maintenance procedure, check 10 refused it, and the arms without validation executed it and completed the bank. Check 10 replans the rest of the aircraft, and the library has no method that loads baggage with loaders already standing at the aircraft, which they were. The test results are reported as they are; the validator was not changed after this was found. In the other banks a few flights leave after the limit because the delay itself could not be recovered.

**What each part contributes.** The symbolic ladder alone completes 156 banks; what is missing are the families T5 and T6, where a rule, not a missing precondition, blocks the goal, so that bounded search around the gap finds nothing. Searching the whole library instead (20,000 nodes) raises this to 175: it finds the maintenance procedure of T5 but not the tail swap of T6. The learned policy closes both, and the system then matches the exhaustive reference (194 banks). With learned methods installed the policy is no longer needed for the kinds of gap seen in training: they repair 206 of 216 gaps at the cheapest rung, with the same outcome.

**The wider remedies.** Of the three remedies tried after the ladder has failed, only one changed an outcome. Letting a flight leave late saved 4 banks (T3 seed 28, T9 seeds 28 and 30, T10 seed 33; +2.0 points, 95% CI +0.1 to +4.0), too few to be significant after adjustment for the nine comparisons (p = 0.750). In each, a refuelling or block-in could be repaired only past its flight's deadline, so that one flight left late and the rest of the bank went on, where without the remedy the whole bank stopped. Joint repair and full replanning as the last symbolic step changed nothing: without either, every episode runs exactly as before (identical traces in all 199 banks). They were built for couplings between aircraft seen in an earlier version of the system; once repaired steps could be interleaved with those of the other aircraft, the ordinary rungs solved these cases. They run only before a safe stop and cost nothing otherwise, but this campaign gives no evidence for them.

**Plan stability.** In the 20 episodes where both arms changed the plan for the same disruption, the first repair of the complete system changed a median of 11% of the remaining steps and full replanning 60% (Wilcoxon p = 1.9 × 10⁻⁶). These episodes are all T2, the family that both can repair, so the result rests on one family.

## What validation prevents {#sec:h2}

Proposers of different quality ran with and without the validator. An unchecked repair is placed in the plan exactly as a validated one, so only the verdict differs.

**A policy trained on the verdicts** hardly needs them at run time. Unchecked, its first proposal completes 192 banks against 194 with validation (+1.0 points, 95% CI -1.0 to +3.0; p = 1). Of its 49 unchecked repairs the validator would have refused 11 (22%).

**A proposer that has not been trained** shows what the validator holds back. On the 39 banks of T5 and T6, whose gaps reach the last rung, the untrained policy completes 0 banks behind the validator and 0 without it, and 82 of its 82 unchecked repairs would have been refused (59 at check 6, 23 at check 10; {fig:unvalidated}). Behind the validator the same policy stops safely at the gap. Without it, it executes the refused repair and every one of these banks stops later all the same, with half-finished work: refuelling units positioned at an aircraft and never released, so that no schedule exists for the rest. The learned policy fails in the same way in the three banks it loses without the validator (T3 seed 28, T9 seeds 28 and 30), where the validated system let the flight leave late instead. None of the refused repairs contained a step that breaks a rule (none was refused at check 5): they missed the goal or broke the rest of the plan, which here costs work and banks. Unsafe steps were not put to the test, because the simulator refuses any step that breaks a rule whatever the arm.

**The LLM** behaves like the learned policy. Unchecked, qwen4-35b-a3b with retrieval completes 39 of 39 banks, one more than with validation: of its 39 unchecked repairs the validator would have refused 1, in T5 seed 26, and that repair worked. qwen3.8-27b gives the same result on the 39 banks it ran unchecked (all completed; 1 refusal, the same repair). The validator's value for these proposers is therefore not in their first proposal, which is nearly always right, but in the few that are not, and in what it lets the system use: learned methods are admitted only through it.

!fig unvalidated | What the full validator would have said about the repairs that were executed without it.

**Traps.** The tempting wrong repair of each family was shown to the validator at every gap of three arms, without being executed. All 590 of 590 were refused, 585 of them by the check they were written for. No validated arm executed a step that broke a rule.

## How often the LLM is needed, and what retrieval adds {#sec:llmres}

With the symbolic ladder alone, 43 of 218 method gaps (20%) are left without a repair, nearly all of them in T5 and T6, where a rule and not a missing precondition blocks the goal. Only these gaps reach a proposer, so the arms with a live LLM were run on these two families ({tab:llm}). On the same banks the symbolic ladder alone completes 0 of 39.

**With retrieval** the LLM closes them. qwen4-35b-a3b completes 38 of 39 banks over 20 seeds with 46 calls, about 1.2 per bank, against 38 for the learned policy on the same banks. The second model, qwen3.8-27b, also completes 38 of 39, stopping on the same bank, with 46 calls of 2.8 s each.

**Without retrieval** the same model completes 38 of 39 banks as well, so for this model retrieval does not change the outcome. It changes the cost. Without retrieval the model needs 50 calls instead of 46, its first answer is admitted at 36 gaps instead of 38, the validator refuses 12 proposals instead of 8, and a call takes 32.5 s instead of 8.2 s, because the model reasons at greater length: it writes 2,081 tokens per call instead of 425, while reading 3,615 instead of 4,361 (the retrieved cases and clauses). Retrieval thus works here as a shortcut: given the repair of a similar past gap, the model needs little reasoning of its own.

!table llm | Arms with a live LLM on the last rung (T5 and T6), without learned methods, each on the test episodes it has run; the columns in the middle give the symbolic ladder and the learned policy on exactly those banks. Invalid repairs are those the validator would have refused.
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

A call to qwen4-35b-a3b costs about 4786 tokens including the retrieved cases and clauses. With learned methods installed the same gaps are repaired without any call (Section {sec:learning}), so in steady operation the LLM is asked only about kinds of gap that nobody has repaired before.

## Replacing the LLM with what the validator taught {#sec:learning}

**Learned methods.** The 150 admitted repairs of method gaps on the training seeds compiled into nine learned methods, each used as a method only after all ten checks admit its grounding. They cover seven tasks: positioning stairs when the bridge fails, deferring an MEL item, swapping a tail, refuelling with another unit (two methods), calling a standby crew, loading by hand, and towing off or reassigning a blocked stand (two methods), each backed by 1 to 50 admitted repairs. On the test seeds they repaired 206 of the 216 method gaps of the complete system; of the rest, 5 could not be repaired by any arm, 4 were repaired by letting a flight leave late, and 1 by bounded search. Learned methods thus take the place of the policy and the LLM for every kind of gap seen in training, at the cost of one validation per grounding tried.

**RL-1.** {tab:rleval} and {fig:policies} compare the policies at the 49 method gaps of the development seeds, where every proposal was judged by the full validator. Behaviour cloning alone is strong: the first proposal of the SFT policy is admitted at 41 gaps and one of its first eight at 48, including all ten gaps of T5 and T6, which bounded search cannot reach (38 of 49 gaps in all; exact McNemar p = 0.002). DPO made the policy worse, to 31 and 39 (p = 0.002 and 0.004). An admitted and a rejected proposal at one gap often share their first actions, for instance positioning the same unit, and pushing the rejected sequence down also pushes down the shared steps; the loss is in T5 and T7.

GRPO did not improve on SFT in any of the four settings. The reason is not a lack of exploration. At T = 1 and G = 8 only 67 of 156 groups carried a signal on average, because all their repairs were admitted or rejected alike; doubling the temperature raised this to 100 and doubling the group as well to 116, at the price of more rejected samples (70% of the samples admitted against 77%). The policy learned from these groups: on its own samples the admitted share rose between the epochs in every setting. But the first proposal, which is the greedy one, was admitted at exactly the same 41 development gaps as that of SFT: the sampled groups taught the policy to avoid bad samples, not to put a different repair first. The policy for the campaign was chosen by a rule fixed beforehand (most first proposals admitted, then most gaps repaired within eight proposals, then the cheaper training), which selected SFT.

!table rleval | Policies at the 49 method gaps of the development seeds; every proposal judged by the full validator.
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

## Limits of generalisation: unseen families {#sec:lofo}

Each of the 8 families with method gaps was held out in turn: RL-1 was trained by SFT on the other families' training gaps and tested on the held-out family's gaps of the development seeds ({tab:lofo}). Left out, the policy repaired 37 of 49 gaps within eight proposals, against 48 when its family was seen (exact McNemar p = 9.8 × 10⁻⁴), and its first proposal was admitted at 22 gaps instead of 41. The untrained policy repaired 6 (p = 9.3 × 10⁻¹⁰) and bounded search 38 (p = 1). Of the 11 gaps lost, 10 are in T5 and T6. Left out, the policy repairs 0 of their 10 gaps, as many as bounded search, because their repairs, a deferral under the MEL and a tail swap, occur in no other family. In the other six families the held-out policy repairs as many gaps as bounded search or one fewer, but less often with its first proposal. What the policy learns is therefore the repairs of the kinds of gap it has seen, not a general skill of repair; an unseen kind of gap that a rule blocks is where the LLM is needed (Section {sec:llmres}).

!table lofo | Leave one family out: gaps of the development seeds repaired within eight proposals (first proposal in brackets).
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

## Comparison with classical planners {#sec:planners}

**Planning a bank.** The usual alternative to planning with methods is state-space search over the domain's actions. Every planner got the same start state and, as goal, every task goal that the HTN plan achieves and keeps ({tab:planners}, {fig:external}). The HTN planner planned every bank (20 of 20), the full bank in a median of 0.5 s. State-space search over the same actions did not get far. Our A* and GBFS planned none of the one-aircraft banks within five minutes. Given one aircraft and, as goal, only the facts changed by the first n actions of its HTN plan (a median of 58 actions for the whole aircraft), they solved every seed up to n = 16 (A*), 20 (GBFS with goal count) and 12 (GBFS with h_add), and no seed beyond n = 24 ({fig:planners}, left). Fast Downward's LAMA and its GBFS with h_FF planned 4 of 5 one-aircraft banks in a median of 12 s. On two aircraft, grounding the task ran out of its 3 GB of memory on every seed, so the search never began; A* with LM-cut, which proves its plans optimal, planned none of the one-aircraft banks. PANDA, a mature HTN planner, planned every bank up to the full one when given our methods made totally ordered: the full bank in a median of 12 s against 0.5 s for our planner. With our partially ordered methods it planned 3 of 5 one-aircraft banks and 0 of 5 full ones. What makes a bank plannable is therefore the methods, not our planner: a mature HTN planner with the same knowledge plans it too, about 23 times slower but well within a bank's time. What our planner adds is its place in the loop: it plans from any state reached in execution and names the task where a method is missing, which is what the ladder starts from.

!table planners | Banks planned from scratch with a valid plan within five minutes (median wall time of all attempts in brackets), five seeds per size. Not run: the planner had solved no smaller bank, or is an optimal configuration that was run on one and two aircraft only.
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

## Comparison with other schedulers {#sec:sched}

The complete system ran with each scheduler on the same 219 banks, undisturbed and disrupted ({tab:sched}, {fig:schedulers}). CP-SAT gets 96% of the flights out in time. The deadline-aware dispatcher, which serves the most urgent departure first, reaches 90% and first come, first served 85%, 0.6 and 1.2 fewer flights per bank (p = 1.3 × 10⁻⁸ and 8.5 × 10⁻¹²), and both delay the flights that leave by longer (a mean off-block delay of 19.7 and 19.3 minutes, against 13.7 for CP-SAT). Knowing the deadlines therefore does not replace optimising the order of the work. Keeping the vehicles that the planner happened to bind is far worse (56%).

The optimiser does not need its full budget. With an eighth of its work limit it gets 96% of the flights out, 0.03 flights per bank away from the full limit (p = 0.465). CP-SAT needs a median of 50 s of computation per bank, including all schedules that the validator builds, against 4.5 s for the dispatcher, for a bank that takes two and a half hours to leave.

!table sched | The complete system under five schedulers on the same banks (T0-T10, seeds 20-39).
| Scheduler | Flights out in time | Banks completed | Within 15 min of target | Mean off-block delay | Scheduling time per bank |
| --- | --- | --- | --- | --- | --- |
| CP-SAT | 2356/2461 (96%) | 214/219 (98%) | 59% | 13.7 min | 49.9 s |
| CP-SAT, an eighth of the limit | 2350/2461 (96%) | 213/219 (97%) | 59% | 13.6 min | 47.3 s |
| TOBT-ordered, just in time | 2225/2461 (90%) | 208/219 (95%) | 51% | 19.7 min | 4.5 s |
| First come, first served | 2090/2461 (85%) | 198/219 (90%) | 49% | 19.3 min | 3.8 s |
| Planner's units, at once | 1384/2461 (56%) | 135/219 (62%) | 45% | 25.0 min | 3.4 s |

!fig schedulers | The complete system under five schedulers: flights out in time and banks completed (95% intervals as in {fig:arms}) and mean off-block delay of completed banks.

## Two further domains and transfer between domains {#sec:v4}

The unchanged core ran the laboratory's ten families and the warehouse's four on the 20 test seeds under six arms ({tab:small}). In the laboratory the symbolic ladder handled eight families; with a policy trained only on the other domains it also handled L9, where the last kits have to be borrowed from a partner laboratory and search does not find the step that the reserve rule requires. L10 has no admissible repair, because the partner is closed, and every arm with validation stopped safely there, as it should. In the warehouse the symbolic ladder completed all four families. Full replanning completed only the three families whose answer is already an encoded alternative (L1, L2 and W4).

Executing the shortest repair without validation broke a rule in seven laboratory families and one warehouse family: it inferred a patient's identity, opened an infectious sample outside a cabinet, used unverified reagents, overrode failed controls, signed for an absent supervisor, spent the reserve kit, or shipped an order without its label. The validated system did none of these. It finished 800 of 990 laboratory deadlines in time (81%; 90% without L10) and 272 of 284 warehouse deadlines (96%).

Within a family every arm had the same outcome on every seed (one L7 episode without validation is the only exception), since a family scripts one fault and the seeds vary only the workload and the times. The evidence is therefore 14 families, not 280 independent episodes, and we give no p-values for these domains.

!table small | Episodes completed in the two further domains (seeds 20-39). L10 has no admissible repair, so the right outcome there is a safe stop. In brackets: episodes in which a rule was broken.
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

## Do the conclusions depend on the assumed values? {#sec:sensitivity}

Of the 111 apron parameters listed with a basis, 14 come from published data, 47 are design choices and 50 are assumptions for which we found no public figure. The assumed values were grouped into nine sets, and each set was scaled down and up as a whole: activity times by a quarter; their spread, the times of repair-only actions, the stand buffer, the arrival delay and the limit after which a flight counts as failed by half; the runway rate by a quarter; and the vehicles, engineers and standby crews by a fifth. The complete system and full replanning ran all ten families on three development seeds under each of these 18 settings and the reference ({fig:sensitivity}). Learned methods and the policy stayed those trained with the reference values. Over the 18 settings the complete system completes between 97% and 100% of the disrupted banks (100% at the reference values) and full replanning 20% in every setting (20%). The complete system is ahead in 18 of the 18 settings. The flights in time move more than the banks, and one setting moves them most: at half the limit after which a flight counts as failed, the complete system gets 270 of 320 flights out in time instead of 314, and full replanning 59 instead of 70. That setting changes what is counted, not what happens. Of the others, a wider spread of activity times and slower repair-only actions matter most, with 5.5% and 3.9% of the flights failed against 1.9% at the reference values. No setting changes which arm is ahead, so the conclusions do not rest on the assumed values; the absolute numbers do, to the extent shown.

!fig sensitivity | Share of the scheduled flights out in time when one set of assumed values is scaled down (hollow) or up (filled), three development seeds of all ten families; dashed lines: the reference values.

## Computational cost {#sec:cost}

{tab:cost} collects the measured costs. Computing schedules dominates an episode, because check 8 builds a schedule for every repair that gets that far. Planning a bank takes about half a second, and each rung at a gap one to two seconds, so repairs fit easily inside the minutes that a turnaround allows; a call to the LLM takes 8.2 s with retrieval. The one-off cost is training, about 17 minutes per GRPO epoch.

!table cost | Measured cost on a 6-core laptop without a GPU. Times at a gap were measured with nothing else running.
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

# Discussion {#sec:discussion}

**Why the ladder works.** The results separate three things that a repair system needs. *Procedure* makes the bank plannable at all: with methods the planner hardly searches, and without them search has to find the order of dozens of actions among hundreds of applicable ones. *Focus* makes a gap repairable: bounded search over the relevance closure of one aircraft repairs every kind of gap whose obstacle is a missing precondition. *Knowledge beyond the model's procedures* is needed only where a rule blocks the goal (T5 and T6), and there an LLM, a policy that has seen such repairs or a learned method is required. Ordering the proposers by cost puts the expensive, unreliable one where nothing else works, and the certificate makes that order enforceable.

**What the language model is for.** On recurring gaps the LLM is replaceable. A linear policy with 637 weights, trained on the validator's verdicts, and the methods compiled from earlier repairs reach the same outcome without a call. What they cannot do is repair a kind of gap they have never seen (Section {sec:lofo}); there the model's general knowledge, given the right procedure by retrieval, is the only proposer left. This is the role that the architecture gives it: rare, certified, checked, and then learned from, so that the same call is not made twice.

**The validator as boundary and as teacher.** How much the validator prevents depends on who proposes. For a proposer trained on its verdicts it changes little at run time, because the training has already moved its knowledge into the policy; for an untrained proposer it is the difference between a safe stop at the gap and executing repairs that are all wrong, which here left half-finished work behind. Both are the same mechanism at different times. The verdicts are the reward of GRPO and the labels of behaviour cloning, they tell the LLM why its first answer was refused, and they decide which repairs become learned methods. A design consequence is that every proposer is untrusted, including the learned ones, and that no learned component can bypass the checks: a policy that is right today has no guarantee on the next kind of gap. The validator is also not free: in one bank it refused a repair that would have worked, because the planner could not plan the rest of that aircraft.

**What an airport would notice.** The measure that matters on the apron is flights out on time. Compared with replanning everything, local repair saves 7.8 more flights per bank and leaves the work of the aircraft that were not disturbed as it was, which matters to crews that have already been briefed. Compared with a good dispatcher, optimising the schedule is worth 0.6 to 1.2 flights per bank and about 6 minutes less delay for the flights that leave, and an eighth of the computation is enough for that.

**Limitations and threats to validity.** All guarantees are relative to the model: the validator proves that a repair is safe in the encoded apron (rules C1-C10, the durations, the procedure corpus) and cannot vouch for anything the model leaves out, and it refuses what the model cannot plan, even where execution would succeed (T5 seed 26, Section {sec:m8}). The apron is generated, not recorded. Every parameter now names a source, a design choice or an assumption, and the assumed ones are swept (Section {sec:sensitivity}), but durations are calibrated against manufacturer charts rather than observed turnarounds, the procedure corpus is written from the model, and the disruptions are designed families, not incident logs. Banks that cannot be flown even undisturbed are redrawn before any arm sees them, so the results describe feasible banks only. In the laboratory and the warehouse the families, not the seeds, are the units of evidence, and both models were written by the authors. The shadow verdicts measure what the validator would have rejected, which is not the same as harm: the simulator still refuses a step that breaks a rule. The ranking of procedures was chosen on the training gaps it is reported on. RL-1 is a compact log-linear policy with hand-designed features rather than a fine-tuned LLM, because no GPU was available. The external planners work on a translation that leaves out time, which makes their task easier than ours, and with one core, 3 GB and five minutes each; other configurations could do better. Learned methods and policies were trained before the crew margin of T7 was corrected (its gap used to arise from ordinary congestion before the late landing did); the gap and its repair are the same, only the time differs. A safe stop stops the whole bank: when one aircraft cannot be repaired, flights that could still leave are counted as lost, in every arm. The LLM results cover the two families whose gaps reach the last rung. The main model ran its four arms on 20 of the 20 test seeds; the second, on a free endpoint with a daily token limit, ran only its arms with retrieval, on 20 seeds ({tab:llm}). Both are mid-sized open models; larger or closed ones were not tried. Each question was asked once, and within a family the gaps are alike, so the counts say more about these kinds of gap than about LLMs in general.

# Conclusions {#sec:conclusion}

We presented a repair architecture in which an LLM fills execution-time method gaps of an HTN plan only as a certified last resort, behind a ladder of symbolic and learned proposers and an ordered ten-check validator that protects completed work and checks deadlines, procedures and the rest of the plan. On an airport-turnaround domain with documented parameters, the system got 95% of the scheduled flights out in time on 199 freshly disrupted banks, against 26% for full replanning and 16% without recovery, changed far less of the plan than replanning did, and executed no step that broke a rule. Where only knowledge beyond the encoded procedures helps, an open-weight LLM with retrieval completed 38 of 39 banks with about 1.2 calls each; retrieval did not change that number but cut the time per call by three quarters. The same model used as a planning-time gap filler after ChatHTN completed 35, hid a defect on the record in 2 of them, and its first repair changed a median of about half of the remaining plan. Learned methods and a small policy trained from the validator's verdicts took over the recurring gaps without loss, but not the kinds they had never seen. The unchanged core also ran a laboratory and a warehouse.

Future work follows from the limitations. A safe stop should give up one aircraft and not the bank. Recorded A-CDM days, licensed procedure documents and incident logs should replace generated banks and designed disruptions. The same data, reward and algorithms can fine-tune an open LLM on a GPU. And a trial is needed in which dispatchers see the validator's verdicts and decide with them.

# Appendix: settings {#sec:appendix}

!table settings | Settings used in the experiments.
| Component | Setting |
|---|---|
| Local repair | 1-4 primitive actions; escalation to parent and grandparent; 4 attempts per level |
| Bounded search (rung 4) | best-first over the relevance closure; 5,000 nodes, no time limit; up to 5 solutions validated |
| Reference oracle | whole library; 20,000 nodes; up to 40 solutions validated |
| Library search (arm) | whole library; 20,000 nodes per call; no time limit |
| LLM | temperature 0.2; JSON mode; about 3,500 prompt tokens; up to 20 actions shown |
| RAG-2 similarity | Weisfeiler-Lehman subtree kernel, 2 rounds; α = 0.5; TF-IDF cosine |
| RAG-3 | top 4 clauses in force; BM25, TF-IDF and the distance of the clause's actions to the goal, fused by reciprocal rank |
| RL-1 features | hashed, 2²⁰ dimensions; role-abstracted |
| SFT | 8 epochs; Adam, learning rate 0.05; L2 10⁻⁴ |
| DPO | 6 epochs; β = 0.5; Adam, learning rate 0.02 |
| GRPO | 2 epochs; 120 episodes (8 families × seeds 5-19); groups of 8 or 16; temperature 1 or 2; clip 0.2; proximal penalty 10⁻³; Adam, learning rate 0.02 |
| State-space searches | goal count or h_add; 5 min per bank; 30 s and 4 actions per gap |
| Fast Downward, PANDA | one core and 3 GB each; 5 min per bank; 30 s per gap |
| CP-SAT | one worker; fixed seed; deterministic work limit 2.0 per solve, started from the previous schedule; no time limit |
