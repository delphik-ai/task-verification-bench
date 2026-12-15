#!/usr/bin/env python3
"""Refuse to launch Level 2 arms whose conditions differ.

    python build/launch_check.py --arm naive=tasks --arm harbor=<dir> --arm engine=<dir> \\
        --jobs-dir <dir> [--task NAME ...] [--receipt check.json]

Every arm must run the same tasks under build/run_conditions.json: same model
and CLI version, same Codex settings, same time limits and resources, same
network policy, same runner files, same scorer. The only differences allowed
between arms are the findings section in front of the instruction and the
read-only drafts folder. When a check fails the script lists the differences and
exits with status 1; when all pass it prints one `harbor run` command per arm and
task. It starts nothing itself.
"""
import argparse
import hashlib
import json
import re
import shlex
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'build'))
from make_tasks import INSTRUCTION, agent_compose, agent_dockerfile  # noqa: E402
from proof_stage_task import PREAMBLE, tree_sha256  # noqa: E402

PLAIN_ARM = 'naive'
FORBIDDEN_IN_INSTRUCTION = ('_tvb_private_runs', 'artifact_path', 'at most one proof',
                            'outside these findings', 'strongest route', 'mirror')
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


def check_task(arm: str, task: Path, conditions: dict, root: Path = ROOT) -> tuple[list[str], dict]:
    """Problems in one generated task, and the facts that must match across arms."""
    problems = []
    environment = task / 'environment'

    def problem(text):
        problems.append(f'{arm}/{task.name}: {text}')

    version = conditions['agent']['codex_cli_version']
    if (environment / 'Dockerfile').read_text() != agent_dockerfile(version):
        problem('agent image differs (CLI version or install steps)')
    drafts = environment / 'drafts'
    has_drafts = drafts.is_dir() and any(drafts.iterdir())
    if has_drafts and arm == PLAIN_ARM:
        problem('the plain arm has drafts')
    if (environment / 'docker-compose.yaml').read_text() != agent_compose(sealed=True, drafts=has_drafts):
        problem('compose file differs (mounts or network settings)')
    for name, expected in conditions['agent_runner_sha256'].items():
        if sha(environment / 'runner' / name) != expected:
            problem(f'runner file differs: {name}')
    for name in ('Dockerfile', 'proxy.py'):
        if sha(environment / 'egress' / name) != sha(root / 'build/tvb_runtime/egress' / name):
            problem(f'egress sidecar file differs: {name}')
    if sha(environment / 'egress/policy.json') != conditions['network_policy_sha256']:
        problem('network policy differs')
    instruction = (task / 'instruction.md').read_text()
    if arm == PLAIN_ARM:
        if hashlib.sha256(instruction.encode()).hexdigest() != conditions['naive_instruction_sha256']:
            problem('plain instruction differs from the recorded one')
    else:
        if not instruction.endswith(INSTRUCTION):
            problem('instruction does not end with the unchanged plain instruction')
        front = instruction[:-len(INSTRUCTION)] if instruction.endswith(INSTRUCTION) else instruction
        if front and not front.startswith(PREAMBLE):
            problem('text in front of the plain instruction is not the findings section')
        if has_drafts and '/drafts/' not in front:
            problem('drafts are mounted but not described')
        for phrase in FORBIDDEN_IN_INSTRUCTION:
            if phrase in front.split('## Earlier findings')[0] or phrase in INSTRUCTION:
                problem(f'instruction contains "{phrase}"')
    for path in [task / 'task.toml', task / 'tests/test.sh', *sorted(environment.rglob('*'))]:
        if not path.is_file() or 'v1' in path.relative_to(task).parts or 'drafts' in path.relative_to(task).parts:
            continue
        text = path.read_text(errors='replace')
        for phrase in FORBIDDEN_IN_ENVIRONMENT:
            if phrase in text:
                problem(f'{path.relative_to(task)} contains {phrase}')
    config = tomllib.loads((task / 'task.toml').read_text())
    facts = {'task_toml_sha256': sha(task / 'task.toml'),
             'agent_timeout_sec': config['agent']['timeout_sec'],
             'verifier_timeout_sec': config['verifier']['timeout_sec'],
             'old_task_sha256': tree_sha256(environment / 'v1'),
             'scorer_sha256': tree_sha256(task / 'tests'),
             'runner_dockerfile_sha256': sha(environment / 'runner/Dockerfile'),
             'instruction_sha256': hashlib.sha256(instruction.encode()).hexdigest(),
             'drafts_sha256': tree_sha256(drafts) if has_drafts else None}
    return problems, facts


SAME_ACROSS_ARMS = ('task_toml_sha256', 'agent_timeout_sec', 'verifier_timeout_sec',
                    'old_task_sha256', 'scorer_sha256', 'runner_dockerfile_sha256')


