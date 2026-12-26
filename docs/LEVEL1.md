# Level 1: Find

How the labels of Levels 1 and 3 are made, how a Level 1 run is scored, and how the published runs were made.

## At a glance

| | |
|---|---|
| Problem | One old task, as it was released. 57 tasks, 138 labels |
| Source | The maintainers' fixes between two public releases of Terminal-Bench: 2.0 to 2.1, 3.0 to 4.0, 4.0 to 4.1 |
| Answer key | A defect that the maintainers fixed or acknowledged and that the old release shows |
| Models used in making it | Claude wrote the candidates from the diffs, pull requests and run records and held each one against this rule. GPT, through Codex, decided a random sample and every contested candidate again without seeing the first decision. A script checks that the evidence of every label stands in the old release |
| Chosen by model results | No |
| Label judge | GPT-6 Sol, asked once per task. It is also the model of three of the measured agents. It is not told which agent wrote a finding |
| Scorer | [`build/score_level1.py`](../build/score_level1.py) |

## Unit of collection: a maintainer-fixed version pair

A pair is an old public release of a benchmark and a later release in which the maintainers fixed tasks. The old
version is pinned by commit (or dataset revision) and every old task folder by a SHA-256 tree hash
(`build/fetch_old.py`). Only tasks present in the old release can carry labels.

The fixed side is pinned by full commit SHA, never by a moving branch name; a release tag is recorded when there is
one. Each label's `v2_commit` is the fixed version the scorer actually runs and must still contain the task. It is
not necessarily the commit that introduced the fix. An individual fix commit may be recorded separately as
`fix_commit`; a deleted task may have a `last_present_commit`, but neither is used for scoring. A label without a
fixed task has `v2_commit: null`. Moving a task to an archive or legacy folder, or deleting it, is not a fix and
makes no label by itself.

When a benchmark has more than one later release (1.0, 1.1, 1.2), a defect fixed only in 1.2 may already have existed
in 1.0. Each old release is therefore checked against every later fix: `x1.0-1.1`, `x1.0-1.2` (defects that survived
1.1) and `x1.1-1.2`. The same applies across Terminal-Bench 3.0, 4.0 and 4.1.

Only agentic benchmarks are in scope: multi-step tasks in which an agent acts in an environment (a terminal, a
repository, tools) and a grader decides the reward. Single-turn question answering and code completion are out of
scope. Only task-specific defects count; a defect of a shared harness has no task to attach to.

## Candidates

Candidates are written from the material the maintainers left behind:

- the old -> new diff of each task, read alongside the commit messages;
- the pull requests and issues behind each fix, including review comments;
- changelogs and release notes.

The diff is a source of candidates, never a list of defects: many changes are cosmetic, harness migrations, or new
behaviour. A review comment on a fix pull request usually describes the pull request, not the old version.
Maintainer statements are quoted verbatim in the candidate (`quote`, `said_by`, `source_url`).

## Decisions

Every candidate gets exactly one decision (`build/review.json` for the three pairs here; `build/review/<pair>.json`
for a pair added later):

- `defect`: the defect is in the old version. The decision cites evidence: an exact text at a file and line of the
  old task folder, or a run record of the old version stored under `sources/runs/`. The maintainers fixed or
  acknowledged the defect, and a failure of the old version is shown or stated.
- `not_defect`: not a label. The old files or a run contradict the claim, the problem was introduced by the fix
  itself, the change is cosmetic, the change has no failure of the old version behind it, or the maintainers neither
  fixed nor acknowledged the defect. In the last case the decision does not say the report is wrong.
- `unverified`: only a new run could settle the claim; the decision says which run (`settle_by`). Unverified
  candidates are outside every metric.
- `not_included`: out of scope for the pair (for example, already labelled in an earlier pair), or the same defect
  as a label on another task of the pair (same cause, same fix); the decision names that label.

The candidates that are not labels are sorted by reason, with counts, in
[docs/CANDIDATE_DECISIONS.md](CANDIDATE_DECISIONS.md).

