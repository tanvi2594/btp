# I16 technical revision — student work only

Base: `39ac987a239119067c27472433f0f3169fde5358` (final report v3.3).
This is a code and report revision, not a fresh full experiment campaign or journal
manuscript. Existing numerical results are historical. No change to Ashutosh's
manuscript, journal selection, or submission duties.

## Feedback status

| Item | What is implemented / checked | Remaining evidence |
|---|---|---|
| 1 | Expanded primary LLM arms to all T1–T10; coverage includes missing, invalid and error rows. | Run all 200 slots per arm, with credentials and memory. |
| 2 | Full 2×2 retrieval × validation matrix; separate ChatHTN-style comparison. | Run and report paired factorial contrasts, not just T5/T6. |
| 3 | Existing late departure and fallback-replan rungs retained. | Full rerun with verified inputs; report late vs in-time counts. |
| 4 | Existing deadline-aware JIT scheduler retained. | Reproduce scheduler comparison. |
| 5 | Existing PDDL/HDDL export retained. | Rerun actual external planners in their native environment; no timing-equivalence claim. |
| 6 | Existing ChatHTN-style arm; same primary model/config as factorial. | Reproduce comparison; distinguish adaptation from published ChatHTN implementation. |
| 7 | Nominal bank feasibility filter retained; analysis reports all and T0-completing subsets and coverage. | Confirm realized T0 feasibility and account for every excluded seed. |
| 8 | Existing numeric retrieval; unknown RVR/LVP treated as unknown rather than fabricated. | New-cache rerun; compare retrieval performance on held-out seeds. |
| 9 | Existing T7 crew-slack revision; focused test passes. | Reproduce timing and recovery metrics on all 20 seeds. |
| 10 | Existing policy selection and GRPO scripts retained. | Supply/retrain original artifacts and reproduce selection. |
| 11 | Existing joint repair and interaction logic retained. | Rerun interaction/no-joint ablation; targeted human review. |
| 12 | Existing documented assumptions and sensitivity design retained. | Reproduce raw sensitivity analyses; validate assumptions. |
| 13 | Existing reduced laboratory and warehouse/transfer scripts retained. | Reproduce reduced domains and clearly distinguish full RT-PCR model. |
| 14 | Exact ordered cache, per-arm/episode isolation, input manifest, strict repeat and ledger validation. | Full trace reproduction with exact recorded model responses. |
| 15 | Seed-cluster statistics, denominators, paired coverage, separate shadow refusals and missing metrics. | Run analysis on complete ledgers; only then update intervals and p-values. |
| 16 | Existing packaging script includes new test ledgers and caches. Linux/macOS report builder fallback. | Archive raw results, check completeness, review redactions/license; DOI only if authorized. |

## Code audit scope and human review

The changed files retain the existing domain/planner separation rather than merging
unrelated modules. The repository has entry points for different experiments and
separate reusable planner, validator, simulator, retrieval and statistics modules;
a safe minimal-file redesign needs broader integration coverage. The targeted review
examined the campaign queue/resume/repeat, request cache, experiment accounting,
seed-cluster inference, numeric retrieval and T7 regression. Comments and docstrings
explain the revised logic and edge cases. It is not a certification that every line
of the original Claude-generated repository has been independently checked by the
students. Student review should inspect and sign off each module (state semantics,
HTN, scheduler, execution/observation, checks 1–10, recovery rungs, learning and
retrieval, export and experiments); rerun unit, property and integration checks
after each substantive change. Avoid bundling files solely to reduce file count.

## Reproduce without mixing results

Use the new output root in docs/REPRODUCE.md. The old cache is not reusable as
exact evidence because its prompt hash was order-insensitive. The manifest rejects
a mismatched implementation/config/trained input or a pre-existing legacy ledger.
The intended 200 disruption slots are not a promise that all episodes complete;
preserve invalid-start/error/missing data instead of manufacturing outcomes.
Once all raw results are present, rerender tables, figures and the report together.

## Verification results in the pinned Python 3.11 environment

- Original unit/property suite: 295 passed.
- Revised unit/property suite: 305 passed.
- Focused T7 integration test: 1 passed.
- Ruff lint for source, tests, and scripts: all checks passed.
- Static smoke run on development seed 0, T0 and T8: both completed;
  fresh repeat (without cached schedules) reproduced 2/2 trace hashes.
- No hosted model calls, full test-seed campaign, policy training, transfer runs
  or external-planner experiments were performed during this review.
