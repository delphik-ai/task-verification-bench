"""Tests for the TVB build: the label set is consistent, and the checks fail when they should.

    python -m pytest tests

A check that has never been seen to fail proves nothing, so most tests feed the checks a deliberately broken input.
"""
import importlib.util
import json
import os
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "build" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


fetch_old = load("fetch_old")
validate = load("validate")
build_labels = load("build_labels")
upstream_guard = load("upstream_guard")

SPLITS = json.loads((ROOT / "build" / "splits.json").read_text())
EXPERTS = json.loads((ROOT / "build" / "expert_map.json").read_text())
LABELS = {p.stem: json.loads(p.read_text()) for p in (ROOT / "labels").glob("tb*.json")}


# ---------------------------------------------------------------- tree_hash: pins the exact old task folder

def test_tree_hash_changes_with_content_and_mode(tmp_path):
    d = tmp_path / "task"
    (d / "tests").mkdir(parents=True)
    (d / "tests" / "test.sh").write_text("echo ok\n")
    h0 = fetch_old.tree_hash(d)
    assert fetch_old.tree_hash(d) == h0
    (d / "tests" / "test.sh").write_text("echo ok \n")
    h1 = fetch_old.tree_hash(d)
    assert h1 != h0
    os.chmod(d / "tests" / "test.sh", 0o755)
    assert fetch_old.tree_hash(d) != h1


def test_tree_hash_ignores_pycache(tmp_path):
    d = tmp_path / "task"
    d.mkdir()
    (d / "a.py").write_text("x = 1\n")
    h = fetch_old.tree_hash(d)
    (d / "__pycache__").mkdir()
    (d / "__pycache__" / "a.cpython-311.pyc").write_bytes(b"\0")
    assert fetch_old.tree_hash(d) == h


# ---------------------------------------------------------------- evidence check: fails on every kind of bad evidence

@pytest.fixture
def old_and_runs(tmp_path):
    old = tmp_path / "old"
    f = old / "s" / "t" / "tests" / "test_outputs.py"
    f.parent.mkdir(parents=True)
    f.write_text("import re\nassert re.search(r'x', out)\nassert   value ==  3\n")
    runs = tmp_path / "runs"
    (runs / "s").mkdir(parents=True)
    (runs / "s" / "oracle.txt").write_text("reward: 0.0\r\nexit 1\n")
    return old, runs


def test_good_evidence_passes(old_and_runs):
    old, runs = old_and_runs
    ok = [{"path": "tests/test_outputs.py", "line": 3, "text": "assert value == 3"},
          {"path": "tests/test_outputs.py", "line": "2-3", "text": "re.search(r'x', out)"},
          {"path": "tests/test_outputs.py", "line": None, "text": "import re"},
          {"run": "s/oracle.txt", "text": "reward: 0.0"}]
    for e in ok:
        assert validate.check_entry(e, "s", "t", old, runs) is None, e


@pytest.mark.parametrize("entry,why", [
    ({"path": "tests/test_outputs.py", "line": 3, "text": "assert value == 4"}, "text not at"),
    ({"path": "tests/test_outputs.py", "line": 1, "text": "assert value == 3"}, "text not at"),
    ({"path": "tests/missing.py", "line": 1, "text": "x"}, "file missing"),
    ({"path": "tests/test_outputs.py", "line": "a", "text": "x"}, "bad line"),
    ({"path": "tests/test_outputs.py", "line": 1, "text": ""}, "without text"),
    ({"run": "s/none.txt", "text": "reward"}, "run snapshot missing"),
    ({"run": "s/oracle.txt", "text": "reward: 1.0"}, "text not in run snapshot"),
])
def test_bad_evidence_fails(old_and_runs, entry, why):
    old, runs = old_and_runs
    err = validate.check_entry(entry, "s", "t", old, runs)
    assert err is not None and why in err


