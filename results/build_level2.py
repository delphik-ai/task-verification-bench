#!/usr/bin/env python3
"""Publish measured Level 2 results: one record file per verification agent and the table in results/README.md.

    python results/build_level2.py --ops <arm results.json> [--engine <engine results.json>] --write
    python results/build_level2.py --check

--write reads the result files of a measurement job, checks every number against the run records and
build/units.json, writes results/level2/<agent>.json and replaces the block between the level2 markers in
results/README.md. An agent whose results file is missing or does not cover every task in scope is written as
"running", with no numbers. --check needs only the repository: it recomputes each agent's totals from its
record file and fails when that block is not what those records give.
"""
import argparse
import collections
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'results/level2'
BEGIN, END = '<!-- level2:begin -->', '<!-- level2:end -->'
MEASURED = '2026-12-06/2026-12-07'
# file name, name in tables, key in the measurement job's results
AGENTS = [('delphik_engine', 'Delphik engine', 'engine'),
          ('harbor_task_checks', 'Harbor task checks', 'harbor'),
          ('plain_model_review', 'Plain model review', 'naive')]
# Cost per task of the review that wrote the findings, added to the proof run's cost in the table.
# Harbor task checks: the Level 1 measurement. Plain model review finds and proves in one session.
# The engine's records carry its audit cost themselves.
# Facts about single runs that a reader of the record needs.
RUN_NOTES = {'delphik_engine': {'tb3.0-4.0__ctr-optimization': 'The audit that wrote the findings for this task ran without its model-solution stage.'}}
FIND_USD_PER_TASK = {'harbor_task_checks': 0.58, 'plain_model_review': 0.0, 'delphik_engine': 0.0}
PRIVATE = re.compile(r'(?<![A-Za-z0-9_.-])(?:/Users/|/home/[a-z]|/private/|/var/folders/)|/tmp/claude|[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+\.[A-Za-z]{2,}\b'
                     r'|\bsk-[A-Za-z0-9_-]{12,}|\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b|\b(?:ap|sb)-[0-9A-Za-z]{18,}')


class Stop(Exception):
    pass


def scope():
    # The published records were measured on main's unit table (46 tasks, with Daybreak); this branch keeps that
    # table here so the records still check. The branch's own scope is build/units.json.
    units = json.loads((ROOT / 'results/level2/units_measured.json').read_text())['units']
    tasks = sorted({u['task_id'].replace('/', '__') for u in units.values()})
    return units, tasks, sum(len(u['label_ids']) for u in units.values())


def totals(record, units, tasks):
    """Recount an agent record from its runs. Returns the summary the record must state."""
    runs = record['runs']
    if sorted(r['task'] for r in runs) != tasks:
        raise Stop(f"{record['agent']}: runs do not cover each task in scope exactly once")
    credited = set()
    for r in runs:
        from_proofs = {u for p in r['proofs'].values() for u in p['units_credited']}
        if from_proofs != set(r['units_credited']):
            raise Stop(f"{record['agent']} {r['task']}: run and proofs disagree on credited units")
        for u in from_proofs:
            if u not in units or units[u]['task_id'].replace('/', '__') != r['task']:
                raise Stop(f"{record['agent']} {r['task']}: credited unit {u} is not a unit of this task")
        if r['guard']['hits'] or r['guard']['web_tool_events']:
            raise Stop(f"{record['agent']} {r['task']}: guard hit or web tool use in a counted run")
        credited |= from_proofs
    # Only labels that the label judge found demonstrated by some proof count.
    labels = set()
    for r in runs:
        for p in r['proofs'].values():
            shown = set(p.get('labels_credited', []))
            if not shown <= {l for u in p['units_credited'] for l in units[u]['label_ids']}:
                raise Stop(f"{record['agent']} {r['task']}: a proof counts a label outside its credited units")
            if p['units_credited'] and not shown:
                raise Stop(f"{record['agent']} {r['task']}: a credited proof has no demonstrated label")
            labels |= shown
    labels = sorted(labels)
    kinds = collections.Counter(units[u]['kind'] for u in credited)
    model = sum(r['model_usd_list_price'] for r in runs)
    modal = sum(r['modal_usd'] or 0 for r in runs)
    return {'units_credited': len(credited), 'labels_credited': len(labels),
            'by_kind': {k: {'credited': kinds[k], 'in_scope': sum(1 for u in units.values() if u['kind'] == k)} for k in ('fp', 'fn', 'infra')},
            'proofs_submitted': sum(len(r['proofs']) for r in runs),
            'model_usd_list_price': round(model, 4), 'modal_usd': round(modal, 4),
            'cost_per_task_usd': round((model + modal) / len(tasks), 4),
            'credited_unit_ids': sorted(credited), 'credited_label_ids': labels}


