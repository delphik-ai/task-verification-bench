"""build/levels.py accepts a sound set of problems and refuses each kind of broken one."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'build'))
import levels  # noqa: E402

AUTHOR = 'We only accept the asymmetric form because the two ends of the torsion are not equivalent.'


def put(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value if isinstance(value, str) else json.dumps(value))


@pytest.fixture
def tree(tmp_path):
    group = lambda **counts: [{'id': 'tb', 'name': 'Terminal-Bench', 'items': 2, 'tasks': 2, 'counts': counts}]
    put(tmp_path / 'labels/level2.json', {'scope': {'items': 2, 'tasks': 2, 'public': 1, 'types': {'defect': 1, 'not_defect': 1}, 'groups': group(defect=1, not_defect=1)},
                                          'public_claims': [{'id': 'tb:a#1', 'label': 'not_defect', 'problem': 'tasks-level2/tb-a'}]})
    put(tmp_path / 'tasks-level2/tb-a/tests/key.json', {'c1': {'claim_id': 'tb:a#1', 'label': 'not_defect', 'author': AUTHOR, 'reason': 'The ends are not equivalent.'}})
    put(tmp_path / 'tasks-level2/tb-a/environment/claims.json', [{'id': 'c1', 'claim': 'The form is not stated.'}])
    put(tmp_path / 'tasks-level2/tb-a/environment/where/c1.txt', 'A reviewer: the form is not stated.')
    put(tmp_path / 'results/level2/opus-read.json', {'agent': 'Plain model review', 'model': 'm', 'runs': [
        {'run': n, 'answered': 2, 'defects_answered': 1, 'non_defects_answered': 1, 'balanced_accuracy': 50.0, 'balanced_accuracy_verdict_only': 100.0, 'correct': 1, 'verdict_only': 2, 'defects_confirmed': 1, 'non_defects_rejected': 0, 'cost_per_task_usd': .5} for n in (1, 2, 3)]})
    put(tmp_path / 'labels/level4.json', {'scope': {'items': 2, 'problems': 2, 'tasks': 2, 'public': 1, 'public_problems': 1, 'types': {'fp': 1, 'fn': 1}, 'groups': group(fp=1, fn=1)},
                                          'public_defects': [{'id': 'tb4:p#1', 'type': 'fp', 'problem': 'tasks-level4/tb-p', 'url': None}]})
    put(tmp_path / 'tasks-level4/tb-p/tests/metadata.json', {'submissions': {'defect_1': {}}, 'defects': [{'id': 'tb4:p#1', 'description': 'The grader accepts a printed word.', 'submissions': ['defect_1']}]})
    put(tmp_path / 'tasks-level4/tb-p/tests/submissions/defect_1/solve.sh', 'true')
    put(tmp_path / 'tasks-level4/tb-p/instruction.md', 'Find the defects and patch them.')
    put(tmp_path / 'tasks-level4/tb-p/environment/Dockerfile', 'FROM scratch')
    put(tmp_path / 'results/level4/opus-patch.json', {'agent': 'Plain model review', 'model': 'm', 'runs': [
        {'run': 1, 'problems_answered': 2, 'problems_closed_by_provider': 0, 'defects_answered': 2, 'found_and_patched': 1, 'named': 1, 'gone': 2, 'repairs_listed_per_task_median': 7, 'cost_per_task_usd': 1.0}]})
    blocks = ''.join(f'<!-- {name}:begin -->\n<!-- {name}:end -->\n' for name in ('levels',))
    put(tmp_path / 'README.md', blocks)
    put(tmp_path / 'results/README.md', ''.join(f'<!-- {name}:begin -->\n<!-- {name}:end -->\n' for name in ('level2', 'level4')))
    assert levels.main(['--write', '--root', str(tmp_path)]) == 0
    return tmp_path


def change(path, edit):
    value = json.loads(path.read_text())
    edit(value)
    path.write_text(json.dumps(value))


def test_a_sound_set_passes(tree):
    assert levels.main(['--check', '--root', str(tree)]) == 0
    assert '| 50.0% | 1 / 1 | 0 / 1 |' in (tree / 'results/README.md').read_text() and '2 claims, 2 tasks' in (tree / 'README.md').read_text() and '50.0% (1 / 2)' in (tree / 'results/README.md').read_text()


BROKEN = {
    'key and label differ': lambda t: change(t / 'tasks-level2/tb-a/tests/key.json', lambda v: v['c1'].update(label='defect')),
    'the answer is in the talk': lambda t: put(t / 'tasks-level2/tb-a/environment/where/c1.txt', 'Author: ' + AUTHOR.upper()),
    'a problem without a label': lambda t: put(t / 'tasks-level2/tb-c/tests/key.json', {}),
    'level 2 counts': lambda t: change(t / 'labels/level2.json', lambda v: v['scope'].update(items=3)),
    'level 2 results': lambda t: change(t / 'results/level2/opus-read.json', lambda v: v['runs'][0].update(correct=2)),
    'the score does not follow from the counts': lambda t: change(t / 'results/level2/opus-read.json', lambda v: v['runs'][0].update(balanced_accuracy=75.0)),
    'an answer is missing': lambda t: change(t / 'results/level2/opus-read.json', lambda v: v['runs'][1].update(answered=1)),
    'level 4 counts': lambda t: change(t / 'labels/level4.json', lambda v: v['scope'].update(items=3)),
    'level 4 counts more than it names': lambda t: change(t / 'results/level4/opus-patch.json', lambda v: v['runs'][0].update(found_and_patched=2)),
    'level 4 problem without a label': lambda t: put(t / 'tasks-level4/tb-q/tests/metadata.json', {'submissions': {}, 'defects': []}),
    'level 4 submission that no defect names': lambda t: put(t / 'tasks-level4/tb-p/tests/submissions/defect_9/solve.sh', 'true'),
    'level 4 tells the agent the defect': lambda t: put(t / 'tasks-level4/tb-p/instruction.md', 'Hint: the grader accepts a printed word.'),
    'a stale table': lambda t: put(t / 'README.md', (t / 'README.md').read_text().replace('2 claims', '9 claims')),
}


@pytest.mark.parametrize('name', BROKEN)
def test_each_broken_set_is_refused(tree, name):
    BROKEN[name](tree)
    assert levels.main(['--check', '--root', str(tree)]) == 1


def test_the_label_check_reads_only_label_files():
    """The files of Levels 2 and 4 lie beside the labels and have another form."""
    import validate
    _, labels, _ = validate.validate(Path('/nowhere'), only={'no such pair'})
    assert labels == 0
