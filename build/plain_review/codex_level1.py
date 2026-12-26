#!/usr/bin/env python3
"""The plain model review of Level 1 with GPT-6 Sol, as it was run on 2 and 6 December 2026: one read-only Codex session per task.

    python build/make_level1.py --cache .cache/tvb --out .cache/level1
    python build/plain_review/codex_level1.py --tasks .cache/level1 --out run1 --findings run1.json      once per run; the published row has three

Measured with Codex CLI 0.166.0, model gpt-6-sol at its default (medium) effort, web search off, three sessions at a time, signed in with a ChatGPT
login of OpenAI's Daybreak program (`daybreak=true`, --daybreak). The task is read from a folder whose path names no benchmark. Nothing is built or run.
A session without a JSON answer is asked once more. A session that has its answer in --out is not asked again.
"""
import argparse
import json
import re
import shutil
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

PROMPT = (Path(__file__).resolve().parent / 'level1_prompt.md').read_text()


def answer(text):
    """The first JSON object in the last message that has a list of defects."""
    for candidate in (text, re.sub(r',(\s*[}\]])', r'\1', text)):
        for m in re.finditer(r'\{', candidate):
            try:
                value, _ = json.JSONDecoder().raw_decode(candidate[m.start():])
            except ValueError:
                continue
            if isinstance(value, dict) and isinstance(value.get('defects'), list):
                return value
    return None


def command(codex, folder, last, daybreak):
    return [codex, 'exec', '--model', 'gpt-6-sol', '--sandbox', 'read-only', '--skip-git-repo-check', '--ephemeral', '--json', '--color', 'never',
            '--cd', str(folder), '--config', 'approval_policy="never"', '--config', 'web_search="disabled"',
            *(['--config', 'daybreak=true'] if daybreak else []), '--output-last-message', str(last), '-']


def review(problem, out, codex, daybreak):
    saved = out / f'{problem.name}.json'
    if saved.exists():
        return problem.name, json.loads(saved.read_text())
    with tempfile.TemporaryDirectory(prefix='review.') as root:
        folder = Path(root).resolve() / problem.name.split('__', 1)[1]
        shutil.copytree(problem / 'environment/task', folder, symlinks=True)
        for attempt in (1, 2):
            last = Path(root) / f'last{attempt}.txt'
            try:
                p = subprocess.run(command(codex, folder, last, daybreak), input=PROMPT.replace('{TASK_DIR}', str(folder)), capture_output=True, text=True, timeout=2400, cwd=folder)
                (out / f'{problem.name}.{attempt}.events.jsonl').write_text(p.stdout)
            except subprocess.TimeoutExpired:
                continue
            value = answer(last.read_text() if last.exists() else '')
            if value:
                saved.write_text(json.dumps(value, ensure_ascii=False, indent=1))
                return problem.name, value
    return problem.name, None


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--tasks', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--findings', type=Path, required=True)
    parser.add_argument('--codex', default='codex')
    parser.add_argument('--daybreak', action='store_true')
    parser.add_argument('--jobs', type=int, default=3)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    problems = sorted(p for p in args.tasks.iterdir() if (p / 'environment/task').is_dir())
    with ThreadPoolExecutor(args.jobs) as pool:
        results = list(pool.map(lambda p: review(p, args.out, args.codex, args.daybreak), problems))
    tasks = {name: [{'id': f'f{n}', 'criterion': 'review', 'text': f"{str(d.get('headline') or '').strip()}\n{str(d.get('explanation') or '').strip()}".strip()}
                    for n, d in enumerate(value['defects'], 1) if isinstance(d, dict)] for name, value in results if value}
    args.findings.write_text(json.dumps({'schema': 'tvb-findings-v1', 'arm': 'plain model review', 'tasks': tasks}, indent=1, ensure_ascii=False) + '\n')
    print(f'{len(tasks)} of {len(problems)} tasks answered, {sum(map(len, tasks.values()))} findings; no answer: {sorted(n for n, v in results if not v)}')


if __name__ == '__main__':
    main()
