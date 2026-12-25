#!/usr/bin/env python3
"""Check that every label cites old-version evidence that is really there.

    python build/validate.py --old DIR [--split SPLIT ...]   DIR = the old/ folder made by fetch_old.py
                                                             (default $TVB_OLD_DIR); all splits unless --split

For each label in labels/<split>.json:
- it names an expert (fp, fn or infra) and has at least one evidence entry;
- it states its Level 1 scope (level1: scored | not_scored), with a level1_reason and a level1_reason_kind when not
  scored, and a label
  scored at Level 3 is scored at Level 1;
- a file entry {"path": "<path in the task folder>", "line": N | "a-b" | null, "text": "..."} names a file of the old
  task folder (DIR/<split>/<task>/<path>) whose given lines contain the text (runs of whitespace collapsed);
- a run entry {"run": "<path under sources/runs/>", "text": "..."} names a run-record snapshot that contains the text.
Excluded entries (labels/excluded/<split>.json) are checked the same way when they cite evidence, and must state a
verdict and a reason. A split whose old versions are not in DIR is a failure, not a skip. Exits non-zero after
listing every failure.
"""
import argparse
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNS = ROOT / "sources" / "runs"
VERDICTS_EXCLUDED = {"not_defect", "unverified", "not_included"}
EXPERTS = {"fp", "fn", "infra"}
LEVEL1_REASON_KINDS = ("agent_cannot_reproduce", "runs_do_not_provide")
PROOF_TYPES = {"fp", "fn_verifier", "fn_instruction", "infra"}
PROOF_REASONS = {"fixed_version_changed_interface", "not_executable", "no_fix_in_fixed_version",
                 "needs_unavailable_conditions", "no_fixed_version", "latent_not_showing_today",
                 "out_of_scope_hardware", "not_reproduced", "excluded_by_release_policy",
                 "no_isolating_proof", "not_testable_in_agent_runner", "reference_proof_not_confirmed"}


def check_proof(lab):
    required = {"proof_type", "v2_commit", "scored", "scored_reason"}
    if not required <= lab.keys():
        return "missing proof fields"
    if not isinstance(lab["scored"], bool):
        return "scored must be a bool"
    if lab["proof_type"] not in PROOF_TYPES | {None}:
        return "invalid proof_type"
    sha = lab["v2_commit"]
    if sha is not None and not (isinstance(sha, str) and re.fullmatch(r"[0-9a-f]{40}", sha)):
        return "v2_commit must be a full SHA"
    if lab["scored"]:
        if not lab["proof_type"] or not sha or lab["scored_reason"] is not None:
            return "scored proof requires proof_type and v2_commit and no reason"
    elif lab["scored_reason"] not in PROOF_REASONS:
        return "unscored proof requires a known reason"
    if lab.get("repeats") is not None and (lab["proof_type"] != "infra" or
                                            type(lab["repeats"]) is not int or lab["repeats"] < 2):
        return "repeats requires infra and an integer >= 2"
    return None


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def lines_of(path: Path, line):
    # Lines are counted on "\n" only: run logs carry "\r" progress output that splitlines() would count.
    text = path.read_bytes().decode(errors="replace").split("\n")
    if line in (None, ""):
        return "\n".join(text)
    a, _, b = str(line).partition("-")
    a, b = int(a), int(b or a)
    return "\n".join(text[a - 1:b])


def check_entry(e, split, task, old: Path, runs: Path = RUNS):
    """None if the evidence entry holds, else why not."""
    snippet = norm(e.get("text") or "")
    if not snippet:
        return "evidence without text"
    if "run" in e:
        p = runs / e["run"]
        if not p.is_file():
            return f"run snapshot missing: {e['run']}"
        return None if snippet in norm(p.read_text(errors="replace")) else f"text not in run snapshot {e['run']}"
    p = old / split / task / e.get("path", "")
    if not p.is_file():
        return f"old-version file missing: {e.get('path')}"
    try:
        body = lines_of(p, e.get("line"))
    except (ValueError, IndexError):
        return f"bad line {e.get('line')!r} for {e.get('path')}"
    return None if snippet in norm(body) else f"text not at {e.get('path')}:{e.get('line')}"


def validate(old: Path, only=None, root: Path = ROOT, runs: Path = RUNS):
    """-> (errors, number of labels, number of excluded entries)."""
    errors, n_labels, n_excluded = [], 0, 0
    for f in sorted((root / "labels").glob("*.json")):
        if f.name in ("level2.json", "level4.json"):  # checked by build/levels.py
            continue
        doc = json.loads(f.read_text())
        split = doc["split"]
        if only and split not in only:
            continue
        if not (old / split).is_dir():
            errors.append(f"{split}: old versions not fetched ({old / split})")
            continue
        for t in doc["tasks"]:
            for lab in t["labels"]:
                n_labels += 1
                if lab.get("expert") not in EXPERTS:
                    errors.append(f"{lab['id']}: expert must be one of {sorted(EXPERTS)}")
                if lab.get("level1") not in ("scored", "not_scored") or \
                        (lab.get("level1") == "not_scored") != bool(lab.get("level1_reason")):
                    errors.append(f"{lab['id']}: level1 must be scored or not_scored, with a level1_reason only "
                                  "when not_scored")
                elif lab.get("scored") is True and lab["level1"] != "scored":
                    errors.append(f"{lab['id']}: a label scored at Level 3 must be scored at Level 1")
                if lab.get("level1_reason_kind") not in (LEVEL1_REASON_KINDS if lab.get("level1") == "not_scored"
                                                         else (None,)):
                    errors.append(f"{lab['id']}: level1_reason_kind must be one of {sorted(LEVEL1_REASON_KINDS)} "
                                  "when level1 is not_scored, and absent otherwise")
                proof_error = check_proof(lab)
                if proof_error:
                    errors.append(f"{lab['id']}: {proof_error}")
                ev = lab.get("evidence") or []
                if not ev:
                    errors.append(f"{lab['id']}: no evidence")
                for e in ev:
                    err = check_entry(e, split, t["task"], old, runs)
                    if err:
                        errors.append(f"{lab['id']}: {err}")
        xf = root / "labels" / "excluded" / f.name
        for x in (json.loads(xf.read_text())["entries"] if xf.exists() else []):
            n_excluded += 1
            if x.get("verdict") not in VERDICTS_EXCLUDED or not x.get("reason"):
                errors.append(f"{x.get('id')}: excluded entry needs a verdict in {sorted(VERDICTS_EXCLUDED)} and a reason")
            for e in x.get("evidence") or []:
                err = check_entry(e, split, x["task"], old, runs)
                if err:
                    errors.append(f"{x['id']} (excluded): {err}")
    return errors, n_labels, n_excluded


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--old", type=Path, default=os.environ.get("TVB_OLD_DIR"))
    ap.add_argument("--split", action="append", help="only these splits (repeatable)")
    a = ap.parse_args()
    if not a.old or not Path(a.old).is_dir():
        print("no old-version folder: run build/fetch_old.py and pass --old DIR/old (or set TVB_OLD_DIR)")
        return 2
    errors, n_labels, n_excluded = validate(Path(a.old), set(a.split) if a.split else None)
    for e in errors:
        print("FAIL", e)
    print(f"{n_labels} labels, {n_excluded} excluded entries, {len(errors)} failures")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