def check_arms(arms: dict[str, Path], conditions: dict, only: list[str] | None = None,
               root: Path = ROOT) -> tuple[list[str], dict]:
    problems = check_conditions(conditions, root)
    names = {arm: sorted(p.name for p in folder.iterdir() if (p / 'task.toml').is_file())
             for arm, folder in arms.items()}
    if only:
        for arm in arms:
            missing = sorted(set(only) - set(names[arm]))
            if missing:
                problems.append(f'{arm}: missing tasks {missing}')
            names[arm] = [n for n in names[arm] if n in only]
    reference_arm = next(iter(arms))
    for arm in arms:
        if names[arm] != names[reference_arm]:
            problems.append(f'{arm} and {reference_arm} do not hold the same tasks')
    facts = {}
    for arm, folder in arms.items():
        for name in names[arm]:
            found, facts[(arm, name)] = check_task(arm, folder / name, conditions, root)
            problems += found
    for (arm, name), values in facts.items():
        base = facts.get((reference_arm, name))
        if base is None or arm == reference_arm:
            continue
        for key in SAME_ACROSS_ARMS:
            if values[key] != base[key]:
                problems.append(f'{name}: {key} differs between {reference_arm} and {arm}')
    receipt = {'conditions_sha256': sha(root / 'build/run_conditions.json'),
               'arms': {arm: str(folder) for arm, folder in arms.items()},
               'tasks': names.get(reference_arm, []),
               'facts': {f'{arm}/{name}': values for (arm, name), values in facts.items()}}
    return problems, receipt


def harbor_command(arm: str, folder: Path, task: str, conditions: dict, jobs_dir: Path,
                   root: Path = ROOT, agent_name: str = 'codex', model: str | None = None) -> list[str]:
    """The one launch command shape; arms differ only in the task folder and names.

    agent_name 'codex' uses the recorded Codex settings; 'claude-code' runs Harbor's Claude Code agent
    (installed in the same agent image) with the given model.
    """
    agent = conditions['agent']
    run = re.sub(r'[^a-z0-9-]', '-', f'l2-{arm}-{task}'.lower())
    command = ['harbor', 'run', '-p', str(folder), '-i', task]
    if agent_name == 'claude-code':
        command += ['-a', 'claude-code', '-m', model or 'anthropic/claude-opus-5-5']
    else:
        command += ['-a', agent['name'], '-m', model or agent['model'],
                    '--ak', f'config={root / agent["config"]}']
        for key, value in agent['kwargs'].items():
            command += ['--ak', f'{key}={value}']
    command += ['-e', conditions['environment']['type'], '--ek', f'app_name=tvb-{run}'[:60]]
    for key, value in conditions['environment']['kwargs'].items():
        command += ['--ek', f'{key}={value}']
    command += ['--job-name', run, '--jobs-dir', str(jobs_dir / arm),
                '--n-concurrent', str(conditions['run']['n_concurrent']),
                '--max-retries', str(conditions['run']['max_retries']), '--yes']
    return command


def host_harbor_version() -> str:
    return subprocess.run(['harbor', '--version'], capture_output=True, text=True).stdout.strip()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--arm', action='append', required=True, metavar='NAME=TASKS_DIR',
                        help=f'repeat per arm; the plain arm is named {PLAIN_ARM}')
    parser.add_argument('--task', action='append', help='limit to these task directory names')
    parser.add_argument('--jobs-dir', type=Path, default=Path('jobs'))
    parser.add_argument('--receipt', type=Path)
    parser.add_argument('--skip-host', action='store_true', help='do not check the installed Harbor version')
    parser.add_argument('--agent', choices=['codex', 'claude-code'], default='codex')
    parser.add_argument('--model', help='model name for the agent (default: the recorded one)')
    args = parser.parse_args()
    conditions = json.loads((ROOT / 'build/run_conditions.json').read_text())
    arms = {}
    for value in args.arm:
        name, _, folder = value.partition('=')
        arms[name] = Path(folder).resolve()
    problems, receipt = check_arms(arms, conditions, args.task)
    if not args.skip_host and host_harbor_version() != conditions['harbor_version']:
        problems.append(f'installed Harbor is not {conditions["harbor_version"]}')
    if problems:
        print('NOT READY: conditions differ', file=sys.stderr)
        for line in problems:
            print(' - ' + line, file=sys.stderr)
        raise SystemExit(1)
    commands = {f'{arm}/{task}': shlex.join(harbor_command(arm, arms[arm], task, conditions,
                                                           args.jobs_dir.resolve(), agent_name=args.agent,
                                                           model=args.model))
                for arm in arms for task in receipt['tasks']}
    receipt['commands'] = commands
    if args.receipt:
        args.receipt.write_text(json.dumps(receipt, indent=2) + '\n')
    print(f'READY: {len(arms)} arms, {len(receipt["tasks"])} tasks, conditions identical')
    print('# API keys: OPENAI_API_KEY for codex, ANTHROPIC_API_KEY for claude-code (OPENAI_BASE_URL / '
          'ANTHROPIC_BASE_URL for a proxy; add its host to build/network_policy.json and rebuild the tasks)')
    for command in commands.values():
        print(command)