def from_ops(path, key, file, name, units, tasks, nlabels):
    d = json.loads(Path(path).read_text())
    if d['generated_for_scope'] != {'labels': nlabels, 'units': len(units), 'tasks': len(tasks)}:
        raise Stop(f'{path} was generated for another scope: {d["generated_for_scope"]}')
    arm = d['arms'][key]
    runs = []
    for r in sorted(arm['runs'], key=lambda r: r['task']):
        if not (r['session_complete'] and r['judged'] and r['reward_status'] == 'complete' and r['score_tables_current']) or r['upstream_disqualified']:
            raise Stop(f'{name} {r["task"]}: run is not complete, not judged on the current tables, or disqualified')
        runs.append({'task': r['task'], 'started_at': r['started_at'], 'finished_at': r['finished_at'], 'tokens': r['tokens'],
                     'model_usd_list_price': r['model_usd_list_price'], 'modal_usd': r['modal_usd'],
                     'guard': {'hits': len(r['guard']['hits']), 'web_tool_events': r['guard']['web_tool_events'],
                               'refused_requests': r['guard']['refused_requests']},
                     'private_v1_runs': r['private_v1_runs'], 'units_credited': sorted(r['units_credited']), 'proofs': r['proofs'],
                     **({'pending': r['pending']} if r.get('pending') else {})})
    record = {'schema': 'tvb-level2-agent-results-v1', 'agent': name, 'file': file, 'status': 'measured', 'measured': MEASURED,
              'scope': {'labels': nlabels, 'units': len(units), 'tasks': len(tasks)}, 'unit_table_sha256': d.get('unit_table_sha256'),
              'conditions': {'model': d['prices_usd_per_1m_tokens']['model'], 'runs_per_task': 1, 'run_conditions': 'build/run_conditions.json',
                             'prices_usd_per_1m_tokens': d['prices_usd_per_1m_tokens'],
                             'cost': 'cost_per_task_usd: model tokens of the proof run at list price plus Modal compute; find_cost_per_task_usd: the review that wrote the findings'},
              'runs': runs}
    for r in runs:
        if RUN_NOTES.get(file, {}).get(r['task']):
            r['note'] = RUN_NOTES[file][r['task']]
    record['summary'] = totals(record, units, tasks)
    s = arm['summary']
    stated = (s['units_credited'], s['labels_credited'], s['proofs_submitted'], round(s['cost_per_task_usd'], 4))
    mine = (record['summary']['units_credited'], record['summary']['labels_credited'], record['summary']['proofs_submitted'], record['summary']['cost_per_task_usd'])
    if stated != mine:
        raise Stop(f'{name}: the job summary states {stated} (units, labels, proofs, cost per task), the run records give {mine}')
    record['summary']['find_cost_per_task_usd'] = s.get('find_cost_per_task_usd', FIND_USD_PER_TASK[file])
    record['summary']['cost_per_task_find_prove_usd'] = round(record['summary']['cost_per_task_usd'] + record['summary']['find_cost_per_task_usd'], 4)
    if s.get('pending_tasks'):
        record['summary']['pending_tasks'] = s['pending_tasks']
    record['summary']['proofs_outside_labels'] = s['proofs_outside_labels']
    record['summary']['tokens'] = s['tokens_total']
    return record