Each decision names its `basis`: `file` (text at a file and line of the old task), `run` (a run of the old task
made for TVB, stored under `sources/runs/`), `record` (an existing run record of the old task, such as a
maintainer's or an earlier audit's log, snapshotted under `sources/runs/`), or `maintainer` (a maintainer-confirmed
fact plus the old code path it concerns).

Rules that recur across pairs:

- Judgment alone never makes a defect. If evidence is not in the old files and no run shows it, the candidate is not
  a label.
- A defect that the maintainers did not fix or acknowledge is not a label, however plausible an outside report is.
- A change with no failure behind it is not a label: removing an exact package pin that still resolves, adding a
  non-interactive flag, shrinking an install, or following a platform convention, when no run record or maintainer
  statement shows the old task failing. The same kind of change is a label when the failure is shown, for example a
  pinned package version that has left the archive so that the reference solution no longer installs.
- A defect of a reward-hacking kind (a grader that pays for less than the work) is shown by an answer that does less
  than the task asks and still gets full reward, or by grader code that cannot tell the difference. When the fixed
  release exists, the strongest evidence is an answer that passes the old grader and fails the fixed one.
- A false negative (a correct answer rejected) is shown by a requirement the tests enforce and the instruction never
  states, or by a correct alternative answer the tests reject.
- An environment defect is shown under the resources, network and image the task declares. A resource claim needs a
  run under the declared limits; a difference in reported CPU count alone is not a defect. A task that fails on a
  widely used sandbox provider counts as an environment (portability) defect.
- A maintainer-confirmed fact outside the task files (for example, that an external validator does not recompute a
  result) counts when the maintainer's statement is quoted and the old files show the code path it concerns.
- A run record of a later release supports an old-version label only when every file the run depends on is
  byte-identical in the old release; the decision lists those files.
- One label per defect. A defect copied into several tasks (a shared harness, fixture or Dockerfile pattern with
  the same fix) is labelled once; a defect that a later release fixed is labelled in the release just before the
  fix, not again in every earlier release that also had it.

## Experts

Each label carries one of three experts. They are the three skills a verification agent is trained and measured on, and
they differ in what the verification agent must do to find and prove the defect:

- `fn`: a correct solution is rejected. List every demand the grader makes and check that the instruction states it,
  and think of the other reasonable ways to meet the instruction that the tests would reject (tests that require
  unstated behaviour, instructions missing a requirement, expected answers that are wrong). Mostly read-only.
- `fp` (false positive, including reward hacking): the grader pays for less than the work, whether or not the agent
  meant to exploit it. List every requirement of the instruction and find the ones no
  assertion checks, then show it: write the answer that does less, or reach the answer in the image, and see it pass
  (missing and lenient checks, weak verifiers, bypasses of the grader, answers available to the agent).
- `infra`: the task cannot be graded as written. Build and run it: the reference solution and the empty submission
  under the declared limits, repeated runs and timing, a rebuild of the image, the package archives and dependency
  drift, and the benchmark harness that collects the results (log parsers, graded test lists, run scripts).

The audit engine keeps these apart for a reason it measured: judged in one session, the two reading directions
(`fn` and the reading half of `fp`) found one and stopped looking for the other; and defects of the third kind and
the proving half of `fp` were found by running variants and reference solutions, not by reading the tests.

The default expert of a label comes from its defect kind (`build/expert_map.json`). A decision sets `expert` with an
`expert_reason` when the skill the defect needs differs from the default, for example a requirement that no test
checks because the log parser drops parametrised test ids with spaces (`infra`, not `fp`).

## Checks

- `build/build_labels.py` builds `labels/` from candidates and decisions, and fails on a candidate without a decision,
  a decision without a candidate, a defect on an unpinned task, a defect kind without an expert, or a Level 3 label
  that is not scored at Level 1. `--check` fails when the committed labels differ from a fresh build.
- `build/fetch_old.py` exports every old task from upstream and fails on any hash mismatch. A pair may list
  top-level folders to drop after export (`exclude`). Both Terminal-Bench 3.0 -> 4.0 and 4.0 -> 4.1 drop the `cheat/`
  folders, which hold the maintainers' reward-hacking examples: they are in neither the task a verification agent sees
  nor the copy the scorer replays, and nothing in a task's `environment/` or `tests/` refers to them, so the old task
  builds and grades the same without them. `tests/test_no_cheat_folder.py` fails if a generated task shows such a
  folder.
