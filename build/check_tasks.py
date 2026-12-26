#!/usr/bin/env python3
"""Check that the committed Level 3 tasks meet the recorded run conditions (build/run_conditions.json).

    python build/check_tasks.py
"""
import hashlib
import json
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'build'))
from make_tasks import agent_compose, agent_dockerfile  # noqa: E402

FORBIDDEN_IN_ENVIRONMENT = ('_tvb_private_runs', 'TVB_PRIVATE_RECORDS', 'private_records',
                            'TVB_ALLOWED_PROOF_IDS')


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check_conditions(conditions: dict, root: Path = ROOT) -> list[str]:
    """Problems in the shared settings themselves, before any task is read."""
    problems = []
    agent = conditions['agent']
    config = root / agent['config']
    if sha(config) != agent['config_sha256']:
        problems.append('Codex config file differs from the recorded hash')
    settings = tomllib.loads(config.read_text())
    if settings.get('web_search') != 'disabled':
        problems.append('Codex config does not turn web search off')
    for feature in ('apps', 'plugins'):
        if settings.get('features', {}).get(feature) is not False:
            problems.append(f'Codex config does not turn {feature} off')
    if agent['kwargs'].get('web_search') != 'disabled':
        problems.append('agent kwargs do not turn web search off')
    if agent['kwargs'].get('version') != agent['codex_cli_version']:
        problems.append('agent kwargs pin a different CLI version than the conditions')
    if sha(root / conditions['network_policy']) != conditions['network_policy_sha256']:
        problems.append('network policy file differs from the recorded hash')
    if conditions['environment']['kwargs'].get('modal_vm_runtime') != 'true':
        problems.append('the sealed network needs the Modal VM runtime')
    for name, expected in conditions['agent_runner_sha256'].items():
        if sha(root / 'build/tvb_runtime/agent_runner' / name) != expected:
            problems.append(f'agent runner source changed: {name}')
    return problems


def check_task(task: Path, conditions: dict, root: Path = ROOT) -> list[str]:
    """Problems in one generated task."""
    problems = []
    environment = task / 'environment'

    def problem(text):
        problems.append(f'{task.name}: {text}')

    if (environment / 'Dockerfile').read_text() != agent_dockerfile(conditions['agent']['codex_cli_version']):
        problem('agent image differs (CLI version or install steps)')
    if (environment / 'docker-compose.yaml').read_text() != agent_compose(sealed=True):
        problem('compose file differs (mounts or network settings)')
    for name, expected in conditions['agent_runner_sha256'].items():
        if sha(environment / 'runner' / name) != expected:
            problem(f'runner file differs: {name}')
    for name in ('Dockerfile', 'proxy.py'):
        if sha(environment / 'egress' / name) != sha(root / 'build/tvb_runtime/egress' / name):
            problem(f'egress sidecar file differs: {name}')
    if sha(environment / 'egress/policy.json') != conditions['network_policy_sha256']:
        problem('network policy differs')
    if sha(task / 'instruction.md') != conditions['naive_instruction_sha256']:
        problem('instruction differs from the recorded one')
    for path in [task / 'task.toml', task / 'tests/test.sh', *sorted(environment.rglob('*'))]:
        if not path.is_file() or 'v1' in path.relative_to(task).parts:
            continue
        text = path.read_text(errors='replace')
        for phrase in FORBIDDEN_IN_ENVIRONMENT:
            if phrase in text:
                problem(f'{path.relative_to(task)} contains {phrase}')
    return problems


if __name__ == '__main__':
    conditions = json.loads((ROOT / 'build/run_conditions.json').read_text())
    tasks = sorted(p for p in (ROOT / 'tasks').iterdir() if (p / 'task.toml').is_file())
    problems = check_conditions(conditions) + [p for task in tasks for p in check_task(task, conditions)]
    print(len(tasks), 'tasks checked,', len(problems), 'problems')
    sys.exit('\n'.join(problems) if problems else 0)