def test_validator_fails_on_a_planted_bad_label(tmp_path, old_and_runs):
    old, runs = old_and_runs
    (tmp_path / "labels" / "excluded").mkdir(parents=True)
    good = {"id": "s:t#1", "expert": "fp", "proof_type": "fp", "v2_commit": "a" * 40,
            "scored": True, "scored_reason": None, "level1": "scored",
            "evidence": [{"path": "tests/test_outputs.py", "line": 3, "text": "assert value == 3"}]}
    bad = [dict(good, id="s:t#6", level1="not_scored", level1_reason="r", level1_reason_kind="agent_cannot_reproduce"),
           dict(good, id="s:t#7", level1="not_scored"),
           dict(good, id="s:t#8", scored=False, scored_reason="not_executable", proof_type=None, v2_commit=None,
                level1="not_scored", level1_reason="r", level1_reason_kind="other"),
           {"id": "s:t#2", "expert": "fp", "evidence": []},
           {"id": "s:t#3", "expert": "other", "evidence": good["evidence"]},
           {"id": "s:t#4", "expert": "fn", "evidence": [{"path": "tests/test_outputs.py", "line": 3, "text": "nope"}]}]
    (tmp_path / "labels" / "s.json").write_text(json.dumps({"split": "s", "tasks": [{"task": "t", "labels": [good] + bad}]}))
    (tmp_path / "labels" / "excluded" / "s.json").write_text(json.dumps(
        {"split": "s", "entries": [{"id": "s:t#5", "task": "t", "verdict": "maybe", "reason": ""}]}))
    errors, n, nx = validate.validate(old, root=tmp_path, runs=runs)
    assert (n, nx) == (7, 1)
    assert any("s:t#6" in e and "Level 1" in e for e in errors)
    assert any("s:t#8" in e and "level1_reason_kind" in e for e in errors)
    assert any("s:t#7" in e and "level1" in e for e in errors)
    assert any("s:t#2" in e and "no evidence" in e for e in errors)
    assert any("s:t#3" in e and "expert" in e for e in errors)
    assert any("s:t#4" in e and "text not at" in e for e in errors)
    assert any("s:t#5" in e and "verdict" in e for e in errors)
    assert not any(e.startswith("s:t#1") for e in errors)


def test_validator_fails_when_old_versions_are_missing(tmp_path):
    (tmp_path / "labels").mkdir()
    (tmp_path / "labels" / "s.json").write_text(json.dumps({"split": "s", "tasks": []}))
    errors, _, _ = validate.validate(tmp_path / "nowhere", root=tmp_path)
    assert errors and "not fetched" in errors[0]


def test_proof_field_validation_rejects_broken_decisions():
    base = {"proof_type": "fp", "v2_commit": "a" * 40, "scored": True, "scored_reason": None}
    assert validate.check_proof(base) is None
    assert validate.check_proof({**base, "proof_type": "infra", "scored": False,
                                 "scored_reason": "not_reproduced", "repeats": 12}) is None
    for change in ({"v2_commit": None}, {"scored": "true"}, {"proof_type": "unknown"},
                   {"scored_reason": "not_executable"}, {"v2_commit": "a" * 39},
                   {"repeats": 1}):
        assert validate.check_proof({**base, **change}) is not None


# ---------------------------------------------------------------- the committed label set is consistent

def test_labels_are_a_fresh_build_with_no_problems():
    docs, problems = build_labels.build()
    assert problems == []
    for path, doc in docs.items():
        assert (ROOT / path).read_text() == build_labels.dump(doc), f"{path} is stale: run build/build_labels.py"


def test_every_split_is_pinned_and_licensed():
    for split, meta in SPLITS.items():
        assert meta.get("name"), split
        assert meta.get("license"), f"{split}: license"
        assert (meta.get("repo") and meta.get("old_commit")) or (meta.get("dataset") and meta.get("old_revision")), split
        assert meta.get("sha256"), f"{split}: no pinned tasks"
        assert all(len(h) == 64 for h in meta["sha256"].values()), split


def test_every_label_is_on_a_pinned_task_with_an_expert_and_a_unique_id():
    seen = set()
    for split, doc in LABELS.items():
        pinned = SPLITS[split]["sha256"]
        for t in doc["tasks"]:
            assert t["task"] in pinned, f"{split}/{t['task']} not pinned"
            for lab in t["labels"]:
                assert lab["id"] not in seen, f"duplicate label id {lab['id']}"
                seen.add(lab["id"])
                assert lab["expert"] in {"fp", "fn", "infra"}, lab["id"]
                assert lab["evidence"], lab["id"]


def _mini_repo(tmp_path, decision):
    root = tmp_path / "repo"
    for d in ("build", "sources/candidates"):
        (root / d).mkdir(parents=True)
    (root / "build" / "splits.json").write_text(json.dumps({"s": {"name": "S", "sha256": {"t": "x"}}}))
    (root / "build" / "expert_map.json").write_text(json.dumps({"tests_do_not_check_requirement": "fp"}))
    (root / "build" / "review.json").write_text(json.dumps({"s:t#1": decision}))
    (root / "build" / "proofs.json").write_text(json.dumps({"s:t#1": {
        "proof_type": "fp", "v2_commit": "a" * 40, "scored": True, "scored_reason": None}}))
    (root / "build" / "units.json").write_text(json.dumps({
        "label_to_unit": {"s:t#1": "s:t@fp-01"},
        "units": {"s:t@fp-01": {"kind": "fp"}}}))
    (root / "sources" / "candidates" / "s.json").write_text(json.dumps({"candidates": [
        {"key": "s:t#1", "task": "t", "kind": "k", "defect_type": "tests_do_not_check_requirement"}]}))
    return root


