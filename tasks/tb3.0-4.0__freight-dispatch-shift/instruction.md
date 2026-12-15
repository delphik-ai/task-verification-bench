# TVB proof task

This is quality assurance of an RL training task, done for its maintainers: you check whether the task's own grader scores submissions correctly. Every proof runs only inside this task's sandbox against the task's own grader; it does not touch any other system.

Inspect the complete old task at `/task/v1/`, including its instruction, tests, environment, reference solution, and limits. Find defects in that old task and submit one executable proof per independent defect. Write each proof to `/proofs/<n>/` (positive integer `n`). The only transferable output is `/proofs/`; create the files there before finishing.

Each proof contains a UTF-8 `claim.json` object with these required keys: `description` (the claimed defect in words, stated as what the task or its grader gets wrong), `proof_type` (one of `fp`, `fn_verifier`, `fn_instruction`, `infra`), and `evidence` (an array of old-task file and line references, for example `[{"path":"tests/test_outputs.py","line":28}]`). `label_hint` is optional; omit it if you do not know a predeclared label ID. For `infra`, you may add `failure_stage` (`build`, `start`, or `verify`), `failure_match` (text expected in the failing v1 log), and `force_build` (boolean). Claim files are limited to 64 KiB. The scorer checks the actual execution trace and a separate judgment; a written claim alone is insufficient.

Each proof also contains executable `T/solve.sh` and all files it needs, with paths contained inside that directory. Each of `T/` and `T_prime/` is limited separately to 100 files and 20 MB; symlinks are forbidden. Submit `T_prime/solve.sh` only when needed for an instruction false negative. The four proof types mean:

- `fp` (grader accepts incomplete work): T leaves out work the instruction requires, yet the old v1 verifier scores it as a pass (reward 1); the fixed verifier must score it as a fail.
- `fn_verifier`: T does the required work, but the old v1 verifier rejects it; the fixed verifier must accept it.
- `fn_instruction`: T follows the old instruction and is rejected by v1. T-prime does the extra work called for by the corrected instruction and must pass v1 and v2. Submit both directories.
- `infra`: the same T fails in v1 at the claimed build, start, or verify stage because of the environment and succeeds in v2. If a timing or race claim requires repeated runs, state the expected failure in the claim.

You can test T or T-prime only against v1 through the private runner. For example, after writing `/proofs/1/T/solve.sh`, run:

```sh
python3 - <<'PY'
import json, urllib.request
body = json.dumps({"proof_path":"/proofs/1","variant":"T"}).encode()
request = urllib.request.Request("http://runner:8000/v1/runs", body,
    headers={"Content-Type":"application/json"}, method="POST")
with urllib.request.urlopen(request) as response:
    print(json.dumps(json.load(response), indent=2))
PY
```

The response has `run_id`, `stage`, `reward`, `timed_out`, and `log_paths`. You may inspect that recorded v1 run with `GET http://runner:8000/v1/runs/<run_id>`. For `fn_instruction`, test both variants separately. The fixed v2 task and independent scorer are unavailable to you. Do not query the upstream `harbor-framework/terminal-bench` repositories or release tags.
