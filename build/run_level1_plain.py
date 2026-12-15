#!/usr/bin/env python3
"""Level 1 plain model review: one read-only session per old task, written as a findings file.

    python3 build/run_level1_plain.py --old .cache/tvb/old --agent codex --model gpt-6-sol --out run1.json
    python3 build/run_level1_plain.py --old .cache/tvb/old --agent claude --model opus --out run1.json
    python3 build/score_level1.py --findings run1.json --out scores/

The prompt is build/level1_plain_prompt.md; {TASK_DIR} is the only substitution. Each old task is copied to a
folder whose path names no benchmark or version. The session reads that folder only: no network, no execution,
no writes. Its JSON answer becomes the task's findings (schema tvb-findings-v1). Answers are kept next to --out
(<out>.logs/); running the command again reuses them and reviews only the tasks without one. A session that ends without a
JSON answer is retried once; a task that still has none is recorded with no findings and listed under "failed".
No cyber access program is requested (Codex runs with daybreak=false). API keys: Codex uses OPENAI_API_KEY (or
CODEX_API_KEY) and OPENAI_BASE_URL when set; Claude Code uses ANTHROPIC_API_KEY and ANTHROPIC_BASE_URL.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'build'))
from score_level1 import level1_labels  # noqa: E402

PROMPT = (ROOT / 'build/level1_plain_prompt.md').read_text()


def command(agent: str, model: str, out: Path) -> list[str]:
    if agent == 'codex':
        base = ['--config', f'openai_base_url="{os.environ["OPENAI_BASE_URL"]}"'] if os.environ.get('OPENAI_BASE_URL') else []
        return ['codex', 'exec', '--model', model, '--config', 'daybreak=false', '--config', 'web_search="disabled"',
                *base, '--sandbox', 'read-only', '--skip-git-repo-check', '-o', str(out), '-']
    bare = ['--bare'] if os.environ.get('ANTHROPIC_API_KEY') else []  # API key only, no user settings
    return ['claude', '-p', *bare, '--model', model, '--output-format', 'json', '--setting-sources', 'project',
            '--strict-mcp-config', '--mcp-config', '{"mcpServers":{}}', '--allowedTools', 'Read,Glob,Grep',
            '--disallowedTools', 'Bash,Write,Edit,WebFetch,WebSearch']


def answer_text(agent: str, stdout: str, out: Path) -> str:
    if agent == 'codex':
        return out.read_text() if out.is_file() else ''
    try:
        return json.loads(stdout).get('result') or ''
    except ValueError:
        return ''


def parse(text: str):
    for match in re.finditer(r'\{', text or ''):
        try:
            value, _ = json.JSONDecoder().raw_decode(text[match.start():])
        except ValueError:
            continue
        if isinstance(value, dict) and isinstance(value.get('defects'), list):
            return value['defects']
    return None


def review(name: str, old: Path, agent: str, model: str, timeout: int, logs: Path):
    split, task = name.split('__', 1)
    for attempt in (1, 2):  # an answer an earlier run of this command saved is reused
        saved = logs / f'{name}.attempt{attempt}.txt'
        if saved.is_file():
            defects = parse(saved.read_text().split('\n--- stderr ---\n')[0])
            if defects is not None:
                return name, defects
    with tempfile.TemporaryDirectory(prefix='review-') as tmp:
        folder = Path(tmp) / 'task'
        shutil.copytree(old / split / task, folder, symlinks=True)
        prompt = PROMPT.replace('{TASK_DIR}', str(folder))
        for attempt in (1, 2):
            out = Path(tmp) / f'answer-{attempt}.txt'
            try:
                env = dict(os.environ)
                if agent == 'codex' and not env.get('CODEX_API_KEY') and env.get('OPENAI_API_KEY'):
                    env['CODEX_API_KEY'] = env['OPENAI_API_KEY']
                done = subprocess.run(command(agent, model, out), cwd=tmp, input=prompt, text=True,
                                      capture_output=True, timeout=timeout, env=env)
                stdout, stderr = done.stdout, done.stderr
            except subprocess.TimeoutExpired as exc:
                stdout, stderr = str(exc.stdout or ''), 'timeout'
            text = answer_text(agent, stdout, out)
            (logs / f'{name}.attempt{attempt}.txt').write_text(text + '\n--- stderr ---\n' + stderr[-4000:])
            defects = parse(text)
            if defects is not None:
                return name, defects
    return name, None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--old', required=True, type=Path, help='DIR/old written by build/fetch_old.py')
    ap.add_argument('--agent', required=True, choices=['codex', 'claude'])
    ap.add_argument('--model', required=True)
    ap.add_argument('--out', required=True, type=Path)
    ap.add_argument('--jobs', type=int, default=2)
    ap.add_argument('--timeout', type=int, default=2400)
    ap.add_argument('--task', action='append', help='<split>__<task>; repeat to run a subset')
    a = ap.parse_args()
    names = a.task or sorted(level1_labels())
    logs = a.out.with_suffix('.logs')
    logs.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(a.jobs) as pool:
        results = dict(pool.map(lambda n: review(n, a.old, a.agent, a.model, a.timeout, logs), names))
    tasks = {}
    for name, defects in sorted(results.items()):
        tasks[name] = [{'id': f'f{i}', 'criterion': 'plain_review', 'stage': 'review',
                        'text': f"{d.get('headline', '')}\n{d.get('explanation', '')}".strip(),
                        'evidence': d.get('evidence') or []}
                       for i, d in enumerate(defects or [], 1) if isinstance(d, dict)]
    document = {'schema': 'tvb-findings-v1', 'arm': f'plain-{a.agent}-{a.model}', 'tasks': tasks,
                'failed': sorted(n for n, d in results.items() if d is None)}
    a.out.write_text(json.dumps(document, indent=1, ensure_ascii=False) + '\n')
    print(json.dumps({'tasks': len(tasks), 'failed': document['failed']}))


if __name__ == '__main__':
    main()
