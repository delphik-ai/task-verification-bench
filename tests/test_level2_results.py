"""The published Level 2 table is what the per-agent records give."""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_readme_block_matches_records():
    done = subprocess.run([sys.executable, str(ROOT / 'results/build_level2.py'), '--check'], capture_output=True, text=True)
    assert done.returncode == 0, done.stdout + done.stderr


def test_check_fails_when_a_record_changes(tmp_path, monkeypatch):
    sys.path.insert(0, str(ROOT / 'results'))
    import build_level2
    units, tasks, _ = build_level2.scope()
    record = json.loads((ROOT / 'results/level2/plain_model_review.json').read_text())
    assert build_level2.totals(record, units, tasks)['units_credited'] == record['summary']['units_credited']
    run = next(r for r in record['runs'] if r['units_credited'])
    run['units_credited'] = []
    try:
        build_level2.totals(record, units, tasks)
    except build_level2.Stop:
        return
    raise AssertionError('a run whose proofs and credited units disagree was accepted')