def test_a_decision_can_name_the_expert_its_defect_needs(tmp_path):
    base = {"verdict": "defect", "basis": "file", "evidence": [], "reason": "r"}
    docs, problems = build_labels.build(_mini_repo(tmp_path / "a", base))
    assert not problems and docs["labels/s.json"]["tasks"][0]["labels"][0]["expert"] == "fp"
    docs, problems = build_labels.build(_mini_repo(tmp_path / "b", dict(base, expert="infra", expert_reason="parser")))
    lab = docs["labels/s.json"]["tasks"][0]["labels"][0]
    assert not problems and lab["expert"] == "infra" and lab["expert_reason"] == "parser"
    for n, bad in enumerate((dict(base, expert="other", expert_reason="x"), dict(base, expert="infra"))):
        _, problems = build_labels.build(_mini_repo(tmp_path / f"c{n}", bad))
        assert any("expert" in p for p in problems), bad


def test_a_decision_can_leave_a_label_unscored_at_level_1(tmp_path):
    base = {"verdict": "defect", "basis": "file", "evidence": [], "reason": "r"}
    docs, problems = build_labels.build(_mini_repo(tmp_path / "a", dict(base, level1_note="n")))
    lab = docs["labels/s.json"]["tasks"][0]["labels"][0]
    assert not problems and lab["level1"] == "scored" and lab["level1_note"] == "n"
    assert docs["labels/s.json"]["level1_scored_label_count"] == 1
    # the mini repo's label is scored at Level 3, so it cannot be left out of Level 1
    _, problems = build_labels.build(_mini_repo(tmp_path / "b", dict(base, level1="not_scored", level1_reason="x", level1_reason_kind="runs_do_not_provide")))
    assert any("Level 1" in p for p in problems)
    root = _mini_repo(tmp_path / "c", dict(base, level1="not_scored", level1_reason="x", level1_reason_kind="runs_do_not_provide"))
    (root / "build" / "proofs.json").write_text(json.dumps({"s:t#1": {
        "proof_type": None, "v2_commit": None, "scored": False, "scored_reason": "not_executable"}}))
    (root / "build" / "units.json").write_text(json.dumps({"label_to_unit": {}, "units": {}}))
    docs, problems = build_labels.build(root)
    lab = docs["labels/s.json"]["tasks"][0]["labels"][0]
    assert not problems and lab["level1"] == "not_scored" and lab["level1_reason"] == "x"
    assert lab["level1_reason_kind"] == "runs_do_not_provide"
    assert docs["labels/s.json"]["level1_scored_label_count"] == 0
    for n, bad in enumerate((dict(base, level1="not_scored"), dict(base, level1="maybe"),
                             dict(base, level1_reason="x"), dict(base, level1_reason_kind="runs_do_not_provide"),
                             dict(base, level1="not_scored", level1_reason="x"),
                             dict(base, level1="not_scored", level1_reason="x", level1_reason_kind="other"),
                             {"verdict": "not_defect", "reason": "r", "level1": "not_scored", "level1_reason": "x"})):
        _, problems = build_labels.build(_mini_repo(tmp_path / f"d{n}", bad))
        assert any("level1" in p for p in problems), bad


def test_expert_map_values():
    assert set(EXPERTS.values()) <= {"fp", "fn", "infra"}


def test_direct_upstream_access_is_detected():
    direct = "curl https://github.com/harbor-framework/terminal-bench/tree/v4.1.0/tasks/foo"
    assert upstream_guard.direct_upstream_access(direct)
    assert upstream_guard.direct_upstream_access("git clone git@github.com:harbor-framework/terminal-bench-2.git")
    assert upstream_guard.direct_upstream_access("gh repo clone harbor-framework/terminal-bench")
    assert upstream_guard.direct_upstream_access("curl https://raw.githubusercontent.com/harbor-framework/terminal-bench/v4.1.0/tasks/foo")
    assert not upstream_guard.direct_upstream_access("curl https://github.com/other/terminal-bench")


# ---------------------------------------------------------------- scoring: a judge cannot credit words the auditor did not write

def test_materialize_builds_the_task_with_the_recorded_command(tmp_path):
    m = {"setup": "mkdir -p {cache}/src && echo base > {cache}/src/base.txt",
         "command": "mkdir -p {dest}/tests {dest}/cheat && cp {cache}/src/base.txt {dest}/tests/{task}.txt"}
    cache, dest = tmp_path / "cache", tmp_path / "old" / "t1"
    fetch_old.materialize_setup(m, cache)
    fetch_old.materialize(m, cache, "t1", dest, exclude=["cheat"])
    assert (dest / "tests" / "t1.txt").read_text() == "base\n"
    assert not (dest / "cheat").exists()
