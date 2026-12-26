import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'build'))
import score_level2 as s


def put(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value))


def test_both_kinds_weigh_the_same_and_a_gap_is_named(tmp_path):
    for n, label in enumerate(['defect', 'defect', 'defect', 'not_defect']):
        put(tmp_path / f'tasks-level2/p{n}/tests/key.json', {'c1': {'claim_id': f'tb:p#{n}', 'label': label}})
        if n != 2:
            put(tmp_path / f'job/t{n}/config.json', {'task': {'path': f'tasks-level2/p{n}'}})
            put(tmp_path / f'job/t{n}/verifier/claims.json', {'c1': {'verdict_right': True, 'right': n != 1}})
    key, got = s.labels(tmp_path), s.marks(tmp_path / 'job')
    r = s.score(key, got)
    assert r['missing'] == ['tb:p#2'] and r['balanced_accuracy'] == 75.0 and r['balanced_accuracy_verdict_only'] == 100.0
    assert s.score(key, got, {'tb:p#2'})['missing'] == []


def test_the_published_scores_follow_from_the_published_marks():
    key = s.labels(ROOT)
    for path in (ROOT / 'results/level2').glob('*.json'):
        record = json.loads(path.read_text())
        rows = {i: v[0] for i, v in record['public_claims'].items() if v and v[0]}
        got = {place: {'verdict_right': rows[i]['verdict'] == label, 'right': rows[i]['correct']} for place, (i, label) in key.items() if i in rows}
        r = s.score(key, got, {i for i, _ in key.values() if i not in rows})
        assert r['answered'] == record['runs'][0]['answered'] and r['balanced_accuracy'] == record['runs'][0]['balanced_accuracy']
