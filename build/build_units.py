#!/usr/bin/env python3
"""Derive scored evaluation units from the reviewed function-level label table."""
import argparse
import json
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def kind(proof_type):
    return 'fn' if proof_type in ('fn_verifier', 'fn_instruction') else proof_type


def build(table):
    labels = table['labels']
    buckets = defaultdict(list)
    for label_id, row in labels.items():
        buckets[(row['task_id'], kind(row['proof_type']))].append(label_id)
    units = {}
    label_to_unit = {}
    for (task_id, unit_kind), members in sorted(buckets.items()):
        members.sort()
        parent = {label_id: label_id for label_id in members}

        def find(label_id):
            while parent[label_id] != label_id:
                parent[label_id] = parent[parent[label_id]]
                label_id = parent[label_id]
            return label_id

        def union(left, right):
            parent[find(right)] = find(left)

        owners = defaultdict(list)
        for label_id in members:
            for test in labels[label_id]['tests']:
                owners[test].append(label_id)
        for ids in owners.values():
            for label_id in ids[1:]:
                union(ids[0], label_id)
        components = defaultdict(list)
        for label_id in members:
            components[find(label_id)].append(label_id)
        for number, ids in enumerate(sorted((sorted(v) for v in components.values())), 1):
            split, task = task_id.split('/', 1)
            unit_id = f'{split.split(".")[0]}:{task}@{unit_kind}-{number:02d}'
            evidence = defaultdict(list)
            for label_id in ids:
                row = labels[label_id]
                for test in row['tests']:
                    # Conditions that hold for one mapped test only are added
                    # to the label's conditions for that test.
                    own = row.get('test_conditions', {}).get(test, {})
                    unpassed = (row.get('success_side_unpassed_tests', []) +
                                own.get('success_side_unpassed_tests', []))
                    evidence[test].append({
                        'label_id': label_id,
                        'proof_type': row['proof_type'],
                        **({'verdict_forgery': True} if row.get('verdict_forgery') else {}),
                        'source_evidence': row['source_evidence'][test],
                        'prerequisite_tests': row.get('prerequisite_tests', []),
                        'causal_guards': row.get('causal_guards', []) + own.get('causal_guards', []),
                        **({'success_side_unpassed_tests': unpassed} if unpassed else {}),
                        'diff_evidence': row.get('test_diff_evidence', {}).get(test,
                                                                            row.get('diff_evidence')),
                        'fix_summary': row.get('fix_summary'),
                    })
                label_to_unit[label_id] = unit_id
            units[unit_id] = {
                'id': unit_id,
                'task_id': task_id,
                'kind': unit_kind,
                'label_ids': ids,
                'proof_types': sorted({labels[label_id]['proof_type'] for label_id in ids}),
                'tests': sorted(evidence),
                'test_evidence': {test: rows for test, rows in sorted(evidence.items())},
            }
    assert set(label_to_unit) == set(labels)
    return {'schema': 1,
            'rule': 'Within one task and kind (fp, fn, infra), labels sharing any mapped test function form transitive connected components. fn_verifier and fn_instruction both have kind fn.',
            'source': 'build/label_tests.json',
            'label_count': len(labels),
            'unit_count': len(units),
            'v1_reports': table.get('v1_reports', {}),
            'units': units,
            'label_to_unit': dict(sorted(label_to_unit.items()))}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    doc = build(json.loads((ROOT/'build/label_tests.json').read_text()))
    target = ROOT/'build/units.json'
    body = json.dumps(doc, ensure_ascii=False, indent=2) + '\n'
    if args.check:
        if not target.is_file() or target.read_text() != body:
            raise SystemExit('build/units.json is stale')
        print(doc['label_count'], 'labels,', doc['unit_count'], 'units checked')
    else:
        target.write_text(body)
        print(doc['label_count'], 'labels,', doc['unit_count'], 'units')


if __name__ == '__main__':
    main()
