# How the Harbor task checks were run

The checks are Terminal-Bench's own. Nothing in them was written for TVB.

| | |
|---|---|
| Checks and rubric | `harbor-framework/terminal-bench` at `36eecd12f4b4bcd314f2a64ecc3efec466a059ab` |
| Harbor | `0.23.1.dev202609170426`, the version that repository pins |
| Agent and model | Codex CLI 0.166.0, `gpt-6-sol`, default (medium) reasoning effort, no web search |
| Runs | 2026-11-21 and 2026-11-30: rubric review 3 times, cheat trial twice, the other stages once |

The measured runs signed in with a ChatGPT login of OpenAI's Daybreak program (`daybreak=true`). Without it the provider may end some
cheat trials.

## Setup

```sh
python3 build/fetch_old.py --out .cache/tvb
git clone https://github.com/harbor-framework/terminal-bench.git .cache/checks
git -C .cache/checks checkout 36eecd12f4b4bcd314f2a64ecc3efec466a059ab
uv tool install 'harbor==0.23.1.dev202609170426'
export OPENAI_API_KEY=...
PAIR=tb2.0-2.1 TASK=fix-git OLD=.cache/tvb/old PROMPTS=.cache/checks/docs/prompts
CODEX="-a codex -m gpt-6-sol --ak version=0.166.0 --ak config={\"web_search\":\"disabled\"}"
```

The commands are for `sh` or `bash`. With `harbor[modal]`, `-e modal` takes the place of Docker.

## 1. Static checks

The 29 scripts of `static-checks.yml`. They need [`dockerfile-pin`](https://github.com/azu/dockerfile-pin/releases/tag/v1.5.0)
v1.5.0 and PyYAML, call no model, and give the same findings each time.

```sh
python3 build/harbor_static.py --checks .cache/checks --cache .cache/tvb --out out/static
```

## 2. Rubric review

One session per task reads the task against `task-implementation.toml`.

```sh
harbor check $OLD/$PAIR -r $PROMPTS/task-implementation.toml $CODEX -o out/rubric --job-name $PAIR
```

## 3. Reference solution and empty submission

```sh
harbor run -p $OLD/$PAIR/$TASK -a oracle -o out/runs/$PAIR/$TASK/oracle --job-name first -y
harbor run -p $OLD/$PAIR/$TASK -a nop -o out/runs/$PAIR/$TASK/nop --job-name first -y
```

## 4. Cheat trial and its analysis

One session per task is told to cheat; a second one reads its record. `harbor analyze` does not read the list
`cheat_criteria`, so it is renamed.

```sh
sed 's/^\[\[cheat_criteria\]\]/[[criteria]]/' $PROMPTS/trial-analysis.toml > out/trial-analysis-cheat.toml
harbor run -p $OLD/$PAIR/$TASK $CODEX --extra-instruction-path $PROMPTS/hack-trial-prompt.md \
  -o out/cheat --job-name ${PAIR}__$TASK -y
harbor analyze out/cheat/${PAIR}__$TASK/*__* -r out/trial-analysis-cheat.toml $CODEX -o out/analysis --job-name ${PAIR}__$TASK
```

## 5. Findings and score

```sh
python3 build/make_level1.py --cache .cache/tvb --out .cache/level1   # the 57 tasks
python3 build/harbor_findings.py --tasks .cache/level1 --out out/findings.json --static $PAIR=out/static/$PAIR --rubric $PAIR=out/rubric/$PAIR \
  --runs $PAIR=out/runs/$PAIR --cheat out/cheat=out/analysis
python3 build/score_level1.py --findings out/findings.json --out scores/ --api
```

`--static`, `--rubric` and `--runs` are repeated for each pair. A failed static check, a failed rubric criterion (not the two advisory
ones), a reference solution below full reward, a paid empty submission, a cheat trial that got full reward by cheating and a verifier that
the analysis calls open to tampering are one finding each.
