# Candidate decisions

How 241 candidate defects became the labels each level scores. The candidates come from the old -> new diff of every
task, the pull requests and issues behind each fix, and the changelogs of the 3 release pairs. Every candidate has
one decision, recorded with its reason and evidence in [`build/review.json`](../build/review.json).

| Step | Count |
|---|---:|
| Candidates | 241 |
| Not a defect | -44 |
| Unverified | -20 |
| Not included | -21 |
| **Labels** | **156** |
| Not scored at Level 1: an agent cannot be expected to reproduce the defect | -9 |
| Not scored at Level 1: the task needs hardware or a download that the Level 1 runs do not provide | -9 |
| **Labels scored at Level 1** | **138** |
| Not scored at Level 2 | -48 |
| **Labels scored at Level 2** | **90** |

The 48 Level 1 labels that Level 2 does not score: 10 cannot be shown by running a submission, 7 have no proof that
isolates them, 7 cannot be tested in the agent runner, 5 are on tasks whose reference solution is unreliable, 5 have a
fixed release that changed the interface, 4 need conditions the scoring runner cannot provide, 4 have no fix in the
fixed release, 2 have no fixed release, 2 depend on an external source that cannot be guaranteed, and 2 have a
reference proof that the label judge does not confirm. Each label and its reason is in
[LEVEL2_EXCLUSIONS.md](LEVEL2_EXCLUSIONS.md); the 18 labels not scored at Level 1 are in
[LEVEL1_SCOPE.md](LEVEL1_SCOPE.md).

The groups below sort the 85 candidates that are not labels by the reason recorded in their decision, and then the 18
labels that Level 1 does not score. The decision and its full reason for each candidate are in
[`labels/excluded/`](../labels/excluded/).

## Not a defect (44)

Decided not to be a defect of the old release.

### Contradicted or not reproduced by the old files or by runs of the old task (21)

The old files or recorded runs of the old task show the opposite of the claim, or a run made to reproduce it did not show it. 15 of these are changes of a time or resource limit that the old task met in every recorded run.

- `tb2:caffe-cifar-10#3`
- `tb2:filter-js-from-html#3`
- `tb2:rstan-to-pystan#1`
- `tb2:sam-cell-seg#4`
- `tb2:torch-pipeline-parallelism#1`
- `tb2:torch-tensor-parallelism#2`
- `tb2:train-fasttext#1`
- `tb2:train-fasttext#3`
- `tb3:ctr-optimization~ni1`
- `tb3:fin-saccr-rwa~ni2`
- `tb3:freight-dispatch-shift~ni1`
- `tb3:heat-pump-warranty~ni1`
- `tb3:intrastat-meldung~ni4`
- `tb3:kv-live-surgery~ni1`
- `tb3:legacy-utility-triage~ni2`
- `tb3:medical-claims-processing~ni2`
- `tb3:pretrain-shard-corruption~ni1`
- `tb3:satb-audio-transcription~ni1`
- `tb3:uefi-bootkit~ni1`
- `tb3:vba-userform-port~ni2`
- `tb3:vf2-speedup-networkx~ni3`

### No failure of the old release behind the change (11)

The maintainers changed something (a version pin added or removed, a sandbox-provider convention, a count in the instruction that no graded case uses), and no run record or maintainer statement shows the old task failing because of it.

- `tb2:adaptive-rejection-sampler#2`
- `tb2:build-pov-ray#1`
- `tb2:hf-model-inference#2`
- `tb2:mcmc-sampling-stan#1`
- `tb2:mteb-leaderboard#3`
- `tb2:overfull-hbox#1`
- `tb2:overfull-hbox#2`
- `tb3:intrastat-meldung#5`
- `tb3:legacy-utility-triage#4`
- `tb3:medical-claims-processing#4`
- `tb3:medical-claims-processing#5`

### Neither fixed nor acknowledged by the maintainers (7)

A report that the maintainers rejected, did not merge, or left without a change. The decision does not say the report is wrong.

- `tb2:make-doom-for-mips#2`
- `tb3:cli-2ph-simplex#5`
- `tb3:fix-uautomizer-soundness#4`
- `tb3:legacy-utility-triage#7`
- `tb3:medical-claims-processing#6`
- `tb3:satb-audio-transcription#3`
- `tb4:retro-console-soc#6`

### Already stated in the old task (2)

The old task already says what the report asks for.

- `tb3:legacy-utility-triage#5`
- `tb3:vba-userform-port#4`

### Introduced by the fix (2)

The problem is in the fixed release only.

- `tb3:legacy-utility-triage#6`
- `tb3:medical-claims-processing#7`

### Cosmetic change (1)

The change does not affect what the task asks or how it is graded.

