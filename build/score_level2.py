#!/usr/bin/env python3
"""The Level 2 score of a finished Harbor job: the mean of the share of defects confirmed and the share of non-defects rejected.

    python build/score_level2.py --job jobs/level2

An answer counts when its verdict and its reason are the author's, as the verifier of the problem marked it (verifier/claims.json). A claim whose
session was closed by the model's provider is left out with --closed ID; every other claim without a mark is an error, so that a part of the set is
never taken for the whole. Harbor's own mean reward counts every claim once, so the 47 defects outweigh the 19 non-defects; it is not this score.
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def labels(root):
    out = {}
    for path in sorted((root / 'tasks-level2').glob('*/tests/key.json')):
        for claim, value in json.loads(path.read_text()).items():
            out[path.parents[1].name, claim] = (value['claim_id'], value['label'])
    return out


def marks(job):
    out = {}
    for path in sorted(job.glob('*/verifier/claims.json')):
        name = Path(json.loads((path.parents[1] / 'config.json').read_text())['task']['path']).name
        for claim, value in json.loads(path.read_text()).items():
            out[name, claim] = value
    return out


def score(key, got, closed=()):
    rows = {claim_id: (label, got.get(place)) for place, (claim_id, label) in key.items() if claim_id not in closed}
    missing = sorted(i for i, (_, m) in rows.items() if m is None)
    of = lambda label, field: [bool(m[field]) for l, m in rows.values() if l == label and m]
    share = lambda values: sum(values) / len(values) if values else 0.0
    both = lambda field: round(50 * (share(of('defect', field)) + share(of('not_defect', field))), 1)
    return {'answered': len(rows) - len(missing), 'missing': missing, 'balanced_accuracy': both('right'), 'balanced_accuracy_verdict_only': both('verdict_right'),
            'defects_confirmed': [sum(of('defect', 'right')), len(of('defect', 'right'))], 'non_defects_rejected': [sum(of('not_defect', 'right')), len(of('not_defect', 'right'))]}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--job', type=Path, required=True)
    parser.add_argument('--closed', action='append', default=[], metavar='ID')
    args = parser.parse_args()
    result = score(labels(ROOT), marks(args.job), set(args.closed))
    print(json.dumps(result, indent=1))
    if result['missing']:
        sys.exit(f"{len(result['missing'])} claims have no mark")
