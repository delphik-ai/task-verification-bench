import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_every_dropped_candidate_is_listed_once_under_its_decision():
    text = (ROOT / 'docs/CANDIDATE_DECISIONS.md').read_text()
    sections = re.split(r'^## ', text, flags=re.M)[1:]
    listed = {}
    for section in sections:
        title = section.split(' (')[0]
        for candidate in re.findall(r'^- `([^`]+)`', section, flags=re.M):
            assert candidate not in listed, candidate
            listed[candidate] = title
    names = {'not_defect': 'Not a defect', 'unverified': 'Unverified', 'not_included': 'Not included'}
    not_scored = {candidate for candidate, title in listed.items() if title == 'Labels not scored at Level 1'}
    listed = {candidate: title for candidate, title in listed.items() if candidate not in not_scored}
    assert not_scored == {label['id'] for path in sorted((ROOT / 'labels').glob('tb*.json'))
                          for task in json.loads(path.read_text())['tasks']
                          for label in task['labels'] if label['level1'] != 'scored'}
    recorded = {entry['id']: names[entry['verdict']]
                for path in sorted((ROOT / 'labels/excluded').glob('*.json'))
                for entry in json.loads(path.read_text())['entries']}
    assert listed == recorded
    for title in names.values():
        count = sum(1 for value in recorded.values() if value == title)
        assert f'## {title} ({count})' in text
    labels = sum(json.loads(p.read_text())['label_count'] for p in (ROOT / 'labels').glob('tb*.json'))
    assert f'| Candidates | {labels + len(recorded)} |' in text and f'| **Labels** | **{labels}** |' in text
