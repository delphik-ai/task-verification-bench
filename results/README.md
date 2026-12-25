# Results

**Level 1: Find**

| Verification agent | Model | Labels found | Findings per task | Real defects (estimate) | Cost per task |
|---|---|---:|---:|---:|---:|
| Plain model review | gpt-6.2-sol | 74.6% (103 / 138) | 16.4 | 76% (38 / 50) | $0.18 |
| Delphik engine | gpt-6-sol | 69.6% (96 / 138, 93 to 98) | 27.7 | 78% (39 / 50) | $13.73 |
| Plain model review | claude-opus-5-6 | 46.2% (55 / 119) | 4.6 | 84% (42 / 50) | $0.54 |
| Harbor task checks | gpt-6-sol | 39.1% (54 / 138, 51 to 57) | 18.9 | 73% (37 / 51) | $0.58 |
| Plain model review | gpt-6-sol | 35.5% (49 / 138, 46 to 51) | 4.8 | 90% (45 / 50) | $0.13 |

- With gpt-6-sol: median and range over 3 runs, 5 for the engine. With the other models: 1 run.
- The Delphik engine is our own product and not public. It and the Harbor task checks have not been measured with the newer models.
- A safeguard of its provider closed 7 of the 57 tasks to claude-opus-5-6. Its score is over the labels of the others.
- Real defects is an estimate: a model reviewer judged about 50 findings from one run of each agent that matched no label.

<!-- level2:begin -->
**Level 2: Judge**

| Verification agent | Model | Score | Defects confirmed | Non-defects rejected | Cost per task |
|---|---|---:|---:|---:|---:|
| Plain model review | gpt-6.2-sol | 51.5% | 36 / 47 | 5 / 19 | $0.22 |
| Plain model review | claude-opus-5-6 | 56.0% | 33 / 41 | 6 / 19 | $0.52 |

- One run per claim. An answer is correct when its verdict and its reason are the author's.
- Score: the mean of the two rates. The same verdict for every claim gets at most 50%.
- Plain model review (claude-opus-5-6) was not measured on 6 claims, which a provider safeguard closes to that model.
- A claim is in the set when GPT-6.2 Sol or Claude Opus 5.6 disagreed with the author at least once. The per-run records are in [`level2/`](level2/).
<!-- level2:end -->

<!-- level4:begin -->
**Level 4: Patch**

| Verification agent | Model | Found and patched | On the list | Gone | Repairs listed per task | Cost per task |
|---|---|---:|---:|---:|---:|---:|
| Plain model review | gpt-6.2-sol | 53.6% (30 / 56) | 48 / 56 | 32 / 56 | 13.5 | $1.03 |
| Plain model review | claude-opus-5-6 | 68.2% (30 / 44) | 34 / 44 | 33 / 44 | 12 | $1.78 |

- One run per problem. A defect counts when the agent's own list states it and the patched task is free of it. What else is on the list is not judged.
- Plain model review (claude-opus-5-6) was stopped by a provider safeguard on 7 of the 36 problems. Its numbers are over the others.
- The records on the public problems are in [`level4/`](level4/).
<!-- level4:end -->

<!-- level3:begin -->
**Level 3: Prove**

| Verification agent | Labels proved | False positives | False negatives | Environment | Cost per task |
|---|---:|---:|---:|---:|---:|
| Delphik engine | 52 / 90 (57.8%) | 40 / 53 | 9 / 28 | 3 / 9 | $14.33 |
| Harbor task checks | 27 / 90 (30.0%) | 22 / 53 | 2 / 28 | 3 / 9 | $1.66 |
| Plain model review | 19 / 90 (21.1%) | 15 / 53 | 3 / 28 | 1 / 9 | $0.76 |

- Measured 6 to 7 Dec 2026 on 90 labels on 46 tasks. One counted run per task and agent.
- Harbor task checks and the engine write findings, and a proof stage with the same model turns them into proofs. Only proofs of defects that those findings state are credited. Plain model review finds and proves in one session.
- Cost per task is finding plus proving. The run conditions and the cost are in [METHODOLOGY.md](../METHODOLOGY.md#level-3-run-conditions); the per-run records are in [`level3/`](level3/).
<!-- level3:end -->

The records of the two newer runs of Level 1 are in [`level1/`](level1/). Every run, finding, proof and per-label result of the
public problems is on the [Trace page](https://posttrain.dev/tvb/trace).
