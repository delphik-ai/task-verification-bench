#!/usr/bin/env python3
"""Level 1 scorer: how many labels do a verification agent's findings state?

    python3 build/score_level1.py --findings run1.json [--findings run2.json ...] --out scores/
    python3 build/score_level1.py --records sessions/l1/<agent>/ --out scores/

Each --findings file is one run in the findings format (schema `tvb-findings-v1`,
see build/select_findings.py): for every task folder name (`<pair>__<task>`), the
findings the agent wrote. --records reads the per-task records published on the
Trace page instead (one file per task, every run inside) and scores each run.

For one run and one task, the label judge reads all findings of the task against
all Level 1 labels of the task, once. The prompt is the `TEMPLATE` of
build/finding_source.py and the judge is called the way the Level 3 label judge
is (build/label_match.py). A label counts when the judge says a finding reports
it and the sentence it quotes occurs in the findings. A task with no findings
needs no judge call and counts as nothing found.

The result is the number of labels found in each run, out of the labels Level 1
scores, with the median and range over the runs. Labels of a task that a run has
no findings for count as not found.

--offline never calls the model: a (run, task) whose answer is not saved under
--out stays pending and the run is reported as incomplete.
"""
import argparse
import contextlib
import hashlib
import json
import statistics
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import finding_source
import label_match
from semantic_evidence import atomic_json

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = 'tvb-findings-v1'
SHORT = {'tb2.0-2.1': 'tb2', 'tb3.0-4.0': 'tb3', 'tb4.0-4.1': 'tb4'}


def level1_labels() -> dict:
    """Task folder name -> the labels Level 1 scores, in label order."""
    out = {}
    for path in sorted((ROOT / 'labels').glob('tb*.json')):
        document = json.loads(path.read_text())
        for task in document['tasks']:
            labels = [{'id': label['id'], 'defect_type': label['defect_type'],
                       'description': label['description'], 'fix_summary': label.get('fix_summary') or ''}
                      for label in task['labels'] if label.get('level1') == 'scored']
            if labels:
                out[f"{document['split']}__{task['task']}"] = labels
    return out


def load_findings_file(path: Path) -> dict:
    document = json.loads(Path(path).read_text())
    if document.get('schema') != SCHEMA or not isinstance(document.get('tasks'), dict):
        raise ValueError(f'{path}: not a {SCHEMA} findings file')
    return document['tasks']


def load_records(folder: Path) -> dict:
    """Published per-task records -> {run name: {task folder name: findings}}."""
    runs = {}
    for path in sorted(Path(folder).glob('*.json')):
        record = json.loads(path.read_text())
        if 'runs' not in record:
            continue
        for run in record['runs']:
            # A record keeps the engine's diagnosis of a failed reference run beside the finding; the judge reads both.
            runs.setdefault(f"run-{run['run']}", {})[path.stem] = [
                {**f, 'text': f['text'] + ('\n' + f['diagnosis'] if f.get('diagnosis') else '')}
                for f in run.get('findings') or []]
    if not runs:
        raise ValueError(f'{folder}: no per-task records with runs')
    return runs


def said_text(findings: list[dict]) -> str:
    return '\n\n'.join(finding_source.block({'id': f['id'], 'criterion': f.get('criterion') or '', 'text': f['text']})
                       for f in findings)


def finding_of(quote: str, findings: list[dict]):
    for f in findings:
        if label_match.quote_found(quote, finding_source.block(
                {'id': f['id'], 'criterion': f.get('criterion') or '', 'text': f['text']})):
            return f['id']
    return None


