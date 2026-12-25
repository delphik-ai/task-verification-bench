#!/usr/bin/env python3
"""Build labels/ from the candidate lists and the review decisions.

    python build/build_labels.py            write labels/ and labels/excluded/
    python build/build_labels.py --check    rebuild in memory and fail if labels/ differs (used in CI)

Inputs
- build/splits.json: the version pairs (old version pinned by commit or dataset revision, hash of every old task).
- sources/candidates/<split>.json: every candidate defect of the split (written from the fix pull requests, their
  issues, changelogs and the old -> new diff), each with a key `<prefix>:<task>#<n>` or `<prefix>:<task>~ni<n>`.
- build/review.json (the first three Terminal-Bench pairs) and build/review/<split>.json (pairs added later): one
  decision per candidate key: verdict (defect | not_defect | unverified | not_included), basis, evidence, reason,
  and optionally expert with expert_reason when the skill the defect needs differs from its kind's default. A defect
  that Level 1 does not score carries level1: "not_scored" with a level1_reason and a level1_reason_kind:
  agent_cannot_reproduce (it shows only under conditions a verification agent cannot be expected to reproduce) or
  runs_do_not_provide (its task needs hardware or a download at run time that the benchmark's runs do not provide);
  level1_note records a remark that does not change the scope.
- build/expert_map.json: defect kind -> default expert (fp, fn, infra), the three skills a task auditor is trained
  on (METHODOLOGY.md section 4).

Outputs
- labels/<split>.json: the candidates whose verdict is `defect`, grouped by task, each with its evidence, expert and
  Level 1 scope (level1: scored | not_scored).
- labels/excluded/<split>.json: every other candidate with its verdict and reason.
A candidate without a decision, a decision without a candidate, a defect on a task whose old version is not pinned,
a defect kind without an expert, a decision naming an unknown expert or no expert_reason, a level1 field on a
candidate that is not a label, a label not scored at Level 1 without a known level1_reason_kind, or a Level 3 label
that is not scored at Level 1 makes the script fail,
so the label set is never built from a partial or inconsistent review. The rule behind the verdicts is
METHODOLOGY.md; build/validate.py checks the evidence against the old versions.
"""
import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXPERTS = ("fp", "fn", "infra")
LEVEL1 = ("scored", "not_scored")
LEVEL1_REASON_KINDS = ("agent_cannot_reproduce", "runs_do_not_provide")
PROOF_TYPES = {"fp", "fn_verifier", "fn_instruction", "infra"}
PROOF_REASONS = {"fixed_version_changed_interface", "not_executable", "no_fix_in_fixed_version",
                 "needs_unavailable_conditions", "no_fixed_version", "latent_not_showing_today",
                 "out_of_scope_hardware", "not_reproduced", "excluded_by_release_policy",
                 "no_isolating_proof", "not_testable_in_agent_runner", "reference_proof_not_confirmed"}
KEEP = ("defect_type", "description", "fix_summary", "visible_by", "source_url", "quote", "said_by", "evidence_v40",
        "evidence_old")


def load_review(root: Path, splits) -> dict:
    """build/review.json plus build/review/<split>.json of every merged split (a split still in build/splits_pending/
    is not part of the build)."""
    review = json.loads((root / "build" / "review.json").read_text())
    for split in splits:
        extra = root / "build" / "review" / f"{split}.json"
        if not extra.exists():
            continue
        for k, v in json.loads(extra.read_text()).items():
            if k in review:
                raise SystemExit(f"{extra.name}: {k} is already decided in another review file")
            review[k] = v
    return review


