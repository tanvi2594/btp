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
