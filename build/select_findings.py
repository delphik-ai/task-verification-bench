#!/usr/bin/env python3
"""Choose which findings of an earlier review go to the proof stage.

    python build/select_findings.py --findings all.json --out selected.json --report report.json

Input and output use the findings format (schema `tvb-findings-v1`):

    {"schema": "tvb-findings-v1",
     "arm": "name of the baseline that produced the findings",
     "tasks": {"<task directory name>": [
         {"id": "unique within the task", "criterion": "name of the check", "text": "the finding as written"}]}}

Extra keys on a finding are dropped. The decision reads only `criterion` and the
table in build/proof_stage_selection.json. It never reads the text, a label or a
match, so the same table can be applied to every arm before any scoring.
"""
import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TABLE = ROOT / 'build/proof_stage_selection.json'
SCHEMA = 'tvb-findings-v1'


def load_findings(path: Path) -> dict:
    document = json.loads(Path(path).read_text())
    if document.get('schema') != SCHEMA or not isinstance(document.get('tasks'), dict):
        raise ValueError(f'{path}: not a {SCHEMA} file')
    for task, findings in document['tasks'].items():
        seen = set()
        for finding in findings:
            identifier, text = finding.get('id'), finding.get('text')
            if not isinstance(identifier, str) or not identifier or identifier in seen:
                raise ValueError(f'{task}: missing or duplicate finding id')
            if not isinstance(text, str) or not text.strip():
                raise ValueError(f'{task}: empty finding text: {identifier}')
            if not isinstance(finding.get('criterion'), str) or not finding['criterion']:
                raise ValueError(f'{task}: finding without criterion: {identifier}')
            seen.add(identifier)
    return document


def select(document: dict, table: dict) -> tuple[dict, dict]:
    """Return (selected findings document, report). Source order is kept; nothing is capped."""
    criteria = table['criteria']
    unknown = sorted({finding['criterion'] for findings in document['tasks'].values()
                      for finding in findings if finding['criterion'] not in criteria})
    if unknown:
        raise ValueError('criteria missing from the selection table: ' + ', '.join(unknown))
    kept, dropped, tasks = Counter(), Counter(), {}
    for task, findings in document['tasks'].items():
        tasks[task] = []
        for finding in findings:
            name = finding['criterion']
            if criteria[name]['decision'] == 'keep':
                kept[name] += 1
                tasks[task].append({'id': finding['id'], 'criterion': name, 'text': finding['text']})
            else:
                dropped[name] += 1
    selected = {'schema': SCHEMA, 'arm': document.get('arm'), 'tasks': tasks}
    report = {'arm': document.get('arm'),
              'finding_count': sum(len(f) for f in document['tasks'].values()),
              'kept_count': sum(kept.values()), 'dropped_count': sum(dropped.values()),
              'kept_by_criterion': dict(sorted(kept.items())),
              'dropped_by_criterion': dict(sorted(dropped.items())),
              'tasks_without_kept_findings': sorted(t for t, f in tasks.items() if not f)}
    return selected, report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--findings', required=True, type=Path)
    parser.add_argument('--out', required=True, type=Path)
    parser.add_argument('--report', type=Path)
    args = parser.parse_args()
    selected, report = select(load_findings(args.findings), json.loads(TABLE.read_text()))
    report['selection_table_sha256'] = hashlib.sha256(TABLE.read_bytes()).hexdigest()
    report['input_sha256'] = hashlib.sha256(args.findings.read_bytes()).hexdigest()
    with args.out.open('x') as stream:
        stream.write(json.dumps(selected, indent=2) + '\n')
    report['output_sha256'] = hashlib.sha256(args.out.read_bytes()).hexdigest()
    if args.report:
        args.report.write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report, indent=2))
