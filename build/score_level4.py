#!/usr/bin/env python3
"""Level 4 scorer: how many known defects did an agent find and patch?

    python3 build/score_level4.py --job jobs/level4 --out scores4/ [--tasks tasks-level4] [--api]

A defect counts when both hold:

- **named**: the agent's own list (`/work/defects.json`) states it. The label judge of Level 1 decides, with the
  same prompt, schema and quote check (build/finding_source.py).
- **gone**: the submissions that show the defect get the grade they deserve from the patched task. Where an earlier
  patch of the same defect had a side effect, the submissions that show the side effect do too.

A wrong submission is right work plus one flaw. That it is refused shows something only when the right work under it
(`original`) is accepted. Where a patched task refuses that, too, the label judge reads both records and has to quote
a failure that only the flawed submission has and that comes from the defect.

Nothing counts in a patched task that does not run: its own reference solution has to get full reward and an empty
submission less. In a problem without `original` one piece of right work has to pass on both sides of the patch, too:
the patched task accepts right work from before, or the version that people had fixed accepts the reference solution of
the patched task (`shared`). The grades come from the verifier of the run (`verifier/tvb/patch.json`). A run that a model
provider ended is reported and left out of the count.

--offline never calls the model: a problem whose judge answer is not saved under --out stays pending.
"""
import argparse
import contextlib
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import label_match
import score_level1
from semantic_evidence import atomic_json

ROOT = Path(__file__).resolve().parents[1]


def load(path):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return None


def listed(trial: Path) -> list[dict]:
    """The agent's list as findings, in the order it gave."""
    path = next(iter(sorted(trial.glob('artifacts/**/defects.json'))), None)
    document = load(path) if path else None
    rows = document.get('defects') if isinstance(document, dict) else None
    return [{'id': f'f{n}', 'criterion': 'review', 'text': f"{str(r.get('headline') or '').strip()}\n{str(r.get('explanation') or '').strip()}".strip()}
            for n, r in enumerate(rows or [], 1) if isinstance(r, dict)]


def closed_by_provider(trial: Path) -> bool:
    return bool((load(trial / 'agent/note.json') or {}).get('closed_by_provider'))


def gone(defect: dict, checks: dict) -> bool:
    return all(checks.get(name) is True for name in defect['submissions'])


REASON = {'type': 'object', 'additionalProperties': False, 'required': ['own_failure', 'quote', 'why'],
          'properties': {'own_failure': {'type': 'boolean'}, 'quote': {'type': 'string'}, 'why': {'type': 'string'}}}
ASK = '''A repaired grader refused two pieces of work. SUBMISSION is BASE plus one flaw, the defect below, which the grader used to let pass. The grader refuses BASE for reasons of its own, so the refusal of SUBMISSION alone proves nothing.

Does the record of SUBMISSION show a failure that the record of BASE does not show, and does that failure come from the defect? Differences in times, addresses, random values or order are not failures. If the record of SUBMISSION only repeats what BASE failed, or ends at the same first error, answer false.

Quote one line, word for word, from the record of SUBMISSION that shows the failure (empty if false). Say why in one sentence.

DEFECT
{defect}

WHAT THE SUBMISSION DOES
{what}

RECORD OF BASE
{base}

RECORD OF SUBMISSION
{submission}
'''


def record(trial: Path, name: str, limit: int = 14000) -> str:
    """What the grader of the patched task wrote about one submission."""
    runs = sorted((trial / 'verifier/tvb/runs').glob(f'{name}-*/verifier'))
    files = [p for p in sorted(runs[-1].iterdir()) if p.is_file() and p.suffix in ('.txt', '.json') and p.name not in ('ctrf.json', 'reward.txt', 'reward.json')] if runs else []
    parts = [f'--- {p.name}\n{p.read_text(errors="replace")[-limit:]}' for p in files if p.stat().st_size]
    tests = ((load(runs[-1] / 'ctrf.json') or {}).get('results') or {}).get('tests') if runs else None
    if tests and not any(p.suffix == '.txt' and p.stat().st_size for p in files):   # a grader that prints nothing still leaves its list of tests
        parts.append('--- failed tests\n' + '\n'.join(f"FAILED {q.get('name')} {str(q.get('message') or q.get('trace') or '')[-900:]}" for q in tests if q.get('status') == 'failed'))
    return '\n'.join(parts)


def refused_for_it(trial: Path, out: Path, defect: dict, name: str, what: str, codex, codex_slot, offline: bool):
    """The failure that only this submission has, word for word, or '' where the records show none; None while the answer is missing."""
    base, text = record(trial, 'original'), record(trial, name)
    if not text.strip():
        return ''
    prompt = ASK.format(defect=defect['description'], what=what, base=base, submission=text)
    target = out / 'reasons' / hashlib.sha256(prompt.encode()).hexdigest()
    if offline and not (target / 'model-answer.json').exists():
        return None
    answer = label_match._ask(target, prompt, codex, codex_slot, REASON)
    flat = lambda s: ' '.join(str(s).split())
    quote = flat(answer['quote'])
    return quote if answer['own_failure'] and quote and quote in flat(text) and quote not in flat(base) else ''