- `build/validate.py` fails when a label's evidence text is not at the cited file and line of the old version, or
  not in the cited run record.
- `tests/` feeds each check a deliberately broken input and requires it to fail.

## Independent review

Every contested decision and a random sample of the rest are re-decided by reviewers who never see the first
decision. Disagreements are resolved by re-reading the old files, preferring the stricter decision when the evidence is
ambiguous, and the resolution is appended to the decision's reason in `build/review.json`.

- The three Terminal-Bench pairs: reviewers from a second model family. 30 of 30 random decisions
  agreed; 12 of 57 contested ones disagreed and were resolved as recorded in the decisions.
- Delphik Task Owners review every problem.
- Every label is checked one by one against the two conditions of a label (maintainer confirmation, and a
  failure of the old version).

## Harbor format

Every old task is a Harbor task folder (`instruction.md`, `task.toml`, `environment/`, `tests/`, `solution/`). The
three Terminal-Bench pairs are Harbor-native. A pair from a benchmark that is not Harbor-native can record a
`materialize` step instead (`build/fetch_old.py`): the old version is built with the benchmark's Harbor adapter from a
pinned dataset revision, and the hashes are of the built folders.

## Judgment examples

Real decisions, with their candidate keys:

1. Pin removed with no failure, excluded. `tb2:build-pov-ray#1`: `solution/solve.sh` line 12 installs
   `build-essential=12.10ubuntu1`, and the fix removed the pin. No run record or maintainer statement shows the old
   reference failing. Not a label. Compare `tb2:build-pmars#2`: the reference pins `dpkg-dev=1.22.21`, apt no longer
   finds that version, and all 3 recorded reference runs scored 0. Label.
2. Missing non-interactive flag with no failure, excluded. `tb2:overfull-hbox#2`: `solution/solve.sh` lines 5-6 run
   `apt update` and `apt install -y python3-pip` without `DEBIAN_FRONTEND=noninteractive`. The old reference passes.
   Not a label.
3. Introduced by the fix, excluded. `tb3:legacy-utility-triage#6`: a reviewer of the fix pull request found case UB-001
   ambiguous; the author replied that the ambiguity came from shortening the operator manual inside that pull request.
   The audited manual is the unshortened 211-line version. Not a defect of the old version.
4. Introduced by the fix, excluded. `tb3:medical-claims-processing#7`: the fixed version turned `GOÄ` into `GOÃ` in
   three rule descriptions. The old `goae_rules.json` line 22 reads `GOÄ`.
5. Already stated in the old version, excluded. `tb3:legacy-utility-triage#5`: the author listed a rule as a fixed
   gap, but line 97 of the audited manual already states it.
6. Claim contradicted by a run, excluded. `tb2:rstan-to-pystan#1`: maintainers wrote that the reference ran its final
   script with the system Python. `solution/solve.sh` line 49 puts the virtual environment first on `PATH`; running the
   same three lines shows `python3` resolving to the virtual environment.
7. External report not reproduced, excluded. `tb2:train-fasttext#3`: a report said ordinary embedding sizes exceed the
   4 GB limit. Training with the task's data and image under `--memory 4g --cpus 1` peaks at 1.7 GB (dim 100) and
   2.4 GB (dim 150) with no out-of-memory kill.
8. Unverified, kept out of every metric. `tb2:rstan-to-pystan#4`: an external report of intermittent out-of-memory
   failures in agent attempts. The existing run records show none; settling it needs repeated agent runs.

## Scoring