def score_task(out: Path, task: str, labels: list[dict], findings: list[dict], codex, codex_slot, offline: bool):
    """Per-label result of one task in one run, or None when the answer is pending."""
    ids = [label['id'] for label in labels]
    if not findings:
        return {lid: {'found': False, 'finding_id': None, 'quote': '', 'why': 'the run has no findings for this task'}
                for lid in ids}
    said = said_text(findings)
    prompt = finding_source.match_prompt(task.split('__', 1)[1], labels, said)
    key = hashlib.sha256(prompt.encode()).hexdigest()
    target = out / 'judge' / key
    if offline and not label_match._saved(target):
        return None
    answer = finding_source.read_answer(
        label_match._ask(target, prompt, codex, codex_slot, finding_source.SCHEMA), ids, said)
    return {lid: {'found': a['detected'], 'finding_id': finding_of(a['quote'], findings) if a['detected'] else None,
                  'quote': a['quote'] if a['detected'] else '', 'claimed': a['claimed'],
                  'quote_found': a['quote_found'], 'why': a['why'], 'prompt_sha256': key}
            for lid, a in answer.items()}


def score(runs: dict, out: Path, codex=None, codex_slot=None, offline: bool = False, jobs: int = 4) -> dict:
    """runs: {run name: {task folder name: findings}}. Writes one file per run and summary.json under out."""
    labels = level1_labels()
    total = sum(len(v) for v in labels.values())
    out.mkdir(parents=True, exist_ok=True)
    work = [(name, task) for name in runs for task in labels]
    with ThreadPoolExecutor(max(1, jobs)) as pool:
        results = list(pool.map(
            lambda item: score_task(out, item[1], labels[item[1]], list(runs[item[0]].get(item[1]) or []),
                                    codex, codex_slot, offline), work))
    per_run = {name: {} for name in runs}
    for (name, task), result in zip(work, results):
        per_run[name][task] = result
    summary = {'schema': 'tvb-level1-score-v1', 'template_sha256': finding_source.template_sha256(),
               'labels': total, 'tasks': len(labels), 'runs': {}}
    for name, tasks in per_run.items():
        pending = sorted(task for task, result in tasks.items() if result is None)
        found = sorted(lid for result in tasks.values() if result for lid, r in result.items() if r['found'])
        unknown = sorted(set(runs[name]) - set(labels))
        atomic_json(out / f'{name}.json', {'run': name, 'tasks': {t: r for t, r in tasks.items() if r is not None},
                                           'pending': pending})
        summary['runs'][name] = {'found': len(found), 'of': total, 'complete': not pending, 'pending_tasks': len(pending),
                                 'tasks_with_findings': sum(1 for t in labels if runs[name].get(t)),
                                 'tasks_not_in_level1': len(unknown), 'found_labels': found}
    done = [r['found'] for r in summary['runs'].values() if r['complete']]
    if done:
        summary['median'] = statistics.median(done)
        summary['range'] = [min(done), max(done)]
    atomic_json(out / 'summary.json', summary)
    return summary


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--findings', type=Path, action='append', default=[],
                        help='A findings file (tvb-findings-v1) of one run; repeat for more runs')
    parser.add_argument('--records', type=Path,
                        help='A folder of published per-task records (sessions/l1/<agent>/); every run in them is scored')
    parser.add_argument('--out', required=True, type=Path, help='Where the judge answers and the scores are written')
    parser.add_argument('--offline', action='store_true', help='Never call the model; use only saved answers')
    parser.add_argument('--jobs', type=int, default=4, help='Tasks judged at the same time')
    parser.add_argument('--api', action='store_true', help='Ask the label judge over the OpenAI API (OPENAI_API_KEY) instead of the Codex CLI')
    args = parser.parse_args()
    if bool(args.findings) == bool(args.records):
        parser.error('give either --findings (one or more) or --records')
    if args.records:
        all_runs = load_records(args.records)
    else:
        all_runs = {f'run-{n}': load_findings_file(path) for n, path in enumerate(args.findings, 1)}
    from judge_units import CODEX, codex_slot
    result = score(all_runs, args.out, 'api' if args.api else CODEX, contextlib.nullcontext if args.api else codex_slot, offline=args.offline, jobs=args.jobs)
    print(json.dumps({k: v for k, v in result.items() if k != 'runs'}
                     | {'runs': {name: {k: v for k, v in run.items() if k != 'found_labels'}
                                 for name, run in result['runs'].items()}}, indent=2))
