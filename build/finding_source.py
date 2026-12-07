"""Finding-source check: a proof-stage arm is credited only for defects its findings state.

A proof stage turns the findings of an earlier review into proofs. A label
counts for such an arm only when at least one of the findings the proof stage
was given states the labelled defect. An arm without input findings (a review
that finds and proves in one session) is not checked.

The judge reads one finding at a time against the labels the run was about to
be credited with. The prompt is the frozen Level 1 label judge, unchanged: its
template hash is recorded below and checked by the tests. Each (finding,
labels) prompt is asked three times; an answer needs a quote found in the
finding, and a finding states a label on two or more answers.
"""
import hashlib
import json
from pathlib import Path

import label_match
from semantic_evidence import digest

QUESTION_VERSION = 'finding-source-v1-votes3'
VOTES = 3
REASON = 'no_matching_finding'
SCHEMA = {'type': 'object', 'additionalProperties': False, 'required': ['task', 'labels'],
          'properties': {'task': {'type': 'string'}, 'labels': {'type': 'array', 'items': {
              'type': 'object', 'additionalProperties': False,
              'required': ['index', 'detected', 'quote', 'why'],
              'properties': {'index': {'type': 'integer'}, 'detected': {'type': 'boolean'},
                             'quote': {'type': 'string'}, 'why': {'type': 'string'}}}}}}

TEMPLATE = """You are checking whether an audit of one task surfaced defects that the task's maintainers later fixed.
You are given (A) the defects the maintainers fixed and (B) everything the audit said about the task.
Decide for each defect in (A) whether (B) reports THAT defect: the same root cause, meaning the same thing wrong
with the same part of the task, so that the fix the maintainers made is the fix the audit's statement calls for.
Different wording or another severity is fine. These are NOT matches: the same rubric criterion or the same file
flagged for a different reason; the same symptom with a different cause (for example the audit says the reference
solution fails, the maintainers fixed a specific cause, and the audit names another cause or none); a passing mention
that the audit does not present as something wrong; a cell listed as "not measured".
Do not use any knowledge of the task from elsewhere: judge only from (B).

Task: {task}

(A) Defects the maintainers fixed:
{numbered}

(B) What the audit said:
{said}

Reply with only a JSON object:
{{"task": "{task}", "labels": [{{"index": <number from A>, "detected": true|false,
  "quote": "<the sentence from B that reports it, copied exactly; empty when not detected>",
  "why": "<one sentence>"}}]}}
with one entry for every number in (A)."""
TEMPLATE_SHA256 = '5b5c17569fd2c690a7f5b1ac53fbae936e16dc7a1b0beba9f48255c99f10f469'  # the Level 1 label judge prompt, unchanged


def template_sha256() -> str:
    return hashlib.sha256(TEMPLATE.encode()).hexdigest()


def block(finding: dict) -> str:
    return f"[finding {finding['id']} {finding['criterion']}] {finding['text']}"


def match_prompt(task: str, labels: list[dict], said: str) -> str:
    numbered = '\n'.join(f"{i + 1}. ({l['defect_type']}) {l['description']} Fix by the maintainers: {l.get('fix_summary') or ''}"
                         for i, l in enumerate(labels))
    return TEMPLATE.format(task=task, numbered=numbered, said=said)


def load_findings(path: Path, task_name: str) -> list[dict]:
    """The findings one task's proof stage was given: `{"tasks": {<task folder>: [{"id", "criterion", "text"}]}}`."""
    return list(json.loads(Path(path).read_text())['tasks'].get(task_name, []))


def read_answer(answer: dict, label_ids: list[str], said: str) -> dict:
    rows = {a.get('index'): a for a in answer.get('labels') or [] if isinstance(a, dict)}
    out = {}
    for index, label_id in enumerate(label_ids, 1):
        a = rows.get(index) or {}
        found = label_match.quote_found(a.get('quote'), said)
        out[label_id] = {'detected': bool(a.get('detected')) and found, 'claimed': bool(a.get('detected')),
                         'quote_found': found, 'quote': ' '.join(str(a.get('quote') or '').split()), 'why': a.get('why')}
    return out


def finding_source(score_dir: Path, task_name: str, label_ids: list[str], labels: dict, findings: list[dict],
                   codex, codex_slot, offline: bool = False) -> dict:
    """For each label, the input findings that state it. Verdicts are bound to the prompt bytes."""
    label_ids = sorted(label_ids)
    out = {'status': 'bound_finding_source', 'question_version': QUESTION_VERSION, 'template_sha256': template_sha256(),
           'labels': {lid: {'findings': [], 'credited': False} for lid in label_ids}, 'judged_findings': []}
    missing = 0
    for finding in findings:
        said = block(finding)
        prompt = match_prompt(task_name, [labels[lid] for lid in label_ids], said)
        key = hashlib.sha256(prompt.encode()).hexdigest()
        target = score_dir / 'finding-source' / key
        folders = [target] + [target / f'vote-{n}' for n in range(2, VOTES + 1)]
        if offline and not all(label_match._saved(folder) for folder in folders):
            missing += 1
            continue
        votes = [read_answer(label_match._ask(folder, prompt, codex, codex_slot, SCHEMA), label_ids, said) for folder in folders]
        out['judged_findings'].append({'id': finding['id'], 'prompt_sha256': key,
                                       'response_sha256': [digest(folder / 'model-answer.json') for folder in folders]})
        for lid in label_ids:
            yes = [vote[lid]['detected'] for vote in votes]
            if sum(yes) * 2 > VOTES:
                shown = next(vote[lid] for vote in votes if vote[lid]['detected'])
                out['labels'][lid]['findings'].append({'id': finding['id'], 'criterion': finding['criterion'], 'text': finding['text'],
                                                       'votes': yes, 'quote': shown['quote'], 'why': shown['why']})
            elif any(yes):
                out['labels'][lid].setdefault('minority', []).append({'id': finding['id'], 'votes': yes})
    if missing:
        return {'status': 'pending_missing_finding_source', 'missing_findings': missing}
    for row in out['labels'].values():
        row['credited'] = bool(row['findings'])
        if not row['credited']:
            row['reason'] = REASON
    return out
