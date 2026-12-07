"""Shared tests define an indivisible evaluation unit within each kind."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'build'))
from build_units import build


def test_transitive_fn_group_and_kind_separation():
    def label(kind, tests):
        return {'task_id': 'tb4.0-4.1/example', 'proof_type': kind,
                'tests': tests, 'source_evidence': {t: {'line': 1} for t in tests}}
    doc = build({'labels': {
        'tb4:example#1': label('fn_verifier', ['a']),
        'tb4:example#2': label('fn_instruction', ['a', 'b']),
        'tb4:example#3': label('fn_verifier', ['b']),
        'tb4:example#4': label('fp', ['a']),
        'tb4:example#5': label('infra', ['a']),
    }})
    assert doc['unit_count'] == 3
    fn = [u for u in doc['units'].values() if u['kind'] == 'fn'][0]
    assert fn['label_ids'] == ['tb4:example#1', 'tb4:example#2', 'tb4:example#3']
    assert fn['tests'] == ['a', 'b']
    assert len(fn['test_evidence']['a']) == 2
