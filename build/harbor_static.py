#!/usr/bin/env python3
"""Run Terminal-Bench's static checks on the old tasks and write the records that harbor_findings.py reads.

    python3 build/harbor_static.py --checks <terminal-bench checkout> --cache .cache/tvb --out <folder>

The checks and their order are those of `.github/workflows/static-checks.yml` in the checkout. Needs bash, PyYAML and
`dockerfile-pin` v1.5.0 on PATH, as the workflow does. Calls no model and does not run the tasks. Writes
`<out>/<pair>/<task>.json` with {"checks": [{"script", "check", "status", "fail_lines"}]}.
"""
import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from score_level1 import level1_labels  # noqa: E402

COLOUR = re.compile(r'\x1b\[[0-9;]*[A-Za-z]')


def listed(checkout: Path) -> list[tuple[str, str]]:
    """(name, script) of every check the workflow runs."""
    text = (checkout / '.github/workflows/static-checks.yml').read_text()
    block = text[text.index('CHECKS=('):]
    return re.findall(r'"([^"|]+)\|(check-[\w-]+\.sh)"', block[:block.index('\n          )')])


def check_task(checks: list, checkout: Path, source: Path, task: str) -> dict:
    """The scripts name files from the folder that holds `tasks/`, so each task gets such a folder."""
    out = []
    with tempfile.TemporaryDirectory() as folder:
        # A copy: some of the scripts do not follow a link.
        shutil.copytree(source, Path(folder) / 'tasks' / task, symlinks=True)
        for name, script in checks:
            run = subprocess.run(['bash', str((checkout / 'scripts/checks' / script).resolve()), f'tasks/{task}'],
                                 cwd=folder, capture_output=True, text=True, errors='replace')
            lines = [line.removeprefix('FAIL ') for line in COLOUR.sub('', run.stdout + run.stderr).splitlines() if line.startswith('FAIL ')]
            out.append({'script': script, 'check': name, 'status': 'FAIL' if run.returncode else 'PASS', 'fail_lines': lines})
    return {'checks': out}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--checks', required=True, type=Path, help='checkout of harbor-framework/terminal-bench')
    parser.add_argument('--cache', required=True, type=Path, help='folder that fetch_old.py wrote')
    parser.add_argument('--out', required=True, type=Path)
    args = parser.parse_args()
    checks, names = listed(args.checks), [name.split('__', 1) for name in level1_labels()]
    with ThreadPoolExecutor(8) as pool:
        for (pair, task), record in zip(names, pool.map(lambda n: check_task(checks, args.checks, args.cache / 'old' / n[0] / n[1], n[1]), names)):
            target = args.out / pair / f'{task}.json'
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps(record, indent=1) + '\n')
    print(f'{len(names)} tasks, {len(checks)} checks each')
