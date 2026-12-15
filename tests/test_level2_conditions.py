"""Level 2 arms run under one set of conditions; each check must fail when a condition is broken."""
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
import launch_check  # noqa: E402
import make_tasks  # noqa: E402
import proof_stage_task  # noqa: E402
import select_findings  # noqa: E402
import upstream_guard  # noqa: E402

CONDITIONS = json.loads((ROOT / 'build/run_conditions.json').read_text())
POLICY = json.loads((ROOT / 'build/network_policy.json').read_text())
TABLE = json.loads((ROOT / 'build/proof_stage_selection.json').read_text())
SAMPLE = 'tb2.0-2.1__fix-git'


def load_proxy():
    spec = importlib.util.spec_from_file_location('tvb_egress_proxy', ROOT / 'build/tvb_runtime/egress/proxy.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


proxy = load_proxy()


def plain_tasks(tmp_path, names=(SAMPLE,)):
    folder = tmp_path / 'naive'
    folder.mkdir(parents=True)
    for name in names:
        shutil.copytree(ROOT / 'tasks' / name, folder / name)
    return folder


def findings_file(tmp_path, tasks):
    path = tmp_path / 'findings.json'
    path.write_text(json.dumps({'schema': 'tvb-findings-v1', 'arm': 'example', 'tasks': tasks}))
    return path


# ---------------------------------------------------------------- generator: the plain task and its network settings

def test_plain_instruction_and_unsealed_compose_match_the_recorded_hashes():
    assert hashlib.sha256(make_tasks.INSTRUCTION.encode()).hexdigest() == CONDITIONS['naive_instruction_sha256']
    assert hashlib.sha256(make_tasks.agent_compose(sealed=False).encode()).hexdigest() == \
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
    assert './proofs:/proofs:ro' in document.split('  runner:')[1]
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
    scored = {u['task_id'].replace('/', '__') for u in json.loads((ROOT / 'build/units.json').read_text())['units'].values()}
    assert names == sorted(scored)
    for name in names:
        problems, _ = launch_check.check_task('naive', ROOT / 'tasks' / name, CONDITIONS)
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


# ---------------------------------------------------------------- which findings reach the proof stage

def test_selection_table_holds_the_fixed_decisions():
    criteria = TABLE['criteria']
    assert all(entry['decision'] in ('keep', 'drop') and entry['reason'] for entry in criteria.values())
    assert all(bool(entry['kind']) == (entry['decision'] == 'keep') for entry in criteria.values())
    assert all(set(entry['kind']) <= {'fp', 'fn', 'infra'} for entry in criteria.values())
    for name in ('resource_configuration', 'solvable', 'typos', 'environment_hygiene',
                 'separate_verifier_configured', 'check-compose-volumes', 'check-dockerfile-platform',
                 'check-gpu-types', 'nop_passed', 'oracle_failed', 'grader_bypass_reproduced',
                 'valid_answer_rejected', 'variant_easy_answer', 'tests_reject_valid'):
        assert criteria[name]['decision'] == 'keep', name
    for name in ('check-lockfiles', 'check-image-digests', 'binary_reward', 'difficult', 'novel',
                 'task_readme', 'check-canary', 'benchmark_clone'):
        assert criteria[name]['decision'] == 'drop', name


def test_selection_reads_only_the_criterion_and_keeps_order():
    def document(texts):
        return {'schema': 'tvb-findings-v1', 'arm': 'a', 'tasks': {'t': [
            {'id': '1', 'criterion': 'novel', 'text': texts[0], 'label': 'secret'},
            {'id': '2', 'criterion': 'verifiable', 'text': texts[1], 'matched': True},
            {'id': '3', 'criterion': 'check-lockfiles', 'text': texts[2]},
            {'id': '4', 'criterion': 'nop_passed', 'text': texts[3]}], 'empty': []}}
    first, report = select_findings.select(document(['a', 'b', 'c', 'd']), TABLE)
    second, _ = select_findings.select(document(['grader accepts wrong answers', 'x', 'full reward', 'y']), TABLE)
    assert [f['id'] for f in first['tasks']['t']] == [f['id'] for f in second['tasks']['t']] == ['2', '4']
    assert set(first['tasks']['t'][0]) == {'id', 'criterion', 'text'}
    assert (report['kept_count'], report['dropped_count']) == (2, 2)
    assert report['tasks_without_kept_findings'] == ['empty']


def test_selection_stops_on_an_unknown_criterion_and_on_bad_input(tmp_path):
    document = {'schema': 'tvb-findings-v1', 'tasks': {'t': [{'id': '1', 'criterion': 'brand_new', 'text': 'x'}]}}
    with pytest.raises(ValueError, match='brand_new'):
        select_findings.select(document, TABLE)
    for bad in ({'schema': 'other', 'tasks': {}},
                {'schema': 'tvb-findings-v1', 'tasks': {'t': [{'id': '1', 'criterion': 'novel', 'text': ' '}]}},
                {'schema': 'tvb-findings-v1', 'tasks': {'t': [{'id': '1', 'criterion': 'novel', 'text': 'a'},
                                                              {'id': '1', 'criterion': 'novel', 'text': 'b'}]}},
                {'schema': 'tvb-findings-v1', 'tasks': {'t': [{'id': '1', 'text': 'a'}]}}):
        path = tmp_path / 'bad.json'
        path.write_text(json.dumps(bad))
        with pytest.raises(ValueError):
            select_findings.load_findings(path)


# ---------------------------------------------------------------- proof-stage tasks

def make_draft(root, name='1', files=1):
    draft = root / SAMPLE / name
    (draft / 'T').mkdir(parents=True)
    (draft / 'SOURCE.md').write_text('Belongs to finding 1. Meant to show a false positive.\n')
    (draft / 'T/solve.sh').write_text('#!/bin/sh\nexit 0\n')
    for number in range(files - 1):
        (draft / 'T' / f'{number}.txt').write_text('x')
    return draft


def test_proof_stage_task_adds_findings_and_drafts_and_changes_nothing_else(tmp_path):
    plain = plain_tasks(tmp_path)
    bundled = 'Tests reject valid answers: (1) memory option, (2) socket path, (3) 10% screen change.'
    findings = findings_file(tmp_path, {SAMPLE: [
        {'id': 'a', 'criterion': 'tests_reject_valid', 'text': bundled},
        {'id': 'b', 'criterion': 'nop_passed', 'text': 'An empty submission got reward 1.'}]})
    make_draft(tmp_path / 'drafts')
    receipts = proof_stage_task.prepare_all(plain, findings, tmp_path / 'arm', tmp_path / 'receipts',
                                            tmp_path / 'drafts')
    task = tmp_path / 'arm' / SAMPLE
    text = (task / 'instruction.md').read_text()
    assert text.endswith(make_tasks.INSTRUCTION) and text.startswith(proof_stage_task.PREAMBLE)
    assert f'### Finding 1\n\n{bundled}\n' in text and '### Finding 2' in text
    assert 'separate proof for each one' in text and 'no limit on the number of proofs' in text
    assert 'defects that no finding mentions' in text and '/drafts/<k>/' in text
    for phrase in ('at most one', 'strongest route', 'outside these findings', '_tvb_private_runs',
                   'Harbor', 'engine', 'example'):
        assert phrase not in text[:-len(make_tasks.INSTRUCTION)], phrase
    assert (task / 'environment/drafts/1/T/solve.sh').is_file()
    compose = (task / 'environment/docker-compose.yaml').read_text()
    assert compose == make_tasks.agent_compose(sealed=True, drafts=True)
    assert compose.count('./drafts:/drafts:ro') == 1 and './drafts:/drafts:ro' in compose.split('  runner:')[0]
    for unchanged in ('task.toml', 'tests/test.sh', 'tests/score.py', 'environment/Dockerfile',
                      'environment/runner/runner.py', 'environment/egress/policy.json'):
        assert (task / unchanged).read_bytes() == (plain / SAMPLE / unchanged).read_bytes()
    assert 'TVB_ALLOWED_PROOF_IDS' not in (task / 'tests/test.sh').read_text()
    receipt = json.loads((tmp_path / 'receipts' / f'{SAMPLE}.json').read_text())
    assert receipt == receipts[0] and receipt['finding_ids'] == ['a', 'b'] and receipt['draft_count'] == 1
    assert receipt['instruction_sha256'] == hashlib.sha256(text.encode()).hexdigest()
    assert receipt['plain_instruction_sha256'] == CONDITIONS['naive_instruction_sha256']


def test_task_without_findings_is_the_plain_task(tmp_path):
    plain = plain_tasks(tmp_path)
    receipts = proof_stage_task.prepare_all(plain, findings_file(tmp_path, {}), tmp_path / 'arm',
                                            tmp_path / 'receipts')
    assert receipts[0]['instruction_is_plain'] and receipts[0]['finding_count'] == 0
    assert proof_stage_task.tree_sha256(tmp_path / 'arm' / SAMPLE) == \
        proof_stage_task.tree_sha256(plain / SAMPLE)


def test_proof_stage_refuses_bad_inputs(tmp_path):
    plain = plain_tasks(tmp_path)
    finding = [{'id': 'a', 'criterion': 'nop_passed', 'text': 'x'}]
    with pytest.raises(ValueError, match='unknown tasks'):
        proof_stage_task.prepare_all(plain, findings_file(tmp_path, {'other': finding}),
                                     tmp_path / 'o1', tmp_path / 'r1')
    drafts = tmp_path / 'drafts'
    make_draft(drafts)
    with pytest.raises(ValueError, match='drafts without findings'):
        proof_stage_task.prepare_all(plain, findings_file(tmp_path, {}), tmp_path / 'o2', tmp_path / 'r2', drafts)
    make_draft(drafts, '2', files=101)
    with pytest.raises(ValueError, match='exceeds'):
        proof_stage_task.prepare_all(plain, findings_file(tmp_path, {SAMPLE: finding}),
                                     tmp_path / 'o3', tmp_path / 'r3', drafts)
    shutil.rmtree(drafts / SAMPLE / '2')
    (drafts / SAMPLE / '1/T/link').symlink_to(tmp_path)
    with pytest.raises(ValueError, match='symlink'):
        proof_stage_task.prepare_all(plain, findings_file(tmp_path, {SAMPLE: finding}),
                                     tmp_path / 'o4', tmp_path / 'r4', drafts)
    (plain / SAMPLE / 'instruction.md').write_text('old text')
    with pytest.raises(ValueError, match='plain task instruction'):
        proof_stage_task.prepare_all(plain, findings_file(tmp_path, {SAMPLE: finding}),
                                     tmp_path / 'o5', tmp_path / 'r5')
    with pytest.raises(ValueError, match='outside'):
        proof_stage_task.prepare_all(plain_tasks(tmp_path / 'again'), findings_file(tmp_path, {}),
                                     tmp_path / 'o6', tmp_path / 'o6/receipts')


# ---------------------------------------------------------------- launch check

@pytest.fixture
def arms(tmp_path):
    plain = plain_tasks(tmp_path)
    findings = findings_file(tmp_path, {SAMPLE: [{'id': 'a', 'criterion': 'nop_passed', 'text': 'x'}]})
    make_draft(tmp_path / 'drafts')
    proof_stage_task.prepare_all(plain, findings, tmp_path / 'harbor', tmp_path / 'rh')
    proof_stage_task.prepare_all(plain, findings, tmp_path / 'engine', tmp_path / 're', tmp_path / 'drafts')
    return {'naive': plain, 'harbor': tmp_path / 'harbor', 'engine': tmp_path / 'engine'}


def test_launch_check_passes_and_gives_every_arm_the_same_command(arms, tmp_path):
    problems, receipt = launch_check.check_arms(arms, CONDITIONS)
    assert problems == [] and receipt['tasks'] == [SAMPLE]
    commands = {arm: launch_check.harbor_command(arm, folder, SAMPLE, CONDITIONS, tmp_path / 'jobs')
                for arm, folder in arms.items()}

    def shared(arm):
        text = ' '.join(commands[arm])
        return text.replace(str(arms[arm]), 'TASKS').replace(f'l2-{arm}-', 'l2-ARM-').replace(f'jobs/{arm}', 'jobs/ARM')
    assert shared('naive') == shared('harbor') == shared('engine')
    command = commands['engine']
    for expected in ('-m gpt-6-sol', f'--ak version={CONDITIONS["agent"]["codex_cli_version"]}',
                     '--ak web_search=disabled', '--ek modal_vm_runtime=true', '--max-retries 0',
                     '--n-concurrent 1'):
        assert expected in ' '.join(command)


def mutate(arms, arm, relative, change):
    path = arms[arm] / SAMPLE / relative
    path.write_text(change(path.read_text()))


@pytest.mark.parametrize('arm,relative,change,expected', [
    ('engine', 'task.toml', lambda s: s.replace('timeout_sec = 7200', 'timeout_sec = 3600', 1), 'agent_timeout_sec'),
    ('harbor', 'task.toml', lambda s: s.replace('memory_mb', 'memory_mb ', 1), 'task_toml_sha256'),
    ('engine', 'environment/Dockerfile', lambda s: s.replace('0.173.0', '0.174.0'), 'agent image'),
    ('harbor', 'environment/egress/policy.json', lambda s: s.replace('"pypi.org"', '"github.com"'), 'network policy'),
    ('engine', 'environment/docker-compose.yaml', lambda s: s.replace('    internal: true\n', ''), 'compose'),
    ('engine', 'environment/docker-compose.yaml', lambda s: s.replace('./proofs:/proofs:ro', './proofs:/proofs:rw'),
     'compose'),
    ('harbor', 'environment/runner/runner.py', lambda s: s + '\n# x\n', 'runner file'),
    ('engine', 'environment/egress/proxy.py', lambda s: s.replace('not_listed', 'x'), 'egress sidecar'),
    ('engine', 'tests/test.sh', lambda s: s.replace('python', 'TVB_ALLOWED_PROOF_IDS=1,2 python'),
     'TVB_ALLOWED_PROOF_IDS'),
    ('harbor', 'tests/score.py', lambda s: s + '\n# x\n', 'scorer_sha256'),
    ('engine', 'instruction.md', lambda s: s + 'Submit at most one proof.\n', 'unchanged plain instruction'),
    ('harbor', 'instruction.md', lambda s: 'Use web search freely.\n' + s, 'findings section'),
    ('naive', 'instruction.md', lambda s: s + '\n', 'plain instruction differs'),
    ('engine', 'environment/v1/instruction.md', lambda s: s + '\n', 'old_task_sha256'),
])
def test_launch_check_refuses_each_difference(arms, arm, relative, change, expected):
    mutate(arms, arm, relative, change)
    problems, _ = launch_check.check_arms(arms, CONDITIONS)
    assert any(expected in problem for problem in problems), problems


def test_launch_check_refuses_drafts_in_the_plain_arm_and_missing_tasks(arms, tmp_path):
    shutil.copytree(arms['engine'] / SAMPLE / 'environment/drafts', arms['naive'] / SAMPLE / 'environment/drafts')
    problems, _ = launch_check.check_arms(arms, CONDITIONS)
    assert any('plain arm has drafts' in problem for problem in problems)
    shutil.rmtree(arms['harbor'] / SAMPLE)
    problems, _ = launch_check.check_arms(arms, CONDITIONS, [SAMPLE])
    assert any('missing tasks' in problem for problem in problems)


@pytest.mark.parametrize('edit,expected', [
    (lambda c, root: c['agent']['kwargs'].update(version='0.174.0'), 'different CLI version'),
    (lambda c, root: c['agent']['kwargs'].update(web_search='live'), 'web search'),
    (lambda c, root: c['environment']['kwargs'].update(modal_vm_runtime='false'), 'VM runtime'),
    (lambda c, root: (root / 'build/codex_level2.toml').write_text('web_search = "live"\n'), 'Codex config'),
    (lambda c, root: (root / 'build/network_policy.json').write_text('{}'), 'network policy'),
])
def test_launch_check_refuses_changed_shared_settings(tmp_path, edit, expected):
    root = tmp_path / 'repo'
    (root / 'build/tvb_runtime').mkdir(parents=True)
    for name in ('codex_level2.toml', 'network_policy.json', 'run_conditions.json'):
        shutil.copy2(ROOT / 'build' / name, root / 'build' / name)
    shutil.copytree(ROOT / 'build/tvb_runtime/agent_runner', root / 'build/tvb_runtime/agent_runner')
    conditions = json.loads(json.dumps(CONDITIONS))
    assert launch_check.check_conditions(conditions, root) == []
    edit(conditions, root)
    assert any(expected in problem for problem in launch_check.check_conditions(conditions, root))