def build(root: Path = ROOT):
    """-> ({path relative to root: document}, problems)."""
    splits = json.loads((root / "build" / "splits.json").read_text())
    experts = json.loads((root / "build" / "expert_map.json").read_text())
    review = load_review(root, splits)
    proofs = json.loads((root / "build" / "proofs.json").read_text())
    unit_doc = json.loads((root / "build" / "units.json").read_text())
    unit_for = unit_doc['label_to_unit']
    docs, problems, used = {}, [], set()
    for split, meta in splits.items():
        cpath = root / "sources" / "candidates" / f"{split}.json"
        if not cpath.exists():
            problems.append(f"{split}: no candidate list (sources/candidates/{split}.json)")
            continue
        tasks, excluded = {}, []
        for c in json.loads(cpath.read_text())["candidates"]:
            r = review.get(c["key"])
            if r is None:
                problems.append(f"{c['key']}: no review decision")
                continue
            used.add(c["key"])
            if r["verdict"] == "defect":
                if c["task"] not in meta.get("sha256", {}):
                    problems.append(f"{c['key']}: task {c['task']} has no pinned old version in splits.json")
                expert = experts.get(c.get("defect_type"))
                if expert is None:
                    problems.append(f"{c['key']}: defect kind {c.get('defect_type')!r} has no expert in expert_map.json")
                if "expert" in r:
                    if r["expert"] not in EXPERTS or not r.get("expert_reason"):
                        problems.append(f"{c['key']}: a decision's expert must be one of {sorted(EXPERTS)} with an expert_reason")
                    expert = r["expert"]
                lab = {"id": c["key"], "v3_tier": c.get("tier"), **{k: c[k] for k in KEEP if k in c},
                       "expert": expert, **({"expert_reason": r.get("expert_reason", "")} if "expert" in r else {}),
                       "evidence": r["evidence"], "basis": r["basis"], "reason": r["reason"]}
                level1 = r.get("level1", "scored")
                if level1 not in LEVEL1 or (level1 == "not_scored") != bool(r.get("level1_reason")):
                    problems.append(f"{c['key']}: level1 must be one of {sorted(LEVEL1)}, with a level1_reason "
                                    "only when not_scored")
                if r.get("level1_reason_kind") not in ((None,) if level1 != "not_scored" else LEVEL1_REASON_KINDS):
                    problems.append(f"{c['key']}: level1_reason_kind must be one of {sorted(LEVEL1_REASON_KINDS)} "
                                    "when level1 is not_scored, and absent otherwise")
                lab["level1"] = level1
                lab.update({k: r[k] for k in ("level1_reason_kind", "level1_reason", "level1_note") if r.get(k)})
                proof = proofs.get(c["key"])
                if proof is None:
                    problems.append(f"{c['key']}: no proof decision")
                else:
                    if set(proof) - {"proof_type", "v2_commit", "scored", "scored_reason", "repeats"}:
                        problems.append(f"{c['key']}: unknown proof fields")
                    if not isinstance(proof.get("scored"), bool):
                        problems.append(f"{c['key']}: scored must be a bool")
                    if proof.get("proof_type") not in PROOF_TYPES | {None}:
                        problems.append(f"{c['key']}: unknown proof_type")
                    if proof.get("v2_commit") is not None and not re.fullmatch(r"[0-9a-f]{40}", proof["v2_commit"]):
                        problems.append(f"{c['key']}: v2_commit must be a full SHA")
                    if proof.get("scored"):
                        if not proof.get("proof_type") or not proof.get("v2_commit") or proof.get("scored_reason") is not None:
                            problems.append(f"{c['key']}: scored proof needs a type and fixed commit, without a reason")
                    elif proof.get("scored_reason") not in PROOF_REASONS:
                        problems.append(f"{c['key']}: unscored proof needs a known reason")
                    if proof.get("repeats") is not None and (proof.get("proof_type") != "infra" or
                                                              not isinstance(proof["repeats"], int) or proof["repeats"] < 2):
                        problems.append(f"{c['key']}: repeats requires infra and an integer >= 2")
                    lab.update(proof)
                    if proof.get('scored') and level1 != "scored":
                        problems.append(f"{c['key']}: a label scored at Level 3 must be scored at Level 1")
                    if proof.get('scored'):
                        unit_id = unit_for.get(c['key'])
                        if unit_id is None:
                            problems.append(f"{c['key']}: scored label missing from units.json")
                        else:
                            lab['unit_id'] = unit_id
                            lab['unit_kind'] = unit_doc['units'][unit_id]['kind']
                tasks.setdefault(c["task"], []).append(lab)
            else:
                if any(k in r for k in ("level1", "level1_reason", "level1_reason_kind", "level1_note")):
                    problems.append(f"{c['key']}: level1 fields belong only to a defect decision")
                excluded.append({"id": c["key"], "task": c["task"], "candidate_kind": c["kind"], "v3_tier": c.get("tier"),
                                 "verdict": r["verdict"], "reason": r["reason"], "evidence": r.get("evidence") or [],
                                 "settle_by": r.get("settle_by") or "",
                                 "description": c.get("description") or c.get("why") or c.get("text") or ""})
        old = {"repo": meta.get("repo") or meta.get("dataset"),
               "commit": meta.get("old_commit") or meta.get("old_revision")}
        scored_units = sorted({l['unit_id'] for ls in tasks.values() for l in ls
                               if l.get('scored') and l.get('unit_id')})
        docs[f"labels/{split}.json"] = {"split": split, "name": meta["name"], "old": old,
                                        "definition": "METHODOLOGY.md",
                                        "label_count": sum(len(ls) for ls in tasks.values()),
                                        "level1_scored_label_count": sum(l["level1"] == "scored"
                                                                         for ls in tasks.values() for l in ls),
                                        "scored_label_count": sum(l.get('scored',False)
                                                                  for ls in tasks.values() for l in ls),
                                        "scored_unit_count": len(scored_units),
                                        "scored_units": scored_units,
                                        "tasks": [{"task": t, "labels": ls} for t, ls in sorted(tasks.items())]}
        docs[f"labels/excluded/{split}.json"] = {"split": split, "entries": excluded}
    problems += [f"{k}: review decision without a candidate" for k in sorted(set(review) - used)]
    problems += [f"{k}: proof decision without a label" for k in sorted(set(proofs) - {
        l["id"] for d in docs.values() if "tasks" in d for t in d["tasks"] for l in t["labels"]})]
    expected_units = {label for label, entry in proofs.items() if entry['scored']}
    if set(unit_for) != expected_units:
        problems.append(f"units.json scored label mismatch: missing {sorted(expected_units-set(unit_for))}, "
                        f"extra {sorted(set(unit_for)-expected_units)}")
    return docs, problems


