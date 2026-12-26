# Methodology

How TVB 1.0 is made and scored. Each level has its own page: where its problems come from, which models took part, who decides
the answer, how a run is scored, and how the published runs were made.

| Level | Problems come from | Who decides the answer | Chosen by model results | Label judge | Page |
|---|---|---|---|---|---|
| 1 Find | maintainers' fixes between two releases | the maintainers' fix, shown in the old release | no | GPT-6 Sol | [LEVEL1.md](docs/LEVEL1.md) |
| 2 Judge | claims in public reviews | the last word of the task's author | yes: GPT-6.2 Sol, Claude Opus 5.6 | Claude Opus 5.6 | [LEVEL2.md](docs/LEVEL2.md) |
| 3 Prove | labels of Level 1 that a proof can show | runs on the old and the fixed release | no | GPT-6 Sol | [LEVEL3.md](docs/LEVEL3.md) |
| 4 Patch | labels of Level 3, and defects of the same kind | runs of prepared submissions on the patched task | not by scores | GPT-6 Sol | [LEVEL4.md](docs/LEVEL4.md) |

## What holds for all levels

- The answers rest on people and on runs: the maintainers' fix, the word of the task's author, the grade that a run gives. Models helped to collect and
  sort the material. The page of each level says which model did what.
- The label judge is a model. It compares an answer with the label, is not told which agent wrote it, and can be wrong in both directions. Its
  decisions are published with every result.
- Where the label judge is also a measured model, the page of the level says so.
- Labels, problems and measured runs are public. The Delphik engine is Delphik's own and is not public, so its rows cannot be repeated.

## Other pages

- [CANDIDATE_DECISIONS.md](docs/CANDIDATE_DECISIONS.md): why each of the 241 candidates of Levels 1 and 3 did or did not become a label.
- [LEVEL1_SCOPE.md](docs/LEVEL1_SCOPE.md) and [LEVEL3_EXCLUSIONS.md](docs/LEVEL3_EXCLUSIONS.md): the labels that a level does not score.
- [HARBOR_CHECKS.md](docs/HARBOR_CHECKS.md): how the Harbor task checks were run.