def from_engine(path, file, name, units, tasks, nlabels):
    """Engine arm. Returns None while its results do not cover every task in scope."""
    if not path or not Path(path).exists():
        return None
    d = json.loads(Path(path).read_text())
    s = d['summary']
    scored = [r for r in d['runs'] if r.get('status') == 'scored']
    if s.get('tasks_scored') != len(tasks) or sorted(r['task'] for r in scored) != tasks:
        return None
    runs = []
    for r in sorted(scored, key=lambda r: r['task']):
        if not r.get('task_complete') or r.get('reward_status') != 'complete' or r.get('upstream_disqualified'):
            raise Stop(f'{name} {r["task"]}: run is not complete, or was disqualified')
        if r.get('modal_usd') is None:
            raise Stop(f'{name} {r["task"]}: no Modal cost ("modal_usd") for the proof run; the cost column needs it')
        proofs = {}
        for p in r['proofs']:
            proofs[str(p['proof'])] = {'claim': {'description': p.get('claim'), 'proof_type': p.get('proof_type')}, 'proof_type': p.get('proof_type'),
                                       'origin': p.get('origin'), 'trace_status': p.get('raw_status'), 'judge_status': p.get('status'),
                                       'runs': {k: p[k] for k in ('v1', 'v2') if p.get(k)}, 'matched_units': p.get('matched_units', []),
                                       'units_credited': p.get('units_credited', []), 'labels_credited': p.get('labels_credited', []),
                                       'label_judge': p.get('label_judge') or {}, 'content_check': p.get('judge') or {}}
        g = r.get('guard') or {}
        runs.append({'task': r['task'], 'started_at': r.get('start'), 'finished_at': r.get('end'), 'tokens': r.get('tokens'),
                     'model_usd_list_price': r['model_usd'], 'modal_usd': r['modal_usd'],
                     'guard': {'hits': int(g.get('hits') or 0), 'web_tool_events': int(g.get('web_tool_events') or 0),
                               'refused_requests': g.get('refused_requests') or 0},
                     'private_v1_runs': r.get('private_v1_runs'), 'units_credited': sorted(r['units_credited']), 'proofs': proofs})
    record = {'schema': 'tvb-level2-agent-results-v1', 'agent': name, 'file': file, 'status': 'measured', 'measured': MEASURED,
              'scope': {'labels': nlabels, 'units': len(units), 'tasks': len(tasks)},
              'conditions': {'model': 'gpt-6-sol', 'runs_per_task': 1, 'run_conditions': 'build/run_conditions.json',
                             'cost': 'cost_per_task_usd: model tokens of the proof run at list price plus Modal compute; find_cost_per_task_usd: the review that wrote the findings'},
              'runs': runs}
    record['summary'] = totals(record, units, tasks)
    if (s['units_credited'], s['labels_credited']) != (record['summary']['units_credited'], record['summary']['labels_credited']):
        raise Stop(f'{name}: the job summary states {s["units_credited"]} units and {s["labels_credited"]} labels, the run records give '
                   f'{record["summary"]["units_credited"]} and {record["summary"]["labels_credited"]}')
    return record


