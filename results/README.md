# Results

**Level 1: Find**

| Model | Labels found | Findings per task | Real defects (estimate) | Cost per task |
|---|---:|---:|---:|---:|
| gpt-6.2-sol | 74.6% (103 / 138) | 16.4 | 76% (38 / 50) | $0.18 |
| claude-opus-5-6 | 46.2% (55 / 119) | 4.6 | 84% (42 / 50) | $0.54 |
| gpt-6-sol | 35.5% (49 / 138, 46 to 51) | 4.8 | 90% (45 / 50) | $0.13 |

- gpt-6-sol: median and range over 3 runs. The others: 1 run each.
- A provider safeguard blocked claude-opus-5-6 on 7 of the 57 tasks. Its score is over the labels of the others.
- Real defects is an estimate: a model reviewer judged about 50 findings from one run of each model that matched no label.

<!-- level2:begin -->
**Level 2: Judge**

| Model | Score | Defects confirmed | Non-defects rejected | Cost per claim |
|---|---:|---:|---:|---:|
| claude-opus-5-6 | 64.1% | 31 / 41 | 10 / 19 | $0.48 |
| gpt-6.2-sol | 51.5% | 36 / 47 | 5 / 19 | $0.22 |

- One run per claim. An answer is correct when its verdict and its reason are the author's.
- Score: the mean of the two rates. The same verdict for every claim gets at most 50%.
- claude-opus-5-6 was blocked by its provider's safeguard on 6 of the 66 claims. Its numbers are over the others.
- A claim is in the set when GPT-6.2 Sol or Claude Opus 5.6 disagreed with the author at least once. The per-run records are in [`level2/`](level2/).
<!-- level2:end -->

<!-- level4:begin -->
**Level 4: Patch**

| Model | Found and patched | On the list | Gone | Repairs listed per problem | Cost per problem |
|---|---:|---:|---:|---:|---:|
| claude-opus-5-6 | 68.2% (30 / 44) | 34 / 44 | 33 / 44 | 12 | $1.78 |
| gpt-6.2-sol | 53.6% (30 / 56) | 48 / 56 | 32 / 56 | 13.5 | $1.03 |

- One run per problem. A defect counts when the agent's own list states it and the patched task is free of it. What else is on the list is not judged.
- claude-opus-5-6 was blocked by its provider's safeguard on 7 of the 36 problems. Its numbers are over the others.
- The records per defect are in [`level4/`](level4/).
<!-- level4:end -->

<!-- level3:begin -->
**Level 3: Prove**

| Model | Labels proved | False positives | False negatives | Environment | Cost per task |
|---|---:|---:|---:|---:|---:|
| gpt-6-sol | 19 / 90 (21.1%) | 15 / 53 | 3 / 28 | 1 / 9 | $0.76 |

- Measured 6 to 7 Dec 2026 on 90 labels on 46 tasks. One counted run per task, at high effort.
- The model finds and proves in one session.
- Cost per task is finding plus proving. The run conditions and the cost are in [docs/LEVEL3.md](../docs/LEVEL3.md#run-conditions); the per-run records are in [`level3/`](level3/).
<!-- level3:end -->

Every model gets the same prompt at a level. Every run, finding, proof and per-label result is on the [Trace page](https://posttrain.dev/tvb/trace).