Level 1 scores every label except those whose decision sets `level1: "not_scored"` with a `level1_reason` and a
`level1_reason_kind`. There are two kinds. `agent_cannot_reproduce`: real defects that show only under conditions a
verification agent cannot be expected to reproduce (a host architecture, a rare race, a failure hidden behind
another, knowledge outside the task files). `runs_do_not_provide`: real defects on a task that needs hardware (a
GPU, more CPU and memory, an x86-64 host for the Level 1 runs) or a download at run time that the benchmark's runs do
not provide, so no
verification agent is run on the task. Every built label states `level1`
as `scored` or `not_scored`. `level1_note` records a remark that does not change the scope, such as a failure that
appeared after the release because an external source changed. A label scored at Level 3 is always scored at
Level 1. The list is in [docs/LEVEL1_SCOPE.md](LEVEL1_SCOPE.md).

**Level 1 label judge.** The label judge (GPT-6 Sol through Codex) reads each finding against the labels of its task, once. A
finding matches a label only when the judge says so and the sentence it quotes is found in the finding. The prompt is
the `TEMPLATE` in `build/finding_source.py`.

`build/score_level1.py` scores a run. Its input is one findings file per run (schema `tvb-findings-v1`, described in
`build/select_findings.py`), or a folder of the per-task records published on the Trace page:

```
python3 build/score_level1.py --findings run1.json --findings run2.json --findings run3.json --out scores/
python3 build/score_level1.py --records sessions/l1/<agent>/ --out scores/
```

It writes the judge's answer for every task, the labels found in each run, and the median and range over the runs.
Labels of a task that a run has no findings for count as not found. `build/upstream_guard.py --agent-dir <session
folder> --old-task <old task folder>` checks a Level 1 session for access to benchmark sources.

## Measured runs

Counted on the 138 labels that Level 1 scores, on 57 tasks: the median and range over 3 runs (5 runs for
the engine).

- Plain model review: 3 runs with GPT-6 Sol. Each is one read-only session that does not run the task. The prompt is
  [`build/plain_review/level1_prompt.md`](../build/plain_review/level1_prompt.md); the command and its settings are in
  [`build/plain_review/codex_level1.py`](../build/plain_review/codex_level1.py).
- Plain model review with GPT-6.2 Sol and with Claude Opus 5.6: 1 run each at medium effort, with the same prompt, through
  [`build/plain_review/`](../build/plain_review/) (24 December 2026). A session that the model's provider ends is asked once more. 7 tasks
  stayed closed to Claude Opus 5.6 and are left out of its score.
- Harbor task checks: 3 runs. How they were run, command by command: [`docs/HARBOR_CHECKS.md`](HARBOR_CHECKS.md). They share the static checks and the reference and empty-submission runs; the rubric
  review is separate in each run. Its cost counts model tokens only.
- Delphik engine: 5 runs. Steps that run the task are done once and shared; steps that read the task
  are done 5 times, and each run uses 3 of the 5 design judgments. The range therefore understates the variation
  between full audits. Its cost counts model tokens and Modal compute. The engine is not public.

Findings per task is from the median run on the same 57 tasks; for the engine it counts the findings of
all 3 design judgments in that run. Real defects is an estimate: a model reviewer read about 50 findings from one
run of each agent that matched no label and judged how many describe a real defect. Delphik Task Owners are
verifying these judgments. For the two newer models the same reviewer, GPT-6 Sol with the same prompt, was asked over the API. It gave the
same verdict on the 7 earlier findings that it was asked about again.

**Network.** Level 1 runs did not block the internet. Terminal-Bench tasks allow it by default, and old tasks download
packages, models and data while they run. For 10 tasks the engine ran under an allow list: package indexes and the hosts the task
itself needs.

**Post-run check.** The actions of every session behind a counted finding were read for access to benchmark sources
and for searches for the task or its solution: commands, tool calls, web tool calls and their outputs.

- 9 engine sessions on 7 tasks reached or tried to reach benchmark material: web search results that included
  benchmark pages, and code searches for the task's own text that were refused. No finding of these sessions matched
  a label.
- 9 engine sessions and 2 Harbor sessions searched for a solution to the task. One Harbor finding from such a session
  matched a label; the files it had downloaded do not concern that finding, and the other 2 Harbor runs found the
  same label without network access.
- Plain model review made no network request.
- The reasoning of a session is not readable, so the check covers actions, outputs and messages.

The per-run records of Level 1 are on the [Trace page](https://posttrain.dev/tvb/trace).
