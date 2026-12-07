#!/usr/bin/env python3
"""Counts of the label set, written into README.md between the STATS markers.

    python build/stats.py            print the tables
    python build/stats.py --write    replace the block between <!-- stats:begin --> and <!-- stats:end --> in README.md
    python build/stats.py --check    fail if README.md's block is not what --write would produce (used in CI)
"""
import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BEGIN, END = "<!-- stats:begin -->", "<!-- stats:end -->"
EXPERTS = ("fp", "fn", "infra")


def tables() -> str:
    splits = json.loads((ROOT / "build" / "splits.json").read_text())
    units = json.loads((ROOT / "build" / "units.json").read_text())
    rows, kinds, total, l1_tasks = [], Counter(), Counter(), 0
    for split, meta in splits.items():
        lab = json.loads((ROOT / "labels" / f"{split}.json").read_text())
        exc = json.loads((ROOT / "labels" / "excluded" / f"{split}.json").read_text())["entries"]
        labels = [l for t in lab["tasks"] for l in t["labels"]]
        ex = Counter(l["expert"] for l in labels)
        verdicts = Counter(e["verdict"] for e in exc)
        kinds.update(l["defect_type"] for l in labels)
        license = re.sub(r"\s*\([^)]*\)", "", meta.get("license", ""))   # the table shows SPDX ids; details stay in splits.json
        l1_tasks += sum(any(l["level1"] == "scored" for l in t["labels"]) for t in lab["tasks"])
        r = {"split": split, "name": meta["name"], "license": license, "pinned": len(meta["sha256"]),
             "tasks": len(lab["tasks"]), "labels": len(labels),
             "level1": sum(l["level1"] == "scored" for l in labels), **{e: ex.get(e, 0) for e in EXPERTS},
             "not_defect": verdicts.get("not_defect", 0), "unverified": verdicts.get("unverified", 0)}
        rows.append(r)
        total.update({k: v for k, v in r.items() if isinstance(v, int)})
    total_problems, total_labels = total["tasks"], total["labels"]
    out = [f"**{total_problems} problems, {total_labels} labels.** "
           f"Level 1 scores **{total['level1']} labels on {l1_tasks} tasks**; the other "
           f"{total_labels - total['level1']} are kept and "
           "not scored. "
           f"Level 2 scores **{units['label_count']} of them on {len({u['task_id'] for u in units['units'].values()})} tasks**. "
           "A problem is one old task. "
           "Old tasks pinned counts every old task whose files are pinned: the problems, 8 tasks whose candidates were all decided not to be labels, and 37 tasks with no candidate.", "",
           "| Pair | Problems (old tasks with labels) | Labels | Scored at Level 1 | fp | fn | infra | Old tasks pinned | Not a defect | Unverified | License |",
           "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|"]
    for r in rows:
        out.append(f"| {r['name']} (`{r['split']}`) | {r['tasks']} | {r['labels']} | {r['level1']} | {r['fp']} | {r['fn']} | "
                   f"{r['infra']} | {r['pinned']} | {r['not_defect']} | {r['unverified']} | {r['license']} |")
    out.append(f"| **Total** | {total['tasks']} | {total['labels']} | {total['level1']} | {total['fp']} | {total['fn']} | "
               f"{total['infra']} | {total['pinned']} | {total['not_defect']} | {total['unverified']} | |")
    return "\n".join(out) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    block = f"{BEGIN}\n{tables()}{END}"
    if not (a.write or a.check):
        print(tables(), end="")
        return 0
    readme = (ROOT / "README.md").read_text()
    if BEGIN not in readme or END not in readme:
        print("README.md has no stats markers")
        return 1
    head, rest = readme.split(BEGIN, 1)
    new = head + block + rest.split(END, 1)[1]
    if a.check:
        if new != readme:
            print("README.md stats are stale: run build/stats.py --write")
            return 1
        print("README.md stats are current")
        return 0
    (ROOT / "README.md").write_text(new)
    print("README.md stats written")
    return 0


if __name__ == "__main__":
    sys.exit(main())
