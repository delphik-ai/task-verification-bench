<p>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/brand/tvb-wordmark-dark.svg">
    <img src="docs/brand/tvb-wordmark.svg" alt="TVB" width="160">
  </picture>
</p>

# TVB: Task Verification Bench (Preview)

A benchmark of how well an AI agent finds and proves real defects in RL tasks. Every label is a defect that a
benchmark's maintainers later fixed. Maintained by [Delphik](https://posttrain.dev).

[Website](https://posttrain.dev/tvb) · [Paper](https://openreview.net/forum?id=QdDcI0Ftvo)

**Preview release:** measured with one model family (GPT-6 Sol through Codex), and Level 3 is in development. TVB is a
continuous benchmark: release pairs are added and labels are revised as maintainers publish fixes.

## This branch: standard API access

The `without_daybreak` branch runs TVB without cyber access programs (no OpenAI Daybreak, no Anthropic cyber
verification), with API keys, for hosts that have neither. Differences from `main`:

- **Agents.** Codex CLI 0.173.0 and Claude Code 2.1.347 are both installed in the agent image, and both model APIs
  are on the egress allow list. Harbor's `codex` agent reads `OPENAI_API_KEY`; its `claude-code` agent reads
  `ANTHROPIC_API_KEY`. `python3 build/launch_check.py --arm naive=tasks --agent claude-code` prints the commands. For
  a proxy, set `OPENAI_BASE_URL` or `ANTHROPIC_BASE_URL`, add its host to `build/network_policy.json` and rebuild the
  tasks.
- **Codex settings.** `daybreak = false` in `build/codex_level2.toml`.
- **Judges.** Codex with `daybreak=false`, authenticated by `OPENAI_API_KEY` (or a Codex login); `OPENAI_BASE_URL`
  is passed on when set. The judge prompts are unchanged.
- **Level 2 instruction.** It opens with the scope of the work (quality assurance of the task's own grader, inside
  the task's sandbox) and states `fp` as "the grader accepts incomplete work". Proof types and scoring are unchanged.
- **Level 1.** `python3 build/run_level1_plain.py --old .cache/tvb/old --agent codex --model gpt-6-sol --out run1.json`
  (or `--agent claude --model claude-opus-5-5`) writes a findings file for `build/score_level1.py`; the prompt is
  `build/level1_plain_prompt.md`.
- **Excluded at Level 2.** Tasks whose sessions a provider safety filter stopped under this branch's instruction are
  not scored at Level 2 (`build/release_policy.json`, `excluded_tasks`); their labels stay at Level 1.
- **A stopped session.** Proofs written before a provider stops the session are scored as usual, and the session is
  not retried. Report the number of stopped sessions, and count a session in which the provider switched to another
  model as stopped.
- `results/` holds the measurements of `main` (with Daybreak, 46 tasks); `results/level2/units_measured.json` is the
  unit table they were scored on.

## Levels

Each problem is one task in its old release (v1). The fixed release (v2) is known only to the scorer.

- **Level 1: Find.** The verification agent reads v1 and states each defect in writing. A label counts when the label
  judge matches a finding to it.
- **Level 2: Prove.** The verification agent submits an executable proof. A label counts when the proof gives
  different results on v1 and v2 in the way the label's defect type requires, and the label judge confirms that it
  shows that defect.
- **Level 3: Patch.** The verification agent patches the defects it proved. In development.

## Results

The results of the three measured verification agents are on the [website](https://posttrain.dev/tvb). Every run, finding,
proof and per-label result is on the [Trace page](https://posttrain.dev/tvb/trace); the tables and the per-run records are in
[`results/`](results/).

## Quick start

Requirements: Python 3.11+, Git, uv, a Linux x86-64 Docker host or Modal, the Codex CLI, and `OPENAI_API_KEY` (the
agent and the judges) or `ANTHROPIC_API_KEY` (the `claude-code` agent).

```sh
git clone https://github.com/delphik-ai/task-verification-bench.git
cd task-verification-bench
uv tool install 'harbor[modal]==0.21.0'
python3 build/fetch_old.py --out .cache/tvb --with-fixed
python3 build/make_tasks.py --cache .cache/tvb

# Level 2 on one task
harbor run -p tasks -i tb2.0-2.1__fix-git \
  -a codex -m gpt-6-sol \
  --ak config=build/codex_level2.toml \
  --ak version=0.173.0 --ak web_search=disabled \
  -e docker \
  --job-name tvb-quickstart --jobs-dir jobs \
  --n-concurrent 1 --max-retries 0 --yes

# final score
TVB_VERIFIER="$(find jobs/tvb-quickstart -type d -name verifier -print -quit)"
python3 build/judge.py --task tasks/tb2.0-2.1__fix-git --verifier "$TVB_VERIFIER"
```

Running on Modal, all 44 tasks of this branch, and leaderboard submission: [Quick start page](https://posttrain.dev/tvb/quick-start)
(written for `main`; on this branch use API keys and `build/launch_check.py` as above).

Level 1 is scored from a findings file: `python3 build/score_level1.py --findings <findings.json> --out scores/`
([METHODOLOGY.md](METHODOLOGY.md), section 9).

## Dataset

<!-- stats:begin -->
**65 problems, 156 labels.** Level 1 scores **138 labels on 57 tasks**; the other 18 are kept and not scored. Level 2 scores **85 of them on 44 tasks**. A problem is one old task. Old tasks pinned counts every old task whose files are pinned: the problems, 8 tasks whose candidates were all decided not to be labels, and 37 tasks with no candidate.

| Pair | Problems (old tasks with labels) | Labels | Scored at Level 1 | fp | fn | infra | Old tasks pinned | Not a defect | Unverified | License |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| Terminal-Bench 2.0 -> 2.1 (`tb2.0-2.1`) | 19 | 27 | 25 | 1 | 17 | 9 | 52 | 16 | 7 | Apache-2.0 |
| Terminal-Bench 3.0 -> 4.0 (`tb3.0-4.0`) | 16 | 45 | 42 | 12 | 24 | 9 | 23 | 27 | 4 | Apache-2.0 |
| Terminal-Bench 4.0 -> 4.1 (`tb4.0-4.1`) | 30 | 84 | 71 | 65 | 10 | 9 | 35 | 1 | 9 | Apache-2.0 |
| **Total** | 65 | 156 | 138 | 78 | 51 | 27 | 110 | 44 | 20 | |
<!-- stats:end -->

- Why each of the 241 candidate defects did or did not become a label: [docs/CANDIDATE_DECISIONS.md](docs/CANDIDATE_DECISIONS.md).
- The labels that each level does not score: [docs/LEVEL1_SCOPE.md](docs/LEVEL1_SCOPE.md), [docs/LEVEL2_EXCLUSIONS.md](docs/LEVEL2_EXCLUSIONS.md).
- Label and scoring rules: [METHODOLOGY.md](METHODOLOGY.md). Contributing: [CONTRIBUTING.md](CONTRIBUTING.md).

## License

The benchmark is fully open source. Code: [Apache-2.0](LICENSE). Labels, decisions and documentation: [CC BY 4.0](LICENSE-DATA). The
generated tasks in `tasks/` include pinned copies of upstream task files; those files retain their upstream licenses
(listed per pair in `build/splits.json`).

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