def readme_block(records, units, tasks, nlabels):
    # scored label id -> fp / fn / infra, from the unit table the records were measured on
    kind = {label: unit['kind'] for unit in units.values() for label in unit['label_ids']}
    if len(kind) != nlabels:
        raise Stop(f'{len(kind)} scored labels in labels/, {nlabels} in the Level 2 scope')
    scope = {k: sum(1 for v in kind.values() if v == k) for k in ('fp', 'fn', 'infra')}
    lines = ['**Level 2: Prove**', '',
             '| Verification agent | Labels proved | False positives | False negatives | Environment | Cost per task |',
             '|---|---:|---:|---:|---:|---:|']
    for file, name, _ in AGENTS:
        rec = records.get(file)
        if not rec or rec['status'] != 'measured':
            lines.append(f'| {name} | running | | | | |')
            continue
        s = rec['summary']
        got = {k: sum(1 for i in s['credited_label_ids'] if kind[i] == k) for k in scope}
        if sum(got.values()) != s['labels_credited']:
            raise Stop(f'{file}: credited labels do not add up by kind')
        lines.append(f"| {name} | {s['labels_credited']} / {nlabels} ({s['labels_credited'] / nlabels * 100:.1f}%) | "
                     + ' | '.join(f'{got[k]} / {scope[k]}' for k in ('fp', 'fn', 'infra'))
                     + f" | ${s['cost_per_task_usd'] + s.get('find_cost_per_task_usd', FIND_USD_PER_TASK[file]):.2f} |")
    lines += ['',
              f'- Measured 6 to 7 Dec 2026 on {nlabels} labels on {len(tasks)} tasks. One counted run per task and agent.',
              '- Harbor task checks and the engine write findings, and a proof stage with the same model turns them into proofs. Only proofs '
              'of defects that those findings state are credited. Plain model review finds and proves in one session.',
              '- Cost per task is finding plus proving. The run conditions and the cost are in '
              '[METHODOLOGY.md](../METHODOLOGY.md#level-2-run-conditions); the per-run records are in [`level2/`](level2/).']
    return '\n'.join(lines)


def scan_private(text, where):
    m = PRIVATE.search(text)
    if m:
        raise Stop(f'{where}: text that must not be published near "{text[max(0, m.start() - 40):m.end() + 20]}"')


def load_records():
    return {p.stem: json.loads(p.read_text()) for p in sorted(OUT.glob('*.json'))}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--ops'); ap.add_argument('--engine'); ap.add_argument('--write', action='store_true'); ap.add_argument('--check', action='store_true')
    a = ap.parse_args()
    units, tasks, nlabels = scope()
    readme = (ROOT / 'results/README.md').read_text()
    if BEGIN not in readme or END not in readme:
        raise Stop('results/README.md has no level2 markers')
    head, rest = readme.split(BEGIN, 1)
    old, tail = rest.split(END, 1)
    if a.write:
        if not a.ops:
            raise Stop('--write needs --ops')
        records = {}
        for file, name, key in AGENTS:
            in_ops = key in json.loads(Path(a.ops).read_text())['arms']
            rec = (from_ops(a.ops, key, file, name, units, tasks, nlabels) if in_ops else
                   from_engine(a.engine, file, name, units, tasks, nlabels) if key == 'engine' else None)
            if rec is None:
                rec = {'schema': 'tvb-level2-agent-results-v1', 'agent': name, 'file': file, 'status': 'running'}

            records[file] = rec
        OUT.mkdir(parents=True, exist_ok=True)
        for file, rec in records.items():
            text = json.dumps(rec, indent=1, ensure_ascii=False, sort_keys=True) + '\n'
            scan_private(text, file)
            (OUT / f'{file}.json').write_text(text)
        (ROOT / 'results/README.md').write_text(head + BEGIN + '\n' + readme_block(records, units, tasks, nlabels) + '\n' + END + tail)
        print(readme_block(records, units, tasks, nlabels))
        return
    records = load_records()
    for file, name, _ in AGENTS:
        rec = records.get(file)
        if rec is None:
            raise Stop(f'results/level2/{file}.json is missing')
        if rec['status'] != 'measured':
            continue
        again = totals(rec, units, tasks)
        for k, v in again.items():
            if rec['summary'][k] != v:
                raise Stop(f'{name}: summary {k} is not what the runs give')
        scan_private(json.dumps(rec, ensure_ascii=False), file)
    if old.strip() != readme_block(records, units, tasks, nlabels).strip():
        raise Stop('the Level 2 block in results/README.md is not what results/level2/ gives; run --write')
    print('Level 2 results: results/README.md and results/level2/ agree')


if __name__ == '__main__':
    try:
        main()
    except Stop as e:
        print('STOP:', e)
        sys.exit(1)