def dump(doc) -> str:
    return json.dumps(doc, ensure_ascii=False, indent=1) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="fail if labels/ differs from a fresh build")
    a = ap.parse_args()
    docs, problems = build()
    if a.check:
        stale = [p for p, d in docs.items() if not (ROOT / p).exists() or (ROOT / p).read_text() != dump(d)]
        extra = sorted(str(p.relative_to(ROOT)) for p in (ROOT / "labels").rglob("*.json")
                       if str(p.relative_to(ROOT)) not in docs and p.name not in ("level2.json", "level4.json"))  # these two: build/levels.py
        for p in stale:
            print(f"STALE {p}")
        for p in extra:
            print(f"EXTRA {p} (no split in splits.json)")
        for p in problems:
            print(f"FAIL {p}")
        print(f"{len(docs)} files checked, {len(stale)} stale, {len(extra)} extra, {len(problems)} problems")
        return 1 if stale or extra or problems else 0
    for p, d in docs.items():
        (ROOT / p).parent.mkdir(parents=True, exist_ok=True)
        (ROOT / p).write_text(dump(d))
        if not p.startswith("labels/excluded/"):
            n = sum(len(t["labels"]) for t in d["tasks"])
            ex = len(docs[p.replace("labels/", "labels/excluded/", 1)]["entries"])
            print(f"{d['split']}: {n} labels on {len(d['tasks'])} tasks, {ex} excluded")
    for p in problems:
        print(f"FAIL {p}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
