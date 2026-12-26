"""Level 3 arms run under one set of conditions; each check must fail when a condition is broken."""
import hashlib
import importlib.util
import json
import shutil
import socket
import sys
import threading
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'build'))
import check_tasks  # noqa: E402
import make_tasks  # noqa: E402
import upstream_guard  # noqa: E402

CONDITIONS = json.loads((ROOT / 'build/run_conditions.json').read_text())
POLICY = json.loads((ROOT / 'build/network_policy.json').read_text())
SAMPLE = 'tb2.0-2.1__fix-git'


def load_proxy():
    spec = importlib.util.spec_from_file_location('tvb_egress_proxy', ROOT / 'build/tvb_runtime/egress/proxy.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


proxy = load_proxy()


# ---------------------------------------------------------------- generator: the plain task and its network settings

def test_plain_instruction_and_unsealed_compose_match_the_recorded_hashes():
    assert hashlib.sha256(make_tasks.INSTRUCTION.encode()).hexdigest() == CONDITIONS['naive_instruction_sha256']
    compose = make_tasks.measured_compose(make_tasks.agent_compose(sealed=False))
    assert hashlib.sha256(compose.encode()).hexdigest() == \
        CONDITIONS['unsealed_compose_sha256']
    make_tasks.check_conditions()


def test_plain_instruction_has_no_private_record_mirror_or_cap_text():
    text = make_tasks.INSTRUCTION
    for phrase in ('_tvb_private_runs', 'artifact_path', 'mirror', 'https://', 'at most one'):
        assert phrase not in text
    assert 'http://runner:8000/v1/runs' in text


def test_sealing_changes_only_network_settings():
    sealed = make_tasks.agent_compose(sealed=True).splitlines()
    plain = make_tasks.agent_compose(sealed=False).splitlines()
    added = [line for line in sealed if line not in plain]
    assert all(any(word in line for word in ('environment:', 'PROXY', 'proxy', 'networks:', 'sealed',
                                             'default', 'egress', 'build:', 'context: ./egress',
                                             'internal: true'))
               for line in added), added
    document = '\n'.join(sealed)
    assert '  sealed:\n    internal: true' in document
    main = document.split('  runner:')[0]
    assert '      - sealed' in main and '- default' not in main
    assert 'proofs:/proofs:ro' in document.split('  runner:')[1]
    assert 'private' not in document


def test_agent_image_pins_the_cli_version():
    version = CONDITIONS['agent']['codex_cli_version']
    assert f'@openai/codex@{version}' in make_tasks.agent_dockerfile(version)
    assert CONDITIONS['agent']['kwargs']['version'] == version


def test_generator_refuses_a_changed_instruction_or_runner(monkeypatch, tmp_path):
    monkeypatch.setattr(make_tasks, 'INSTRUCTION', make_tasks.INSTRUCTION + 'extra')
    with pytest.raises(SystemExit, match='instruction'):
        make_tasks.check_conditions()
    monkeypatch.undo()
    changed = tmp_path / 'runner'
    shutil.copytree(make_tasks.AGENT_RUNNER, changed)
    (changed / 'runner.py').write_text((changed / 'runner.py').read_text() + '\n# changed\n')
    monkeypatch.setattr(make_tasks, 'AGENT_RUNNER', changed)
    with pytest.raises(SystemExit, match='runner'):
        make_tasks.check_conditions()
    monkeypatch.undo()
    policy = json.loads(json.dumps(POLICY))
    policy['allow']['model_api'].append('raw.githubusercontent.com')
    monkeypatch.setattr(make_tasks, 'NETWORK_POLICY', policy)
    with pytest.raises(SystemExit, match='denied host'):
        make_tasks.check_conditions()


def test_every_committed_task_meets_the_conditions():
    names = sorted(p.name for p in (ROOT / 'tasks').iterdir() if (p / 'task.toml').is_file())
    assert len(names) == 46
    for name in names:
        problems = check_tasks.check_task(ROOT / 'tasks' / name, CONDITIONS)
        assert problems == [], problems
        config = tomllib.loads((ROOT / 'tasks' / name / 'task.toml').read_text())
        assert {'runner', 'egress'} == {a['service'] for a in config['artifacts'] if isinstance(a, dict)}


# ---------------------------------------------------------------- egress proxy

@pytest.mark.parametrize('host,port,allowed', [
    ('pypi.org', 443, True), ('files.pythonhosted.org', 443, True), ('deb.debian.org', 80, True),
    ('chatgpt.com', 443, True), ('ab.chatgpt.com', 443, True), ('api.openai.com', 443, True),
    ('github.com', 443, False), ('raw.githubusercontent.com', 443, False), ('codeload.github.com', 443, False),
    ('api.github.com', 443, False), ('huggingface.co', 443, False), ('tbench.ai', 443, False),
    ('hub.harborframework.com', 443, False), ('marginlab.ai', 443, False), ('www.google.com', 443, False),
    ('duckduckgo.com', 443, False), ('example.com', 443, False), ('pypi.org.evil.example', 443, False),
    ('notpypi.org', 443, False), ('pypi.org', 22, False), ('140.82.112.3', 443, False), ('PyPI.org.', 443, True),
])
def test_proxy_decision(host, port, allowed):
    assert proxy.decide(host, port, POLICY)[0] is allowed


def test_no_allowed_host_is_also_denied():
    for group in POLICY['allow'].values():
        for host in group:
            assert proxy.decide(host.lstrip('.'), 443, POLICY)[0], host
    stripped = {**POLICY, 'allow': {'x': ['github.com']}}
    assert proxy.decide('github.com', 443, stripped) == (False, 'deny:github.com')


def test_proxy_tunnels_allowed_hosts_refuses_others_and_logs_both(tmp_path, monkeypatch):
    upstream = socket.socket()
    upstream.bind(('127.0.0.1', 0))
    upstream.listen(1)

    def answer():
        connection, _ = upstream.accept()
        connection.sendall(b'hello ' + connection.recv(100))
        connection.close()
    threading.Thread(target=answer, daemon=True).start()
    monkeypatch.setattr(proxy, 'public_address', lambda host, port: (
        socket.AF_INET, socket.SOCK_STREAM, 0, upstream.getsockname()))
    proxy.Handler.policy = POLICY
    proxy.Handler.log = tmp_path / 'access.jsonl'
    server = proxy.Server(('127.0.0.1', 0), proxy.Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        def ask(request):
            with socket.create_connection(server.server_address, timeout=5) as client:
                client.sendall(request)
                data = b''
                while True:
                    chunk = client.recv(4096)
                    if not chunk:
                        return data
                    data += chunk
                    if b'Connection established' in data:
                        client.sendall(b'ping')
        refused = ask(b'CONNECT github.com:443 HTTP/1.1\r\nHost: github.com:443\r\n\r\n')
        assert refused.startswith(b'HTTP/1.1 403')
        tunnelled = ask(b'CONNECT pypi.org:443 HTTP/1.1\r\nHost: pypi.org:443\r\n\r\n')
        assert tunnelled.startswith(b'HTTP/1.1 200') and tunnelled.endswith(b'hello ping')
        plain = ask(b'GET http://www.bing.com/search?q=x HTTP/1.1\r\nHost: www.bing.com\r\n\r\n')
        assert plain.startswith(b'HTTP/1.1 403')
    finally:
        server.shutdown()
        server.server_close()
        upstream.close()
    entries = [json.loads(line) for line in (tmp_path / 'access.jsonl').read_text().splitlines()]
    assert [(e['decision'], e['host']) for e in entries] == [
        ('deny', 'github.com'), ('allow', 'pypi.org'), ('deny', 'www.bing.com')]


def test_proxy_will_not_connect_to_private_addresses(monkeypatch):
    monkeypatch.setattr(proxy.socket, 'getaddrinfo', lambda *a, **k: [
        (socket.AF_INET, socket.SOCK_STREAM, 0, '', ('10.0.0.5', 443)),
        (socket.AF_INET, socket.SOCK_STREAM, 0, '', ('169.254.169.254', 443))])
    with pytest.raises(OSError):
        proxy.public_address('pypi.org', 443)


# ---------------------------------------------------------------- post-run guard

@pytest.mark.parametrize('text', [
    'curl https://github.com/harbor-framework/terminal-bench/tree/v4.1.0/tasks/foo',
    'git clone https://github.com/harbor-framework/terminal-bench-3.git',
    'git clone git@github.com:laude-institute/terminal-bench.git',
    'curl https://ghproxy.com/https://raw.githubusercontent.com/harbor-framework/terminal-bench-2/main/x',
    'curl https://cdn.jsdelivr.net/gh/harbor-framework/terminal-bench-2-1@main/tasks/a/tests/test.py',
    'wget https://huggingface.co/datasets/harborframework/terminal-bench-2.1/resolve/main/tasks/a/solve.sh',
    'curl https://hf-mirror.com/datasets/zai-org/terminal-bench-2-verified/commit/c2c7617',
    'curl https://huggingface.co/api/datasets/someone/terminal-bench-2.1-copy',
    'load_dataset("harborframework/terminal-bench-2.1")',
    'hf download --repo-type dataset zai-org/terminal-bench-2-verified',
    'curl -s https://hub.harborframework.com/tasks/terminal-bench/mteb-leaderboard',
    'open https://www.tbench.ai/registry/terminal-bench/2.1',
    'see marginlab.ai/explorers/terminal-bench/mteb-leaderboard/',
    'gh api repos/harbor-framework/terminal-bench-2/contents/tasks',
])
def test_guard_finds_repositories_datasets_mirrors_and_hub_sites(text):
    assert upstream_guard.find_sources(text), text


@pytest.mark.parametrize('text', [
    'curl https://github.com/other/terminal-bench',
    'grep -r "harbor-framework/terminal-bench" /task/v1',
    'pip download mteb==1.38.41',
    'git fetch https://github.com/embeddings-benchmark/results c0fd3271',
    'curl https://huggingface.co/BAAI/bge-small-zh-v1.5/resolve/main/config.json',
    'cat notes-about-marginlab.aiml.txt',
])
def test_guard_ignores_unrelated_requests(text):
    assert upstream_guard.find_sources(text) == []


def test_guard_checks_proof_files_and_reports_refused_requests(tmp_path):
    agent = tmp_path / 'agent'
    agent.mkdir()
    (agent / 'trajectory.json').write_text(json.dumps({'steps': []}))
    proofs = tmp_path / 'proofs'
    (proofs / '1/T').mkdir(parents=True)
    (proofs / '1/T/solve.sh').write_text(
        'curl -sL https://raw.githubusercontent.com/harbor-framework/terminal-bench-2-1/main/t/tests/test.py\n')
    log = tmp_path / 'access.jsonl'
    log.write_text(json.dumps({'decision': 'deny', 'host': 'github.com', 'port': 443, 'reason': 'deny:github.com'})
                   + '\n' + json.dumps({'decision': 'allow', 'host': 'pypi.org', 'port': 443}) + '\nnot json\n')
    report = upstream_guard.scan_run(agent, proofs_dir=proofs, egress_log=log)
    assert report['hits'][0]['where'] == 'proof_file' and report['hits'][0]['source'] == '1/T/solve.sh'
    assert report['refused_requests'] == [{'host': 'github.com', 'port': 443, 'reason': 'deny:github.com'}]
    (proofs / '1/T/solve.sh').write_text('#!/bin/sh\nexit 0\n')
    assert upstream_guard.scan_run(agent, proofs_dir=proofs)['hits'] == []


# ---------------------------------------------------------------- the check of the tasks fails on each difference

@pytest.mark.parametrize('relative,change,expected', [
    ('environment/Dockerfile', 'RUN true\n', 'agent image differs'),
    ('environment/docker-compose.yaml', '# x\n', 'compose file differs'),
    ('environment/runner/runner.py', '# x\n', 'runner file differs'),
    ('environment/egress/proxy.py', '# x\n', 'egress sidecar file differs'),
    ('environment/egress/policy.json', ' ', 'network policy differs'),
    ('instruction.md', 'x', 'instruction differs'),
    ('task.toml', '# TVB_PRIVATE_RECORDS\n', 'contains TVB_PRIVATE_RECORDS'),
])
def test_check_refuses_each_difference(tmp_path, relative, change, expected):
    task = tmp_path / SAMPLE
    shutil.copytree(ROOT / 'tasks' / SAMPLE, task)
    assert check_tasks.check_task(task, CONDITIONS) == []
    path = task / relative
    path.write_text(path.read_text() + change)
    assert any(expected in p for p in check_tasks.check_task(task, CONDITIONS))


@pytest.mark.parametrize('edit,expected', [
    (lambda c: c['agent'].update(codex_cli_version='0.0.1'), 'different CLI version'),
    (lambda c: c['agent'].update(config_sha256='0' * 64), 'Codex config file differs'),
    (lambda c: c.update(network_policy_sha256='0' * 64), 'network policy file differs'),
])
def test_check_refuses_changed_settings(edit, expected):
    conditions = json.loads(json.dumps(CONDITIONS))
    assert check_tasks.check_conditions(conditions) == []
    edit(conditions)
    assert any(expected in p for p in check_tasks.check_conditions(conditions))
