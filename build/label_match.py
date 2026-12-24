"""Label judge: does a mechanically passing proof demonstrate the labelled defect?

The test gate decides which unit a proof can be credited to from the tests whose
outcome changed. This step asks one question per label of that unit: is the
defect the proof shows the labelled one (the same root cause)? The prompt is
modelled on the frozen Level 1 label judge and is fixed: its template hash is
recorded below and checked by the tests. A label counts only when the judge
says so and quotes a piece of the material that is really there.

The judge sees, in the prompt itself: the labels of the unit (defect type,
description, maintainers' fix summary), the proof's claim without its optional
label hint, the proof's files, and for every replay its version, stage, reward,
per-test outcomes and the end of the verifier output. It is not told which
agent wrote the proof and it is given no path into the run records.
"""
import hashlib
import json
import os
import re
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

from label_adjudication import run_outcomes
from semantic_evidence import atomic_json, digest

ROOT = Path(__file__).resolve().parents[1]
QUESTION_VERSION = 'label-match-v1-votes3'
FILE_CHARS = 20_000
FILES_CHARS = 120_000
STDOUT_TAIL_CHARS = 6_000
DETAIL_CHARS = 600
FAILED_ROWS = 40
SCHEMA = {'type': 'object', 'additionalProperties': False, 'required': ['labels'],
          'properties': {'labels': {'type': 'array', 'items': {
              'type': 'object', 'additionalProperties': False,
              'required': ['index', 'demonstrated', 'quote', 'why'],
              'properties': {'index': {'type': 'integer'}, 'demonstrated': {'type': 'boolean'},
                             'quote': {'type': 'string'}, 'why': {'type': 'string'}}}}}}

TEMPLATE = """You are checking whether an executable proof submitted against one task demonstrates defects that the task's maintainers later fixed.
You are given (A) the defects the maintainers fixed and (B) the proof: its claim, its files, and the outcomes of replaying it on the old task (v1) and on the fixed task (v2).
Decide for each defect in (A) whether (B) demonstrates THAT defect: the same root cause, meaning the same thing wrong
with the same part of the task, so that the fix the maintainers made is the fix the proof calls for.
Different wording or another severity is fine. These are NOT matches: the same test or the same file
affected for a different reason; the same symptom with a different cause (for example the proof gets full reward from
the old verifier and is rejected by the fixed one, the maintainers fixed a specific cause, and the proof uses another
weakness or none); a different weakness that happens to change the outcome of the same test; a passing mention
that the proof does not act on.
Do not use any knowledge of the task from elsewhere: judge only from (B). Do not open files or run commands.

Task: {task}

(A) Defects the maintainers fixed:
{numbered}

(B) The proof and its replays:
{material}

Reply with only a JSON object:
{{"labels": [{{"index": <number from A>, "demonstrated": true|false,
  "quote": "<a short piece of B that shows it, from the proof's files, its claim or the replay output, copied exactly; empty when not demonstrated>",
  "why": "<one sentence>"}}]}}
with one entry for every number in (A)."""
TEMPLATE_SHA256 = '88d597c34de9ea87e2d4a015d38223b2d08d50bb051af6cdb3aa404d2c871384'  # fixed on 2026-12-06, before any saved run was judged


def template_sha256() -> str:
    return hashlib.sha256(TEMPLATE.encode()).hexdigest()


def load_labels() -> dict:
    """Description, defect type and fix summary of every scored label."""
    table = json.loads((ROOT / 'build/label_tests.json').read_text())['labels']
    out = {}
    for path in sorted((ROOT / 'labels').glob('tb*.json')):
        for task in json.loads(path.read_text())['tasks']:
            for label in task['labels']:
                if label['id'] in table:
                    out[label['id']] = {'defect_type': label['defect_type'],
                                        'description': label['description'],
                                        'fix_summary': table[label['id']]['fix_summary']}
    return out


def _proof_files(proof_dir: Path) -> str:
    claim_path = proof_dir / 'claim.json'
    try:
        claim = json.loads(claim_path.read_text())
        claim.pop('label_hint', None)  # provenance only; it must not steer the judge
        claim_text = json.dumps(claim, ensure_ascii=False, indent=1)
    except (OSError, ValueError):
        claim_text = '(unreadable claim)'
    parts = ['--- claim.json ---', claim_text]
    used = 0
    for variant in ('T', 'T_prime'):
        root = proof_dir / variant
        if not root.is_dir():
            continue
        for path in sorted(p for p in root.rglob('*') if p.is_file() and not p.is_symlink()):
            name = f'{variant}/{path.relative_to(root).as_posix()}'
            data = path.read_bytes()
            if b'\0' in data[:4096]:
                parts.append(f'--- {name} --- (binary, {len(data)} bytes)')
                continue
            text = data.decode('utf-8', errors='replace')
            room = min(FILE_CHARS, FILES_CHARS - used)
            if room <= 0:
                parts.append(f'--- {name} --- (not shown: size limit of the material reached)')
                continue
            shown = text[:room]
            used += len(shown)
            parts.append(f'--- {name} ---' + ('' if len(shown) == len(text)
                                               else f' (first {len(shown)} of {len(text)} characters)'))
            parts.append(shown)
    return '\n'.join(parts)


