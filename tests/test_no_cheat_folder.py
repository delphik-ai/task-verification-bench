"""Maintainers' reward-hacking examples must not be readable by a verification agent."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def cheat_entries(tree: Path) -> list[str]:
    return sorted(str(p.relative_to(tree)) for p in tree.rglob('*') if p.name.lower() == 'cheat' or p.name.lower().startswith('cheat.'))


def test_no_generated_task_shows_a_cheat_folder_in_the_old_release():
    tasks = sorted(p for p in (ROOT / 'tasks').iterdir() if p.is_dir())
    assert len(tasks) >= 46
    for task in tasks:
        # environment/v1 is what the agent reads; tests/v1 is the copy the scorer replays.
        for tree in (task / 'environment/v1', task / 'tests/v1'):
            assert tree.is_dir()
            assert cheat_entries(tree) == [], f'{task.name}: {tree.name} of the old release holds a cheat folder'


def test_every_terminal_bench_3_and_4_pair_drops_cheat_after_export():
    splits = json.loads((ROOT / 'build/splits.json').read_text())
    for name in ('tb3.0-4.0', 'tb4.0-4.1'):
        assert 'cheat' in splits[name].get('exclude', []), f'{name}: cheat/ is not dropped after export'


def test_the_check_fails_on_a_tree_with_a_cheat_folder(tmp_path):
    (tmp_path / 'cheat').mkdir()
    (tmp_path / 'cheat/solve.sh').write_text('x')
    assert cheat_entries(tmp_path) == ['cheat']
