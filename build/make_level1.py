#!/usr/bin/env python3
"""Level 1 as Harbor problems, one per scored task, and the findings file of a finished run.

    python build/make_level1.py --cache .cache/tvb --out .cache/level1          the problems, from the old tasks that fetch_old.py exported
    python build/make_level1.py --job jobs/<name> --findings run1.json          the findings of one Harbor job, for score_level1.py
"""
import argparse
import json
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from score_level1 import level1_labels  # noqa: E402

DOCKERFILE = """FROM python:3.13-slim
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates git ripgrep && rm -rf /var/lib/apt/lists/*
WORKDIR /work
COPY task /work/task
"""
TASK = """schema_version = "1.0"

[task]
name = "tvb/level1__{name}"
description = "List the defects of a task"

[agent]
timeout_sec = 3600

[verifier]
timeout_sec = 120

[environment]
cpus = 1
memory_mb = 4096
storage_mb = 10240
build_timeout_sec = 900
"""


def problems(cache: Path, out: Path) -> int:
    prompt = (HERE / 'plain_review/level1_prompt.md').read_text().replace('{TASK_DIR}', '/work/task')
    for name in level1_labels():
        split, task = name.split('__', 1)
        folder = out / name
        if folder.exists():
            shutil.rmtree(folder)
        shutil.copytree(cache / 'old' / split / task, folder / 'environment/task', symlinks=True)
        (folder / 'environment/Dockerfile').write_text(DOCKERFILE)
        (folder / 'instruction.md').write_text(prompt)
        (folder / 'task.toml').write_text(TASK.format(name=task.lower()))
        (folder / 'tests').mkdir()
        # The answer is scored by score_level1.py; Harbor only needs a reward file.
        (folder / 'tests/test.sh').write_text('#!/bin/sh\necho 0 > /logs/verifier/reward.txt\n')
    return len(level1_labels())


def findings(job: Path) -> dict:
    tasks = {}
    for path in sorted(job.glob('*/agent/findings.json')):
        name = Path(json.loads((path.parents[1] / 'config.json').read_text())['task']['path']).name
        rows = json.loads(path.read_text()).get('defects') or []
        tasks[name] = [{'id': f'f{n}', 'criterion': 'review', 'text': f"{str(d.get('headline') or '').strip()}\n{str(d.get('explanation') or '').strip()}".strip()}
                       for n, d in enumerate(rows, 1) if isinstance(d, dict)]
    return {'schema': 'tvb-findings-v1', 'arm': 'plain model review', 'tasks': tasks}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--cache', type=Path)
    parser.add_argument('--out', type=Path)
    parser.add_argument('--job', type=Path)
    parser.add_argument('--findings', type=Path)
    args = parser.parse_args()
    if args.job and args.findings:
        document = findings(args.job)
        args.findings.write_text(json.dumps(document, indent=1, ensure_ascii=False) + '\n')
        print(f"{len(document['tasks'])} tasks, {sum(map(len, document['tasks'].values()))} findings")
    elif args.cache and args.out:
        print(f'{problems(args.cache, args.out)} problems in {args.out}')
    else:
        parser.error('give --cache and --out, or --job and --findings')