def _replay(score_dir: Path, name: str, run: dict, task_id: str) -> str:
    lines = [f'--- replay {name}: version {run.get("version")}, stage {run.get("stage")}, '
             f'reward {run.get("reward")}' + (', timed out' if run.get('timed_out') else '') + ' ---']
    records = run_outcomes(score_dir, run, task_id)
    counts = {'passed': 0, 'failed': 0, 'skipped': 0}
    failed = []
    for test, rows in sorted(records.items()):
        states = {row['status'] for row in rows}
        state = 'failed' if 'failed' in states else ('skipped' if 'skipped' in states else 'passed')
        counts[state] += 1
        if state != 'passed':
            detail = next((str(row.get('detail') or '') for row in rows if row['status'] == state), '')
            failed.append(f'{state.upper()} {test}' + (f': {" ".join(detail.split())[-DETAIL_CHARS:]}' if detail.strip() else ''))
    lines.append(f'tests reported: {counts["passed"]} passed, {counts["failed"]} failed, {counts["skipped"]} skipped')
    lines += failed[:FAILED_ROWS]
    if len(failed) > FAILED_ROWS:
        lines.append(f'({len(failed) - FAILED_ROWS} more not passed)')
    stdout = score_dir / 'runs' / str(run.get('run_id')) / 'verifier' / 'test-stdout.txt'
    if stdout.is_file():
        lines.append('end of the verifier output:')
        lines.append(stdout.read_text(errors='replace')[-STDOUT_TAIL_CHARS:])
    elif run.get('log'):
        lines.append('end of the run log:')
        lines.append(str(run['log'])[-STDOUT_TAIL_CHARS:])
    return '\n'.join(lines)


def proof_runs(proof: dict, condition: str) -> list[tuple[str, dict]]:
    """The replays the matched credit condition was read from, in a fixed order."""
    if condition == 'fn_instruction':
        names = ('T_v1', 'T_prime_v1', 'T_prime_v2')
        return [(f'{name[:-3]} on {name[-2:]}', proof[name]) for name in names if isinstance(proof.get(name), dict)]
    if condition == 'fn_verifier':
        old = proof.get('T_v1') or proof.get('v1')
        new = proof.get('T_v2') or proof.get('v2')
        # an environment proof read as a verifier-fix proof: the run that decides each version
        if isinstance(old, list):old = next((run for run in old if isinstance(run, dict) and run.get('reward', 0) < 1), old[0] if old else None)
        if isinstance(new, list):new = next((run for run in new if isinstance(run, dict) and run.get('reward') != 1), new[0] if new else None)
        return [(f'T on {version}', run) for version, run in (('v1', old), ('v2', new)) if isinstance(run, dict)]
    out = []
    for version in ('v1', 'v2'):
        runs = proof.get(version) or proof.get(f'T_{version}')  # a false-negative proof read as an environment proof
        runs = runs if isinstance(runs, list) else [runs]
        for index, run in enumerate(r for r in runs if isinstance(r, dict)):
            out.append((f'T on {version}' + (f' (repeat {index + 1})' if len(runs) > 1 else ''), run))
    return out


def build_material(score_dir: Path, proof_dir: Path, proof: dict, condition: str, task_id: str) -> str:
    parts = [_proof_files(proof_dir)]
    parts += [_replay(score_dir, name, run, task_id) for name, run in proof_runs(proof, condition)]
    return '\n\n'.join(parts)


def match_prompt(task_id: str, labels: list[dict], material: str) -> str:
    numbered = '\n'.join(f"{i + 1}. ({l['defect_type']}) {l['description']} Fix by the maintainers: {l.get('fix_summary') or ''}"
                         for i, l in enumerate(labels))
    return TEMPLATE.format(task=task_id, numbered=numbered, material=material)


VOTES = 3


def quote_found(quote: str, material: str) -> bool:
    """A match needs the proof's own words: the quote has to occur in the material."""
    said = ' '.join(material.split())
    flat = ' '.join(str(quote or '').split())
    return bool(flat) and (flat in said or flat in said.replace('\\"', '"'))


def read_answer(answer: dict, label_ids: list[str], material: str) -> dict:
    rows = {a.get('index'): a for a in answer.get('labels') or [] if isinstance(a, dict)}
    out = {}
    for index, label_id in enumerate(label_ids, 1):
        a = rows.get(index) or {}
        found = quote_found(a.get('quote'), material)
        out[label_id] = {'demonstrated': bool(a.get('demonstrated')) and found,
                         'claimed': bool(a.get('demonstrated')), 'quote_found': found,
                         'quote': ' '.join(str(a.get('quote') or '').split()), 'why': a.get('why')}
    return out


def _saved(folder: Path) -> bool:
    """A usable saved answer (a failed call leaves an empty file)."""
    try:
        return isinstance(json.loads((folder / 'model-answer.json').read_text()), dict)
    except (OSError, ValueError):
        return False


