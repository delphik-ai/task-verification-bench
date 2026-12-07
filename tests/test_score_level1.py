import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'build'))

import finding_source  # noqa: E402
import score_level1  # noqa: E402


def saved_answer(out, task, labels, findings, rows):
    said = score_level1.said_text(findings)
    prompt = finding_source.match_prompt(task.split('__', 1)[1], labels, said)
    import hashlib
    folder = out / 'judge' / hashlib.sha256(prompt.encode()).hexdigest()
    folder.mkdir(parents=True)
    (folder / 'model-answer.json').write_text(json.dumps({'task': task, 'labels': rows}))


def test_scope_is_the_level1_scored_labels():
    labels = score_level1.level1_labels()
    documents = [json.loads(p.read_text()) for p in sorted((ROOT / 'labels').glob('tb*.json'))]
    assert sum(len(v) for v in labels.values()) == sum(d['level1_scored_label_count'] for d in documents)
    assert all('__' in task for task in labels)


def test_label_counts_only_with_a_quote_from_the_findings(tmp_path):
    labels = score_level1.level1_labels()
    task = sorted(labels)[0]
    findings = [{'id': 'f1', 'criterion': 'review', 'text': 'The tests call ars positionally but the instruction gives no signature.'},
                {'id': 'f2', 'criterion': 'review', 'text': 'Another remark.'}]
    rows = [{'index': n + 1, 'detected': True, 'why': 'x',
             'quote': 'The tests call ars positionally but the instruction gives no signature.' if n == 0 else 'not in the findings'}
            for n in range(len(labels[task]))]
    saved_answer(tmp_path, task, labels[task], findings, rows)
    summary = score_level1.score({'run-1': {task: findings}}, tmp_path, offline=True)
    run = summary['runs']['run-1']
    assert run['complete'] and run['found'] == 1 and run['of'] == summary['labels']
    result = json.loads((tmp_path / 'run-1.json').read_text())['tasks'][task]
    first = labels[task][0]['id']
    assert result[first]['found'] and result[first]['finding_id'] == 'f1'
    assert all(not r['found'] for lid, r in result.items() if lid != first)


def test_no_findings_needs_no_judge_and_missing_answers_stay_pending(tmp_path):
    labels = score_level1.level1_labels()
    task = sorted(labels)[0]
    empty = score_level1.score({'run-1': {}}, tmp_path / 'a', offline=True)
    assert empty['runs']['run-1'] == {**empty['runs']['run-1'], 'found': 0, 'complete': True}
    pending = score_level1.score({'run-1': {task: [{'id': 'f1', 'criterion': 'c', 'text': 't'}]}}, tmp_path / 'b', offline=True)
    assert not pending['runs']['run-1']['complete'] and pending['runs']['run-1']['pending_tasks'] == 1
    assert 'median' not in pending


def test_published_records_are_read_as_runs(tmp_path):
    (tmp_path / 'tb2.0-2.1__x.json').write_text(json.dumps(
        {'runs': [{'run': 1, 'findings': [{'id': 'a', 'criterion': 'c', 'text': 't'}]}, {'run': 2, 'findings': []}]}))
    runs = score_level1.load_records(tmp_path)
    assert sorted(runs) == ['run-1', 'run-2'] and runs['run-1']['tb2.0-2.1__x'][0]['id'] == 'a'


def test_a_diagnosis_in_a_record_is_read_with_its_finding(tmp_path):
    (tmp_path / 'tb2.0-2.1__x.json').write_text(json.dumps(
        {'runs': [{'run': 1, 'findings': [{'id': 'a', 'criterion': 'c', 'text': 't', 'diagnosis': 'why it failed'}]}]}))
    assert score_level1.load_records(tmp_path)['run-1']['tb2.0-2.1__x'][0]['text'] == 't\nwhy it failed'


def test_source_check_lists_searches_without_counting_them_as_hits(tmp_path):
    import upstream_guard
    sessions = tmp_path / 'sessions'
    sessions.mkdir()
    (sessions / 'rollout-1.jsonl').write_text(json.dumps({'type': 'response_item', 'payload': {
        'type': 'function_call', 'arguments': 'curl -s "https://www.google.com/search?q=some+task+text"'}}) + '\n')
    report = upstream_guard.scan_run(tmp_path)
    assert report['hits'] == [] and report['searches'] == ['https://www.google.com/search?q=some+task+text']
