"""The scorers of Levels 3 and 4 start containers next to their own. The folder that both write to has to have one path on the Docker host and in the container."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_the_shared_work_folder_has_the_same_path_on_both_sides():
    files = sorted([*ROOT.glob('tasks/*/**/docker-compose.yaml'), *ROOT.glob('tasks-level4/*/tests/docker-compose.yaml')])
    lines = [(f, line.strip()) for f in files if 'v1' not in f.relative_to(ROOT).parts and 'v2' not in f.relative_to(ROOT).parts
             for line in f.read_text().splitlines() if line.strip().endswith(':/harbor/environment/work:rw')]
    assert len({f for f, _ in lines if 'tasks-level4' in f.parts}) == 36
    wrong = [f'{f.relative_to(ROOT)}: {line}' for f, line in lines if line != '- /harbor/environment/work:/harbor/environment/work:rw']
    assert wrong == []
