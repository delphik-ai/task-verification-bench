<p>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/brand/tvb-wordmark-dark.svg">
    <img src="docs/brand/tvb-wordmark.svg" alt="TVB" width="160">
  </picture>
</p>

# TVB: Task Verification Bench (Preview)

A benchmark of how well an AI agent finds, judges, proves and patches real defects in RL tasks, scored against what
the maintainers and authors of public benchmarks decided and fixed. Maintained by [Delphik](https://posttrain.dev).

[Website](https://posttrain.dev/tvb) · [Paper](https://openreview.net/forum?id=QdDcI0Ftvo)

**Preview release.** TVB is a continuous benchmark: tasks are added and labels are revised as maintainers publish fixes.

## Levels

- **Level 1: Find.** The verification agent reads a task in its old release (v1) and states each defect in writing. A
  label counts when the label judge matches a finding to it. This measures recall.
- **Level 2: Judge.** The verification agent gets a claim that a task is defective and decides whether it holds. An answer
  counts when it gives the verdict and the reason of the task's author. The score is the mean of the rates on defects and on non-defects.
- **Level 3: Prove.** The verification agent submits an executable proof. A label counts when the proof gives
  different results on v1 and the fixed release (v2) in the way the label's defect type requires, and the label judge
  confirms that it shows that defect.
- **Level 4: Patch.** The verification agent finds the defects in a task and patches them while keeping the task author's
  intent. It gets no report. A known defect counts when the agent's list states it and the patched task is free of it.

<!-- levels:begin -->
| Level | Problems | Measured on | Public |
|---|---|---|---|
| 1 | `labels/`, pinned old tasks | 138 labels, 57 tasks | all |
| 2 | [`tasks-level2/`](tasks-level2/) | 66 claims, 46 tasks | 20 claims |
| 3 | [`tasks/`](tasks/) | 90 labels, 46 tasks | all |
| 4 | [`tasks-level4/`](tasks-level4/) | 56 defects, 36 problems | 16 defects, 6 problems |
<!-- levels:end -->

The claims of Level 2 and the problems of Level 4 that are not public are held back.

## Results

The results of the measured verification agents are on the [website](https://posttrain.dev/tvb). Every run, finding,
proof and per-label result of the public problems is on the [Trace page](https://posttrain.dev/tvb/trace); the tables and the per-run records are in
[`results/`](results/).

## Quick start

Requirements: Python 3.11+, Git, uv, a Linux x86-64 Docker host or Modal, and the CLI and login of the agent you run.

```sh
git clone https://github.com/delphik-ai/task-verification-bench.git
cd task-verification-bench
uv tool install 'harbor[modal]==0.21.0'
python3 build/fetch_old.py --out .cache/tvb --with-fixed
python3 build/make_tasks.py --cache .cache/tvb

# Level 3 on one task
harbor run -p tasks -i tb2.0-2.1__fix-git \
  -a codex -m gpt-6-sol \
  --ak config=build/codex_level3.toml \
  --ak version=0.173.0 --ak web_search=disabled \
  -e docker \
  --job-name tvb-quickstart --jobs-dir jobs \
  --n-concurrent 1 --max-retries 0 --yes

# final score
TVB_VERIFIER="$(find jobs/tvb-quickstart -type d -name verifier -print -quit)"
python3 build/judge.py --task tasks/tb2.0-2.1__fix-git --verifier "$TVB_VERIFIER"
```

The public claims of Level 2 are ordinary Harbor problems. The scorer asks a model whether the reason is the author's, so it
needs a key. Set it before the run: without one, the answers are not scored.

```sh
export ANTHROPIC_API_KEY=...   # or OPENAI_API_KEY, GEMINI_API_KEY
harbor run -p tasks-level2 -a claude-code -m claude-opus-5-6 -e docker --jobs-dir jobs
```

On Modal, use `-e modal`.

Running on Modal, all tasks, authentication and leaderboard submission: [Quick start page](https://posttrain.dev/tvb/quick-start).

Level 1 is scored from a findings file. The plain model review of a `gpt-`, `claude-` or `gemini-` model:

```sh
export OPENAI_API_KEY=...
python3 build/make_level1.py --cache .cache/tvb --out .cache/level1
PYTHONPATH=build/plain_review harbor run -p .cache/level1 --agent agent:Find -m gpt-6.2-sol \
  -e docker --job-name level1 --jobs-dir jobs --yes
python3 build/make_level1.py --job jobs/level1 --findings run1.json
python3 build/score_level1.py --findings run1.json --out scores/ --api
```

How the Harbor task checks were run: [docs/HARBOR_CHECKS.md](docs/HARBOR_CHECKS.md).

`--agent agent:Judge -p tasks-level2` runs the same reviewer on Level 2 and `--agent agent:Patch -p tasks-level4` on Level 4
([METHODOLOGY.md](METHODOLOGY.md), sections 9 to 11). Level 4 is scored from the job of the run:

```sh
python3 build/score_level4.py --job jobs/level4 --out scores4/ --api
```

## Dataset of Levels 1 and 3

<!-- stats:begin -->
**65 problems, 156 labels.** Level 1 scores **138 labels on 57 tasks**; the other 18 are kept and not scored. Level 3 scores **90 of them on 46 tasks**. A problem is one old task. Old tasks pinned counts every old task whose files are pinned: the problems, 8 tasks whose candidates were all decided not to be labels, and 37 tasks with no candidate.

| Pair | Problems (old tasks with labels) | Labels | Scored at Level 1 | fp | fn | infra | Old tasks pinned | Not a defect | Unverified | License |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| Terminal-Bench 2.0 -> 2.1 (`tb2.0-2.1`) | 19 | 27 | 25 | 1 | 17 | 9 | 52 | 16 | 7 | Apache-2.0 |
| Terminal-Bench 3.0 -> 4.0 (`tb3.0-4.0`) | 16 | 45 | 42 | 12 | 24 | 9 | 23 | 27 | 4 | Apache-2.0 |
| Terminal-Bench 4.0 -> 4.1 (`tb4.0-4.1`) | 30 | 84 | 71 | 65 | 10 | 9 | 35 | 1 | 9 | Apache-2.0 |
| **Total** | 65 | 156 | 138 | 78 | 51 | 27 | 110 | 44 | 20 | |
<!-- stats:end -->

- Why each of the 241 candidate defects did or did not become a label: [docs/CANDIDATE_DECISIONS.md](docs/CANDIDATE_DECISIONS.md).
- The labels that each level does not score: [docs/LEVEL1_SCOPE.md](docs/LEVEL1_SCOPE.md), [docs/LEVEL3_EXCLUSIONS.md](docs/LEVEL3_EXCLUSIONS.md).
- Label and scoring rules: [METHODOLOGY.md](METHODOLOGY.md). Contributing: [CONTRIBUTING.md](CONTRIBUTING.md).

## License

Levels 1 and 3 are fully open source; part of Levels 2 and 4 is held back. Code: [Apache-2.0](LICENSE). Labels, decisions and documentation: [CC BY 4.0](LICENSE-DATA). The
tasks in `tasks/`, `tasks-level2/` and `tasks-level4/` include pinned copies of upstream task files; those files retain their upstream licenses
(listed per pair in `build/splits.json`; Terminal-Bench and Terminal-Bench Science are Apache-2.0).

## Citation

Cite the paper for the method and the repository for the data and results of this release.

```bibtex
@inproceedings{parkcan,
  title     = {Can LLMs Detect Benchmark Defects? A Meta-Benchmark from Benchmark Updates},
  author    = {Park, Jongwon},
  booktitle = {Deep Learning for Code: Towards Human-Centered Coding Agents},
  year      = {2026}
}

@misc{delphik2026tvb,
  title  = {TVB: Task Verification Bench},
  author = {{Delphik}},
  year   = {2026},
  url    = {https://github.com/delphik-ai/task-verification-bench}
}
```
