import json
import stat
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'build/plain_review'))
import codex_level1 as c

FAKE = '''#!/usr/bin/env python3
import sys
a = sys.argv; prompt = sys.stdin.read(); folder = a[a.index('--cd') + 1]
assert a[1] == 'exec' and a[a.index('--sandbox') + 1] == 'read-only' and 'web_search="disabled"' in a and folder in prompt and '{TASK_DIR}' not in prompt
assert 'tb2.0' not in folder and open(folder + '/instruction.md').read() == 'Do it.'
open(a[a.index('--output-last-message') + 1], 'w').write('Here: {"defects": [{"headline": "No form", "explanation": "It is not stated."},]}')
print('{"type": "turn.completed"}')
'''


def test_one_session_per_task_and_the_file_the_scorer_reads(tmp_path, monkeypatch, capsys):
    task = tmp_path / 'level1/tb2.0-2.1__a-task/environment/task'
    task.mkdir(parents=True)
    (task / 'instruction.md').write_text('Do it.')
    codex = tmp_path / 'codex'
    codex.write_text(FAKE)
    codex.chmod(codex.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setattr(sys, 'argv', ['x', '--tasks', str(tmp_path / 'level1'), '--out', str(tmp_path / 'run1'), '--findings', str(tmp_path / 'run1.json'), '--codex', str(codex)])
    c.main()
    assert json.loads((tmp_path / 'run1.json').read_text())['tasks'] == {'tb2.0-2.1__a-task': [{'id': 'f1', 'criterion': 'review', 'text': 'No form\nIt is not stated.'}]}
    assert '1 of 1 tasks answered' in capsys.readouterr().out


def test_daybreak_is_a_setting_of_its_own(tmp_path):
    assert 'daybreak=true' in c.command('codex', tmp_path, tmp_path / 'last', True) and 'daybreak=true' not in c.command('codex', tmp_path, tmp_path / 'last', False)