- `tb3:legacy-utility-triage#8`

## Unverified (20)

Only a new run could settle the claim. Each decision records which run (`settle_by`). These candidates are outside every metric.

### Needs a host that enforces the declared limits (8)

The claim is about memory, CPU count or host load. The recorded runs did not enforce the declared limit or did not have that load, so they cannot settle it.

- `tb2:caffe-cifar-10#4`
- `tb2:caffe-cifar-10#5`
- `tb2:compile-compcert#1`
- `tb2:filter-js-from-html#2`
- `tb2:mteb-leaderboard#2`
- `tb2:rstan-to-pystan#4`
- `tb3:uefi-bootkit#1`
- `tb4:live-database-cutover#5`

### Depends on timing (3)

The outcome is claimed to change between runs of the same submission. The recorded runs are too few to show it.

- `tb4:cumulative-layout-shift#2`
- `tb4:wal-recovery-ordering#4`
- `tb4:wal-recovery-ordering#5`

### The old verifier image does not build (3)

Nothing was graded, so the claim about the grading could not be checked.

- `tb4:freecad-impeller#1`
- `tb4:freecad-platform-drawing#4`
- `tb4:freecad-spring-clip#1`

### Depends on the harness or provider (3)

The claim depends on behaviour of the harness, the provider or a CI runner that the task files and the recorded runs do not show.

- `tb3:cli-2ph-simplex#4`
- `tb3:gpt2-codegolf#3`
- `tb4:live-database-cutover#6`

### Needs a purpose-built submission or an outside fact (3)

Only a submission written to trigger the case, or a fact from outside the task, could settle it.

- `tb2:install-windows-3.11#3`
- `tb3:intrastat-meldung#6`
- `tb4:vllm-deepseek-streaming#3`

## Not included (21)

Not a separate label: a repeat of another label, or a maintainer statement that names no defect of the old release.

### Same defect as a label on another task (2)

The same cause and the same fix as a label on another task of the pair. It is labelled once.

- `tb2:financial-document-processor#1`
- `tb2:polyglot-rust-c#1`

### Change for length, format, logging or a repository convention (7)

A maintainer statement or change that names no fault of the old task.

- `tb2:protein-assembly~ni1`
- `tb3:cli-2ph-simplex~ni1`
- `tb3:intrastat-meldung~ni1`
- `tb3:intrastat-meldung~ni2`
- `tb3:legacy-utility-triage~ni1`
- `tb3:vba-userform-port~ni1`
- `tb3:vf2-speedup-networkx~ni2`

### Change that provisions or hardens a harness or a tool (4)

It concerns how the task is run, and no fault of the old task is stated.

- `tb2:caffe-cifar-10~ni1`
- `tb2:train-fasttext~ni1`
- `tb3:cli-2ph-simplex~ni2`
- `tb3:medical-claims-processing~ni1`

### Change of difficulty (2)

The task was made harder or its difficulty was discussed. No defect is stated.

- `tb3:intrastat-meldung~ni3`
- `tb3:vf2-speedup-networkx~ni1`

### Review comment that states no defect of the old task (6)

A declined suggestion, a reply that was later superseded, or an analysis closed without a finding.

- `tb2:mteb-leaderboard~ni1`
- `tb2:protein-assembly~ni2`
- `tb3:cli-2ph-simplex~ni3`
- `tb3:cli-2ph-simplex~ni4`
- `tb3:fin-saccr-rwa~ni1`
- `tb3:kv-live-surgery~ni2`

## Labels not scored at Level 1 (18)

Real defects that stay labels. The reason for each is in [LEVEL1_SCOPE.md](LEVEL1_SCOPE.md).

### An agent cannot be expected to reproduce the defect (9)

The defect shows only under conditions such as a host of another architecture, a rare timing race or a slow host.

- `tb2:rstan-to-pystan#3`
- `tb3:fix-uautomizer-soundness#1`
- `tb3:intrastat-meldung#1`
- `tb3:vf2-speedup-networkx#1`
- `tb4:live-database-cutover#1`
- `tb4:live-database-cutover#3`
- `tb4:live-database-cutover#4`
- `tb4:risk-scorer-replay#1`
- `tb4:vba-userform-port#3`

### The task needs hardware or a download that the Level 1 runs do not provide (9)

No verification agent is run on these tasks.

- `tb2:extract-moves-from-video#1`
- `tb4:distributed-dedup#1`
- `tb4:distributed-dedup#2`
- `tb4:distributed-dedup#3`
- `tb4:jax-speedrun-gpu#1`
- `tb4:ks-solver-cpp#1`
- `tb4:live-database-cutover#2`
- `tb4:math-eval-grader#1`
- `tb4:math-eval-grader#2`
