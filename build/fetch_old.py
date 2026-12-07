#!/usr/bin/env python3
"""Materialize the audited old version of every task in build/splits.json and check it against the recorded hash.

    python build/fetch_old.py --out DIR              clone the upstream repositories (blobless) under DIR/src and
                                                     export each task to DIR/old/<split>/<task>
    python build/fetch_old.py --out DIR --from P     use existing task copies instead: P/<anything>/<task> is linked to
                                                     DIR/old/<split>/<task> when its hash matches

Every task folder is checked with tree_hash() against splits.json; a mismatch stops the script. validate.py reads
DIR/old (or $TVB_OLD_DIR). A split may list top-level entries to drop after export ("exclude", e.g. Terminal-Bench 3's
cheat/ folders, which hold the maintainers' reward-hacking examples and are not part of the audited task); the
recorded hashes are of the task without them. A pair that is not Harbor-native has a "materialize" record (see
materialize_setup) instead of path_in_repo: its old tasks are built as Harbor task folders by the recorded commands.
A pair whose task folders do not follow one path pattern (Terminal-Bench Science nests them by domain and field) lists
each folder in "task_paths" {task: path in the repository}.

    python build/fetch_old.py --out DIR --split SPLIT   only these splits (repeatable)
"""
import argparse
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SPLITS = json.loads((HERE / "splits.json").read_text())
FIXED = json.loads((HERE / "fixed.json").read_text())


def tree_hash(d: Path) -> str:
    """sha256 over sorted lines '<mode> <sha256(file)|symlink target> <relpath>' (mode x = executable).
    __pycache__ folders are skipped: an upstream export has none, but a copy whose tests were imported gets them."""
    lines = []
    for p in sorted(d.rglob("*"), key=lambda x: x.relative_to(d).as_posix()):
        rel = p.relative_to(d).as_posix()
        if "__pycache__" in p.relative_to(d).parts:
            continue
        if p.is_symlink():
            lines.append(f"link {os.readlink(p)} {rel}")
        elif p.is_file():
            h = hashlib.sha256(p.read_bytes()).hexdigest()
            lines.append(f"{'x' if os.access(p, os.X_OK) else '-'} {h} {rel}")
    return hashlib.sha256(("\n".join(lines) + "\n").encode()).hexdigest()


def clone(out: Path, repo: str) -> Path:
    d = out / "src" / repo.rstrip("/").split("/")[-1].removesuffix(".git")
    if not d.exists():
        subprocess.run(["git", "clone", "-q", "--filter=blob:none", "--no-checkout", repo, str(d)], check=True)
    return d


def export(src: Path, commit: str, path: str, dest: Path, exclude=()) -> None:
    data = subprocess.run(["git", "archive", "--format=tar", f"{commit}:{path}"], cwd=src, check=True,
                          capture_output=True).stdout
    dest.mkdir(parents=True)
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        tar.extractall(dest, filter="tar")
    for name in exclude:
        p = dest / name
        if p.is_dir() and not p.is_symlink():
            shutil.rmtree(p)
        elif p.exists() or p.is_symlink():
            p.unlink()


def _run(cmd: str, **fmt) -> None:
    # run from the repository root: recorded commands call build/materialize/<script>.py by relative path
    subprocess.run(cmd.format(**{k: str(v) for k, v in fmt.items()}), shell=True, check=True, cwd=HERE.parent)


def materialize_setup(m: dict, cache: Path) -> None:
    """A pair that is not Harbor-native records how its old tasks are built as Harbor task folders:
    {"setup": "<shell, run once; may use {cache}>", "command": "<shell per task; must create {dest}; may use {task},
    {cache}>", "tools": {name: version}, "source": "<dataset or repository and revision>"}. Both commands may fetch only
    pinned public sources; the recorded hashes make any drift fail."""
    cache.mkdir(parents=True, exist_ok=True)
    if m.get("setup"):
        _run(m["setup"], cache=cache.resolve())


def materialize(m: dict, cache: Path, task: str, dest: Path, exclude=()) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    _run(m["command"], cache=cache.resolve(), task=task, dest=dest.resolve())
    for name in exclude:
        q = dest / name
        if q.is_dir() and not q.is_symlink():
            shutil.rmtree(q)
        elif q.exists() or q.is_symlink():
            q.unlink()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--from", dest="local", type=Path, help="existing task copies to link instead of cloning")
    ap.add_argument("--split", action="append", help="only these splits (repeatable)")
    ap.add_argument("--with-fixed", action="store_true", help="also export scored fixed tasks to DIR/fixed")
    ap.add_argument("--only-fixed", action="store_true", help="export only scored fixed tasks to DIR/fixed")
    a = ap.parse_args()
    local = {}
    if a.local:
        for p in a.local.glob("*/*"):
            if (p / "task.toml").exists():
                local.setdefault(p.name, []).append(p)
    bad = 0
    for split, s in ({} if a.only_fixed else SPLITS).items():
        if a.split and split not in a.split:
            continue
        if "materialize" in s:
            setup_done = False
        for task, want in sorted(s["sha256"].items()):
            dest = a.out / "old" / split / task
            if not dest.exists():
                if a.local:
                    hit = next((p for p in local.get(task, []) if tree_hash(p) == want), None)
                    if hit is None:
                        print(f"{split}/{task}: no local copy with the recorded hash")
                        bad += 1
                        continue
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.symlink_to(hit.resolve())
                elif "materialize" in s:
                    if not setup_done:
                        materialize_setup(s["materialize"], a.out / "src" / split)
                        setup_done = True
                    materialize(s["materialize"], a.out / "src" / split, task, dest, s.get("exclude", ()))
                else:
                    path = s.get("task_paths", {}).get(task) or s["path_in_repo"].replace("<task>", task)
                    export(clone(a.out, s["repo"]), s["old_commit"], path, dest, s.get("exclude", ()))
            got = tree_hash(dest.resolve())
            if got != want:
                print(f"{split}/{task}: hash {got[:12]} != recorded {want[:12]}")
                bad += 1
    if a.with_fixed or a.only_fixed:
        for key, pin in FIXED.items():
            split, task = key.split("/", 1)
            if a.split and split not in a.split:
                continue
            dest = a.out / "fixed" / split / task
            if not dest.exists():
                export(clone(a.out, pin["repo"]), pin["commit"], pin["path"], dest,
                       pin.get("exclude", ()))
            got = tree_hash(dest.resolve())
            if got != pin["sha256"]:
                print(f"{key}: fixed hash {got[:12]} != recorded {pin['sha256'][:12]}")
                bad += 1
    print("versions ready" if not bad else f"{bad} task folders missing or changed")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