def usable(patch: dict | None, kinds: dict) -> bool:
    """The patched task runs, and its grades say something about the defects: right work from outside passes, or the work under
    the wrong submissions is there to be compared with (`original`; see refused_for_it)."""
    checks = (patch or {}).get('checks') or {}
    outside = ['shared', 'original'] + [name for name, kind in kinds.items() if kind['deserves_full_reward']]
    return bool(patch) and not patch.get('problem') and all(checks.get(k) is True for k in ('reference', 'empty')) \
        and ('original' in checks or any(checks.get(k) is True for k in outside))


def score_trial(trial: Path, tasks: Path, out: Path, codex, codex_slot, offline: bool) -> dict | None:
    result = load(trial / 'result.json') or {}
    if 'task_name' not in result:
        return None
    problem = result['task_name'].split('level4__')[-1]
    meta = load(tasks / problem / 'tests/metadata.json')
    if meta is None:
        raise SystemExit(f'{trial}: no problem {problem} under {tasks}')
    row = {'problem': problem, 'id': meta['problem_id'], 'closed_by_provider': closed_by_provider(trial)}
    patch, defects, found = load(trial / 'verifier/tvb/patch.json'), meta['defects'], listed(trial)
    checks = (patch or {}).get('checks') or {}
    kinds = meta['submissions']
    row['task_runs'] = usable(patch, kinds)
    row['listed'] = len(found)
    labels = [{'id': d['id'], 'defect_type': d.get('defect_type') or '', 'description': d['description'], 'fix_summary': d.get('fix_summary') or ''} for d in defects]
    named = score_level1.score_task(out, f'level4__{problem}', labels, found, codex, codex_slot, offline)
    row['graded'] = patch is not None   # without a record of the runs, nothing is known about the patched task
    row['pending'] = named is None or not row['graded']
    row['refused_with_its_base'] = {}
    if row['task_runs'] and checks.get('original') is False:
        for d in defects:
            for s in d['submissions']:
                if checks.get(s) is True and not kinds[s]['deserves_full_reward']:
                    verdict = refused_for_it(trial, out, d, s, kinds[s].get('what') or '', codex, codex_slot, offline)
                    row['refused_with_its_base'][s] = verdict
                    checks[s] = bool(verdict)
                    row['pending'] = row['pending'] or verdict is None
    row['defects'] = {d['id']: {'named': None if named is None else bool(named[d['id']]['found']), 'gone': row['task_runs'] and gone(d, checks),
                                'finding_id': None if named is None else named[d['id']]['finding_id'], 'why': None if named is None else named[d['id']]['why'],
                                'wrong_grades': [s for s in d['submissions'] if checks.get(s) is not True]} for d in defects}
    for d in row['defects'].values():
        d['counted'] = None if row['pending'] else d['named'] and d['gone']
    return row


def summary(rows: list[dict]) -> dict:
    waiting = [r for r in rows if not r['closed_by_provider'] and r['pending']]
    open_rows = [r for r in rows if not r['closed_by_provider'] and not r['pending']]
    cells = [d for r in open_rows for d in r['defects'].values()]
    return {'schema': 'tvb-level4-score-v1', 'problems': len(rows), 'answered': len(open_rows),
            'closed_by_provider': sorted(r['problem'] for r in rows if r['closed_by_provider']), 'pending': sorted(r['problem'] for r in waiting),
            'defects': len(cells), 'found_and_patched': sum(bool(d['counted']) for d in cells), 'named': sum(bool(d['named']) for d in cells),
            'gone': sum(bool(d['gone']) for d in cells), 'tasks_that_run': sum(r['task_runs'] for r in open_rows)}


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--job', type=Path, action='append', required=True, help='A Harbor job folder; repeat it when one run lies in several')
    parser.add_argument('--tasks', type=Path, default=ROOT / 'tasks-level4')
    parser.add_argument('--out', type=Path, required=True, help='Where the judge answers and the scores are written')
    parser.add_argument('--offline', action='store_true', help='Never call the model; use only saved answers')
    parser.add_argument('--api', action='store_true', help='Ask the label judge over the OpenAI API (OPENAI_API_KEY) instead of the Codex CLI')
    args = parser.parse_args()
    from judge_units import CODEX, codex_slot
    codex, slot = ('api', contextlib.nullcontext) if args.api else (CODEX, codex_slot)
    args.out.mkdir(parents=True, exist_ok=True)
    trials = sorted(p.parent for job in args.job for p in job.glob('*/result.json'))
    with ThreadPoolExecutor(4) as pool:
        rows = [r for r in pool.map(lambda t: score_trial(t, args.tasks, args.out, codex, slot, args.offline), trials) if r]
    twice = {r['problem'] for r in rows if sum(q['problem'] == r['problem'] for q in rows) > 1}
    if twice:
        raise SystemExit(f'more than one run of {sorted(twice)}: score one run at a time')
    atomic_json(args.out / 'problems.json', {r['problem']: r for r in sorted(rows, key=lambda r: r['problem'])})
    atomic_json(args.out / 'summary.json', summary(rows))
    print(json.dumps(summary(rows), indent=2))


if __name__ == '__main__':
    main()
