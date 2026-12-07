"""Staged tests; run against the isolated staged build before applying live."""
import json
import sys
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import Mock

import pytest

STAGED = Path(__file__).resolve().parents[1] / 'build'
LIVE = Path(__file__).resolve().parents[1] / 'build'
sys.path[:0] = [str(STAGED), str(LIVE)]
import judge_units as judge
from semantic_appeal import appeal_for, load_appeals
from semantic_evidence import atomic_json, digest, fingerprint, load_counterevidence


@pytest.fixture
def setup(tmp_path):
    problem = tmp_path / 'task'
    (problem / 'tests/v1/solution').mkdir(parents=True)
    (problem / 'tests/v1/environment').mkdir(parents=True)
    (problem / 'tests/v1/instruction.md').write_text('Write the result.')
    source = problem / 'tests/v1/solution/solve.sh'
    source.write_text('echo reference\n')
    (problem / 'solution/1/T').mkdir(parents=True)
    (problem / 'solution/1/T/solve.sh').write_text('echo result\n')
    out = tmp_path / 'trial/verifier/tvb'
    out.mkdir(parents=True)
    base = judge.semantic_source_binding(out, problem, '1', 'fn_instruction')
    manifest = tmp_path / 'appeal.json'
    atomic_json(manifest, {'schema_version': 1, 'records': [{
        'binding': base, 'issue': 'Check an ambiguity in the old instruction.',
        'sources': [{'path': 'tests/v1/solution/solve.sh', 'sha256': digest(source)}]}]})
    return problem, out, manifest


def load(setup):
    problem, out, manifest = setup
    return load_appeals(manifest, problem, [problem, out.parent.parent])


def test_appeal_is_scoped_and_answer_free(setup):
    problem, out, manifest = setup
    bundle = load(setup)
    original = judge.semantic_source_binding(out, problem, '1', 'fn_instruction')
    appealed = judge.semantic_source_binding(out, problem, '1', 'fn_instruction', appeal_for(bundle, original))
    assert original != appealed
    assert appealed['question_version'] == 'old-instruction-appeal-v1'
    doc = json.loads(manifest.read_text())
    doc['records'][0]['answer'] = True
    atomic_json(manifest, doc)
    with pytest.raises(ValueError, match='answer-free'):
        load(setup)


def test_stale_source_and_non_v1_source_rejected(setup):
    problem, out, manifest = setup
    (problem / 'tests/v1/solution/solve.sh').write_text('changed')
    with pytest.raises(ValueError, match='stale/tampered'):
        load(setup)
    doc = json.loads(manifest.read_text())
    doc['records'][0]['sources'][0]['path'] = 'tests/v2/solution/solve.sh'
    atomic_json(manifest, doc)
    with pytest.raises(ValueError, match='old-v1'):
        load(setup)


def test_positive_appeal_comes_from_model_and_old_cache_is_preserved(setup, monkeypatch):
    problem, out, _ = setup
    bundle = load(setup)
    original = judge.semantic_source_binding(out, problem, '1', 'fn_instruction')
    appealed = judge.semantic_source_binding(out, problem, '1', 'fn_instruction', appeal_for(bundle, original))
    old = out / 'semantic-content' / fingerprint(original)
    atomic_json(old / 'model-answer.json', {'answer': False, 'reason': 'old', 'evidence_paths': []})
    atomic_json(old / 'verdict.json', {'answer': False, 'reason': 'old', 'evidence_paths': [],
        'binding': original, 'provenance': {'response_sha256': digest(old / 'model-answer.json')}})
    old_bytes = (old / 'verdict.json').read_bytes()
    monkeypatch.setattr(judge, 'CODEX', 'codex-test')
    @contextmanager
    def slot():
        yield 0
    monkeypatch.setattr(judge, 'codex_slot', slot)
    calls = []
    def run(cmd, **kwargs):
        calls.append(cmd)
        atomic_json(Path(cmd[cmd.index('-o') + 1]), {'answer': True, 'reason': 'checked old v1', 'evidence_paths': []})
        return Mock(returncode=0)
    monkeypatch.setattr(judge.subprocess, 'run', run)
    result = judge.semantic_one(out, problem, '1', {}, 'fn_instruction', appeals=bundle)
    assert result['answer'] is True and result['binding'] == appealed
    assert len(calls) == 1
    assert (old / 'verdict.json').read_bytes() == old_bytes
    cached = judge.semantic_one(out, problem, '1', {}, 'fn_instruction', offline=True, appeals=bundle)
    assert cached == result and len(calls) == 1


def test_negative_counterevidence_precedes_appeal(setup, tmp_path, monkeypatch):
    problem, out, _ = setup
    bundle = load(setup)
    original = judge.semantic_source_binding(out, problem, '1', 'fn_instruction')
    note = tmp_path / 'note.txt'
    note.write_text('Locally reproduced material violation.')
    counter = tmp_path / 'counter.json'
    atomic_json(counter, {'schema_version': 1, 'records': [{
        'binding': original, 'answer': False,
        'validation': {'reviewer': 'maintainer', 'method': 'reproduction', 'rationale': 'wrong result'},
        'evidence': [{'path': 'note.txt', 'sha256': digest(note)}]}]})
    evidence = load_counterevidence(counter, [problem, out.parent.parent])
    monkeypatch.setattr(judge.subprocess, 'run', Mock(side_effect=AssertionError('model called')))
    answer = judge.semantic_one(out, problem, '1', {}, 'fn_instruction', True, evidence, bundle)
    assert answer['answer'] is False and answer['status'] == 'validated_counterexample'
