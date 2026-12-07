# Results

**Level 1: Find**

| Verification agent | Labels found | Findings per task | Real defects (estimate) | Cost per task |
|---|---:|---:|---:|---:|
| Delphik engine | 96 / 138 (93 to 98) | 27.7 | 78% (39 / 50) | $13.73 |
| Harbor task checks | 54 / 138 (51 to 57) | 18.9 | 73% (37 / 51) | $0.58 |
| Plain model review | 49 / 138 (46 to 51) | 4.8 | 90% (45 / 50) | $0.13 |

- Median and range over 3 runs (5 runs for the engine). The engine is not public.
- Real defects is an estimate: a model reviewer judged about 50 findings from one run of each agent that matched no label.

<!-- level2:begin -->
**Level 2: Prove**

| Verification agent | Labels proved | False positives | False negatives | Environment | Cost per task |
|---|---:|---:|---:|---:|---:|
| Delphik engine | 52 / 90 (57.8%) | 40 / 53 | 9 / 28 | 3 / 9 | $14.33 |
| Harbor task checks | 27 / 90 (30.0%) | 22 / 53 | 2 / 28 | 3 / 9 | $1.66 |
| Plain model review | 19 / 90 (21.1%) | 15 / 53 | 3 / 28 | 1 / 9 | $0.76 |

- Measured 6 to 7 Dec 2026 on 90 labels on 46 tasks. One counted run per task and agent.
- Harbor task checks and the engine write findings, and a proof stage with the same model turns them into proofs. Only proofs of defects that those findings state are credited. Plain model review finds and proves in one session.
- Cost per task is finding plus proving. The run conditions and the cost are in [METHODOLOGY.md](../METHODOLOGY.md#level-2-run-conditions); the per-run records are in [`level2/`](level2/).
<!-- level2:end -->

All verification agents run GPT-6 Sol through Codex. Every run, finding, proof and per-label result is on the
[Trace page](https://posttrain.dev/tvb/trace).
