# I16 technical revision

Base: `39ac987a239119067c27472433f0f3169fde5358` (final report v3.3). Branch: `technical-review`.
Decisions: A70-A77 in `PLAN.md`. Commands: `docs/REPRODUCE.md` (technical revision). Results:
Section 4.13 of the final report (`docs/final_report/report.md`). The journal manuscript
(`docs/paper/`) is Ashutosh's and is not changed by this revision.

The revision is the team's patch (exact cache, manifests, strict ledgers, seed-level statistics,
the four-arm LLM factorial, "unknown" visibility), reviewed and applied, plus the code and runs
below. Nothing was tuned on the test seeds 20-39; the one change to the method (A73, check 10)
was evaluated on fresh seeds 40-59 and appears on 20-39 only as a disclosed post-hoc arm.

## Review items

| Item | What was done | Result | Open |
|---|---|---|---|
| A1 check 10 | `keep_under_way` (A73): check 10 keeps the unstarted steps of tasks already under way; arms `v3_fix`, `v3_rl_fix`, `rl_naive_fix`, `uniform_naive_fix`; regression test on T5/26 | Fresh seeds: 198/199 against 196/199 (both added banks were check-10 refusals; none lost); test seeds (post hoc): 195 against 194; no false acceptance in any arm; combined disruptions: +2 (C2) and -1 (C4/42) | the loss in C4 seed 42 |
| A2 natural errors | `review_tables.py`: confusion matrix of the shadow verdicts on proposals executed unvalidated, by check; refusals at dispatch, lookahead catches; traps deduplicated per (bank, trap, proposal) and counted as refused only if every arm refused them (A77) | No harmful repair admitted (test and fresh, policies and both LLMs on T1-T10). Of 20 refusals labelled harmless with the unchanged validator, 6 were false (check 10, T5 seeds 26 and 47; removed by A73), 11 were repairs that made a flight late (check 8) and 3 hid a defect on the record (check 7). The LLMs' own errors (finishing a refuelling on a failed hydrant unit; 19 calls in a row of an uncallable standby crew in T7/34) were refused, nearly always at check 5. No rule-breaking step executed. Traps: 325 of 331 distinct refused in every arm; the 6 others are T7's home standby under the greedy schedulers, whose check 8 cannot refuse a missed deadline | - |
| A3 unseen families | `rl.py lofo_llm` (A76): held-out policy, search and the LLM (family removed from memory) on the same 49 gaps | LLM 46/49 within 4 (42 first), held-out policy 34 (22), search 38; T5 and T6: LLM 10/10, policy 0; LLM-only 15, policy-only 3, McNemar p = 0.0075; policy then LLM 49/49 | - |
| A4 repeats | three fresh runs of `llm_rag` on T5/T6, each with an empty answer store | 36/37 completed in every run, 401 flights, SD 0; same outcome and same admitted repairs on 37/37; main run agrees on its 10 shared banks; served model qwen/qwen4-35b-a3b, 21 Dec 2026, 7.9-50.7 s per request | two slots of repeat 3 (refused by the provider) |
| 1, 2 LLM on all families | the main model's five arms on the 200 slots of T1-T10 (`campaign.py llm`, stored answers first, dropped connections rerun); the second model (qwen3.8-27b, Groq free tier) with retrieval, with and without validation, on T1-T4 and T7-T10, its T5 and T6 from v3.3, and without retrieval, with and without validation, on T1-T10; on 22 December with keys of several accounts used one after another (the user states that Groq and NVIDIA permitted this) | main model: the four factorial arms ran all 200 slots; with retrieval 194/199, the LLM asked at 47 (8 outside T5/T6), +19.1 points over the symbolic ladder (Holm 2.7e-5); retrieval and validation change at most 4 banks; unvalidated, 27 and 28 repairs the validator would refuse were executed; ChatHTN-style baseline 130/175 and 41 vs 1 banks against the ladder (+22.9, Holm 3.7e-4); the revision repeats v3.3 on 39/39 T5-T6 banks. Second model: 194/199 with retrieval, asked at 47, +19.1 (Holm 2.7e-5); without validation 193/199 (26 invalid repairs executed); with neither 192/199 (27); validation changes 3 banks | 24 ChatHTN-style banks (provider quota, about 2 min per request); 11 banks of the second model without retrieval, 10 of them in T5/T6, so that arm is not yet compared; the LLM runs were stopped on 22 December |
| B5 scaling | `scaling.py` (A75): rotations 5-25, stands 5-20, disruptions 1-4, resources x0.5-x2, seeds 40-42 | 73 of 77 banks run completed; 16 configurations had no flyable bank within 10 draws (all at x0.5 resources, 25 on 20 stands); time is CP-SAT (183 of 196 s at 20 rotations on 15 stands) | - |
| B6 combined disruptions | `make_combinations.py` (A75): C1-C4 on one aircraft, fresh seeds | complete system 17-19 of 19-20 per family, 86-95% of flights; replanning and static 0; joint repair changed no trace | - |
| B7 failures | `review_tables.py` failures table | every remaining loss is also lost by the exhaustive reference and full replanning (apron capacity, TSAT after deadline), except T5/26 (check 10, fixed by A73) | - |
| B8 applicability | report text: 14 source / 47 design / 50 assumed of 111 parameters; 19 sensitivity settings | - | real data (v6) |
| B9 cost | `nshtn/timing.py` (A72): every part of every episode timed, recorded and never read | CP-SAT dominates; validation is check 8 (check 10 reuses its plan); HTN planning large only in T6 and T7 | - |
| 14 reproduction | the whole CPU campaign rerun at b1edc5e with an empty schedule store | every CPU trace compared identical (count in Section 4.13); 33 of 35 shared LLM traces identical with new answers | - |
| 15 statistics | seed-level bootstrap and exact sign-flip (A71) in every report table | main comparisons Holm p = 1.9e-5 (the floor for 20 seeds, 10 comparisons); JIT vs CP-SAT in flights (Holm 0.094) and FCFS in banks (0.75) no longer significant | - |
| A74 (found) | sensitivity: the tug fleet was scaled twice at resources-high | fixed and rerun: 314/320 instead of 315 (complete system), 69 instead of 71 (replanning) | - |

Items 3-13 and 16 of the original list are as in v3.3 (the CPU arms reproduce exactly); the DOI and
a public release are the students' decision.

## Student review (C items)

The review's C items are the students' work: a line-by-line review of the code (state semantics,
HTN planner, scheduler, execution and observation, checks 1-10, recovery rungs, learning and
retrieval, export, experiments), consolidation where it helps, the archive of the raw results and
a DOI if they decide to publish. Rerun the unit, property and integration tests after each
substantive change.

## Verification

- `uv run pytest`: the full suite passes without network access (count in Section 3.16 of the report).
- `uv run ruff check src tests scripts` and `ruff format --check`: clean.
- `scripts/make_release.py --check`: no credentials or private identifiers in tracked files.
