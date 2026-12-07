#!/usr/bin/env python3
"""Check every function map citation against the generated pinned task trees."""
import argparse
import hashlib
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def check(table):
    scored = set()
    for file in (ROOT / 'labels').glob('tb*.json'):
        for task in json.loads(file.read_text())['tasks']:
            scored.update(x['id'] for x in task['labels'] if x['scored'])
    mapped = set(table['labels'])
    assert mapped == scored, f'map/scored mismatch: missing={scored-mapped}, extra={mapped-scored}'
    for label, entry in table['labels'].items():
        task = ROOT / 'tasks' / entry['task_id'].replace('/', '__') / 'tests'
        assert task.is_dir(), f'{label}: generated task missing'
        assert entry['fix_summary'], f'{label}: missing fix summary'
        assert len(entry['source_evidence']) == len(entry['tests']), f'{label}: missing source citation'
        for name, citation in entry['source_evidence'].items():
            path = task / citation['version'] / citation['path']
            assert path.is_file(), f'{label}: {name} cited source missing: {path}'
            assert hashlib.sha256(path.read_bytes()).hexdigest() == citation['sha256'], f'{label}: {name} source hash changed'
            lines = path.read_text(errors='replace').splitlines()
            assert lines[citation['line'] - 1].strip() == citation['text'].strip(), f'{label}: {name} source line changed'
        if 'prerequisite_evidence' in entry:
            assert entry.get('prerequisite_tests'), f'{label}: prerequisite evidence without test'
            citation = entry['prerequisite_evidence']
            path = task / citation['version'] / citation['path']
            assert path.is_file(), f'{label}: prerequisite source missing: {path}'
            assert hashlib.sha256(path.read_bytes()).hexdigest() == citation['sha256'], f'{label}: prerequisite source hash changed'
            lines = path.read_text(errors='replace').splitlines()
            assert lines[citation['line'] - 1].strip() == citation['text'].strip(), f'{label}: prerequisite source line changed'
        conditions = entry.get('test_conditions', {})
        assert set(conditions) <= set(entry['tests']), f'{label}: test condition for an unmapped test'
        for test, condition in conditions.items():
            assert condition and set(condition) <= {'causal_guards', 'success_side_unpassed_tests'}, f'{label}: unknown test condition'
        forgery = entry.get('verdict_forgery')
        if forgery is not None:
            # Reviewed one by one against the label text; never inferred at scoring time.
            assert entry['proof_type'] == 'fp', f'{label}: verdict forgery flag is for fp labels'
            assert set(forgery) == {'reviewed', 'basis'} and forgery['reviewed'] and forgery['basis'], f'{label}: unreviewed verdict forgery flag'
        for guard in entry.get('causal_guards', []) + [g for c in conditions.values() for g in c.get('causal_guards', [])]:
            assert re.fullmatch(r'[a-z0-9-]+-v[1-9][0-9]*', guard['id']), f'{label}: unversioned causal guard'
            assert set(guard) - {'required_log_text'} == {'id', 'versions', 'blocked_phases', 'blocked_failure_patterns', 'reason', 'source_evidence'}, f'{label}: unknown causal guard field'
            assert all(isinstance(text, str) and text for text in guard.get('required_log_text', [])), f'{label}: empty required log text'
            assert guard['reason'] and guard['versions'], f'{label}: incomplete causal guard'
            assert set(guard['versions']) <= {'v1', 'v2'}, f'{label}: unknown guard version'
            assert guard.get('blocked_failure_patterns') or guard.get('blocked_phases') or guard.get('required_log_text'), f'{label}: empty guard'
            assert set(guard.get('blocked_phases', [])) <= {'setup_failed', 'setup_error', 'teardown_failed', 'teardown_error'}
            for pattern in guard.get('blocked_failure_patterns', []):
                re.compile(pattern)
            citation = guard['source_evidence']
            path = task / citation['version'] / citation['path']
            assert citation['version'] in guard['versions']
            assert hashlib.sha256(path.read_bytes()).hexdigest() == citation['sha256'], f'{label}: guard source hash changed'
            assert path.read_text().splitlines()[citation['line'] - 1].strip() == citation['text'].strip(), f'{label}: guard source line changed'
        unpassed = entry.get('success_side_unpassed_tests', []) + [
            t for c in conditions.values() for t in c.get('success_side_unpassed_tests', [])]
        assert entry['proof_type'] == 'fp' or not unpassed, f'{label}: success-side condition is for fp labels'
        assert not unpassed or forgery, f'{label}: success-side condition needs the reviewed verdict forgery flag'
        assert set(unpassed) <= set(entry['tests']), f'{label}: success-side tests must be mapped tests'
        diff = entry['diff_evidence']
        assert diff, f'{label}: missing diff citation'
        for version, line_key, text_key in [('v1', 'old_line', 'old_text'), ('v2', 'new_line', 'new_text')]:
            line = diff.get(line_key)
            if line is None:
                continue
            path = task / version / diff['path']
            assert path.is_file(), f'{label}: {version} diff file missing: {path}'
            lines = path.read_text(errors='replace').splitlines()
            assert lines[line - 1][:250] == diff[text_key], f'{label}: {version} diff line changed'
    fp_tasks = {entry['task_id'] for entry in table['labels'].values() if entry['proof_type'] == 'fp'}
    for task_id, report in table.get('v1_reports', {}).items():
        # Tests an untampered old verifier reports: each must be a test
        # function defined at the cited line of the old tests.
        assert task_id in fp_tasks, f'{task_id}: v1 report list without an fp label'
        assert report.get('basis') and report.get('tests'), f'{task_id}: empty v1 report list'
        task = ROOT / 'tasks' / task_id.replace('/', '__') / 'tests'
        for name, citation in report['tests'].items():
            assert citation['version'] == 'v1', f'{task_id}: {name} must cite the old tests'
            path = task / 'v1' / citation['path']
            assert path.is_file(), f'{task_id}: {name} cited source missing'
            assert hashlib.sha256(path.read_bytes()).hexdigest() == citation['sha256'], f'{task_id}: {name} source hash changed'
            line = path.read_text(errors='replace').splitlines()[citation['line'] - 1]
            assert line.strip() == citation['text'].strip(), f'{task_id}: {name} source line changed'
            assert (re.search(r'\bdef\s+' + re.escape(name) + r'\s*\(', line) or
                    re.search(r'\btest(?:\.\w+)?\(\s*["\']' + re.escape(name) + r'["\']', line)), \
                f'{task_id}: {name} is not defined at the cited line'
    return len(mapped)


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--table', type=Path, default=ROOT/'build/label_tests.json')
    args = ap.parse_args()
    print('validated', check(json.loads(args.table.read_text())), 'scored label/test mappings')