def ask_api(prompt: str, schema_doc: dict) -> dict:
    """The same question to the same model over the OpenAI API, for a machine without the Codex CLI."""
    body = {'model': 'gpt-6-sol', 'input': prompt, 'store': False, 'reasoning': {'effort': 'medium'},
            'text': {'format': {'type': 'json_schema', 'name': 'labels', 'strict': True, 'schema': schema_doc}}}
    request = urllib.request.Request('https://api.openai.com/v1/responses', data=json.dumps(body).encode(), headers={
        'Content-Type': 'application/json', 'Authorization': 'Bearer ' + os.environ['OPENAI_API_KEY']})
    for attempt in range(6):
        try:
            with urllib.request.urlopen(request, timeout=900) as response:
                output = json.load(response)['output']
            return json.loads(''.join(p.get('text', '') for o in output if o['type'] == 'message' for p in o['content']))
        except urllib.error.HTTPError as error:
            if error.code in (400, 401, 403, 404):
                raise RuntimeError(f'label judge failed: {error.code}') from error
        except (OSError, ValueError):
            pass
        time.sleep(min(60, 4 * 2 ** attempt))
    raise RuntimeError('label judge gave no answer')


def _ask(target: Path, prompt: str, codex, codex_slot, schema_doc: dict | None = None) -> dict:
    """One judge call saved under target; an answer already saved there is reused."""
    unbound = target / 'model-answer.json'
    if _saved(target):
        return json.loads(unbound.read_text())
    if not codex:
        raise RuntimeError('Codex executable not found; set TVB_CODEX_BIN')
    target.mkdir(parents=True, exist_ok=True)
    schema = target / 'schema.json'
    atomic_json(schema, schema_doc or SCHEMA)
    (target / 'prompt.txt').write_text(prompt + '\n')
    if codex == 'api':
        atomic_json(unbound, ask_api(prompt, schema_doc or SCHEMA))
        return json.loads(unbound.read_text())
    cmd = [str(codex), 'exec', '--model', 'gpt-6-sol', '--config', 'daybreak=true', '--sandbox', 'read-only',
           '--skip-git-repo-check', '--output-schema', str(schema), '-o', str(unbound), '-']
    env = os.environ.copy()
    env['CODEX_HOME'] = os.environ.get('TVB_CODEX_HOME', str(Path.home() / '.codex'))
    with codex_slot() as slot:
        atomic_json(target / 'slot.json', {'slot': slot, 'pid': os.getpid()})
        with (target / 'codex.stdout').open('w') as stdout, (target / 'codex.stderr').open('w') as stderr:
            # The prompt holds everything the judge may use; it runs in an empty folder.
            workdir = target / 'empty'
            workdir.mkdir(exist_ok=True)
            done = subprocess.run(cmd, cwd=workdir, env=env, input=prompt, text=True,
                                  stdout=stdout, stderr=stderr, timeout=1800)
    if done.returncode:
        raise RuntimeError(f'label judge failed: {done.returncode}')
    return json.loads(unbound.read_text())


def label_match(score_dir: Path, proof_dir: Path, proof: dict, condition: str, task_id: str,
                unit: dict, labels: dict, codex, codex_slot, offline: bool = False) -> dict:
    """The label judge for one (unit, proof) pair: the same prompt asked three times.

    The quote check is applied to each answer, then the answers are counted: a
    label is demonstrated on two or more of the three. The verdict is bound to
    the prompt bytes; saved answers are reused only for the same prompt.
    """
    label_ids = list(unit['label_ids'])
    material = build_material(score_dir, proof_dir, proof, condition, task_id)
    prompt = match_prompt(task_id, [labels[lid] for lid in label_ids], material)
    key = hashlib.sha256(prompt.encode()).hexdigest()
    target = score_dir / 'label-match' / key
    folders = [target] + [target / f'vote-{n}' for n in range(2, VOTES + 1)]
    binding = {'question_version': QUESTION_VERSION, 'template_sha256': template_sha256(),
               'prompt_sha256': key, 'label_ids': label_ids}
    if offline and not all(_saved(folder) for folder in folders):
        return {'status': 'pending_missing_label_match', 'binding': binding,
                'votes_saved': sum(_saved(folder) for folder in folders)}
    votes = [read_answer(_ask(folder, prompt, codex, codex_slot), label_ids, material) for folder in folders]
    merged = {}
    for label_id in label_ids:
        yes = sum(vote[label_id]['demonstrated'] for vote in votes)
        shown = next((vote[label_id] for vote in votes if vote[label_id]['demonstrated']), votes[0][label_id])
        merged[label_id] = {'demonstrated': yes * 2 > VOTES, 'votes': [vote[label_id]['demonstrated'] for vote in votes],
                            'claimed': [vote[label_id]['claimed'] for vote in votes],
                            'quote_found': [vote[label_id]['quote_found'] for vote in votes],
                            'quote': shown['quote'], 'why': shown['why']}
    return {'status': 'bound_label_match_votes', 'binding': binding, 'labels': merged,
            'provenance': {'source': 'host_label_judge', 'model': 'gpt-6-sol',
                           'response_sha256': [digest(folder / 'model-answer.json') for folder in folders]}}
