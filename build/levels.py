#!/usr/bin/env python3
"""Level 2: checks of the public claims, and the tables that are made from their records.

    python build/levels.py --write    fill the marked blocks of README.md and results/README.md
    python build/levels.py --check    check the problems, the labels and the blocks (used in CI)
"""
import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ORDER2 = ['gpt-read', 'opus-read', 'gemini-read']


def load(path):
    return json.loads(path.read_text())


def median(values):
    return sorted(values)[(len(values) - 1) // 2]


def cost(record):
    values = [r['cost_per_task_usd'] for r in record['runs']]
    mean = sum(values) / len(values)
    return f'${mean:.2f}' if mean else 'free tier'


def levels_table(root):
    two = load(root / 'labels/level2.json')['scope']
    return '\n'.join([
        '| Level | Problems | Measured on | Public |', '|---|---|---|---|',
        '| 1 | `labels/`, pinned old tasks | 138 labels, 57 tasks | all |',
        f"| 2 | [`tasks-level2/`](tasks-level2/) | {two['items']} claims, {two['tasks']} tasks | {two['public']} claims |",
        '| 3 | [`tasks/`](tasks/) | 90 labels, 46 tasks | all |'])


def results2(root):
    scope = load(root / 'labels/level2.json')['scope']
    records = [load(root / f'results/level2/{name}.json') for name in ORDER2 if (root / f'results/level2/{name}.json').exists()]
    rows = ['**Level 2: Judge**', '', '| Verification agent | Model | Score | Defects confirmed | Non-defects rejected | Cost per task |', '|---|---|---:|---:|---:|---:|']
    for r in records:
        get = lambda key: [x[key] for x in r['runs']]
        rows.append(f"| {r['agent']} | {r['model']} | {sum(get('balanced_accuracy')) / len(r['runs']):.1f}% | {median(get('defects_confirmed'))} / {r['runs'][0]['defects_answered']} | {median(get('non_defects_rejected'))} / {r['runs'][0]['non_defects_answered']} | {cost(r)} |")
    closed = [f"- {r['agent']} ({r['model']}) was not measured on {scope['items'] - r['runs'][0]['answered']} claims, which a provider safeguard closes to that model." for r in records if r['runs'][0]['answered'] < scope['items']]
    return '\n'.join(rows + ['', "- One run per claim. An answer is correct when its verdict and its reason are the author's.",
                              '- Score: the mean of the two rates. The same verdict for every claim gets at most 50%.', *closed,
                              '- The claims were chosen because GPT-6.2 Sol or Claude Opus 5.6 got them wrong. The per-run records are in [`level2/`](level2/).'])


BLOCKS = [('README.md', 'levels', levels_table), ('results/README.md', 'level2', results2)]


def fill(text, name, block):
    begin, end = f'<!-- {name}:begin -->', f'<!-- {name}:end -->'
    if text.count(begin) != 1 or text.count(end) != 1:
        raise ValueError(f'the markers of {name} are missing')
    return text[:text.index(begin) + len(begin)] + '\n' + block + '\n' + text[text.index(end):]


def plain(text):
    return re.sub(r'\W+', ' ', text).lower().strip()


def problems_of_level2(root):
    bad, data = [], load(root / 'labels/level2.json')
    scope, public = data['scope'], data['public_claims']
    if scope['public'] != len(public) or sum(scope['types'].values()) != scope['items'] or sum(g['items'] for g in scope['groups']) != scope['items']:
        bad.append('level 2: the counts of labels/level2.json do not add up')
    listed = {c['problem'] for c in public}
    if listed != {f'tasks-level2/{p.name}' for p in (root / 'tasks-level2').iterdir() if p.is_dir()}:
        bad.append('level 2: labels/level2.json and tasks-level2/ do not name the same problems')
    for claim in public:
        folder = root / claim['problem']
        if not folder.is_dir():
            continue
        key = load(folder / 'tests/key.json')
        if [v['claim_id'] for v in key.values()] != [claim['id']] or [v['label'] for v in key.values()] != [claim['label']]:
            bad.append(f"{claim['problem']}: the key is not the label in labels/level2.json")
        for name, value in key.items():
            shown = [json.dumps(load(folder / 'environment/claims.json'), ensure_ascii=False)] + [p.read_text(errors='replace') for p in (folder / 'environment/where').iterdir()]
            words = plain(value['author'])
            if len(words) > 40 and any(words in plain(text) for text in shown):
                bad.append(f"{claim['problem']}: the author's answer can be read in the material")
            if not value['reason'].strip():
                bad.append(f"{claim['problem']}: no reason for {name}")
    for path in sorted((root / 'results/level2').glob('*.json')):
        for run in load(path)['runs']:
            if run['correct'] > run['verdict_only'] or run['correct'] != run['defects_confirmed'] + run['non_defects_rejected'] or run['answered'] != run['defects_answered'] + run['non_defects_answered'] or run['answered'] > scope['items'] or abs(run['balanced_accuracy'] - 50 * (run['defects_confirmed'] / run['defects_answered'] + run['non_defects_rejected'] / run['non_defects_answered'])) > .06:
                bad.append(f"{path.name}: the counts of run {run['run']} do not add up")
    return bad


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--write', action='store_true')
    group.add_argument('--check', action='store_true')
    parser.add_argument('--root', type=Path, default=ROOT)
    args = parser.parse_args(argv)
    bad = problems_of_level2(args.root)
    for name in dict.fromkeys(b[0] for b in BLOCKS):
        path = args.root / name
        old = new = path.read_text()
        for _, block, make in [b for b in BLOCKS if b[0] == name]:
            new = fill(new, block, make(args.root))
        if args.write:
            path.write_text(new)
        elif new != old:
            bad.append(f'{name} is stale: run build/levels.py --write')
    print('\n'.join(bad) or 'Level 2 is consistent')
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
