#!/usr/bin/env python3
"""Shared parts of the converters that write findings files (harbor_findings.py, engine_findings.py).

A converter turns the output of an earlier review into one findings file (schema
`tvb-findings-v1`, see build/select_findings.py) and, when asked, a drafts folder in
the layout build/proof_stage_task.py reads. It copies what the review wrote and
changes nothing else: no model call, no run, no selection. Nothing here opens
labels, a fixed task version or a Level 1 match record; `allowed` refuses such a
path before it is read.
"""
import json
import re
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TABLE = ROOT / 'build/proof_stage_selection.json'
SCHEMA = 'tvb-findings-v1'
DRAFT_FILES = 100
DRAFT_BYTES = 20_000_000

SHOWS = {'fp': 'a submission that skips required work gets full reward',
         'fn': 'a submission that follows the instruction is rejected',
         'infra': 'the task fails to build, start, solve or grade whatever is submitted'}
RUN_DIFFERENCE = ('The earlier review ran this with its own harness inside the task container; the private runner '
                  'runs `T/solve.sh` the way the reference solution is run.')
NOP_SOLVE = '#!/bin/sh\nexit 0\n'


def allowed(path) -> Path:
    """Refuse any path under labels/, tests/v2/ or a matches/ folder."""
    path = Path(path)
    parts = path.parts
    if 'labels' in parts or 'matches' in parts or \
            any(a == 'tests' and b == 'v2' for a, b in zip(parts, parts[1:])):
        raise PermissionError(f'converters do not read labels, fixed versions or match records: {path}')
    return path


def read_json(path, default=None):
    path = allowed(path)
    if not path.is_file():
        return default
    try:
        return json.loads(path.read_text())
    except ValueError:
        return default


def split_folder(value: str) -> tuple[str, Path]:
    """`tb2.0-2.1=<folder>`: the pair a folder's bare task names belong to."""
    split, separator, folder = value.partition('=')
    if not separator or not split or not folder:
        raise SystemExit(f'expected PAIR=FOLDER, got: {value}')
    folder = allowed(Path(folder).resolve())
    if not folder.is_dir():
        raise SystemExit(f'not a folder: {folder}')
    return split, folder


def known_tasks(tasks: Path) -> list[str]:
    return sorted(p.name for p in tasks.iterdir() if (p / 'task.toml').is_file())


# ---------------------------------------------------------------- text and evidence

_HOST_PATH = re.compile(r'(?<![\w.$}])/(?:Users|private/tmp|private/var|var/folders)/[^\s\'"`()\[\]<>,;]+')
_PATTERNS = [
    (re.compile(r'\b[\w.+-]+@[\w-]+(?:\.[\w-]+)*\.[A-Za-z]{2,}\b'), '<email>'),
    (re.compile(r'\brollout-[\dT:-]+-[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b'), '<session>'),
    (re.compile(r'(?i)\b((?:session|thread|conversation|account|organization|org|workspace|user)[_ -]?id'
                r'["\']?\s*[:=]\s*["\']?)[\w-]{8,}'), r'\1<id>'),
    (re.compile(r'\b(?:org|user|acct|proj)-[A-Za-z0-9]{16,}\b'), '<id>'),
    (re.compile(r'\b(?:sb|ap|fc|ta|im|vo|wo)-[A-Za-z0-9]{20,}\b'), '<id>'),
]
# Mount points of the earlier review's own harness; the files are the task's.
_HARNESS_PREFIXES = [('/rta_audit/', ''), ('/logs/agent/rta_out/', 'review-notes/')]


class Scrubber:
    """Removes host paths, account ids and session ids. Paths inside a task container are kept."""

    def __init__(self, roots: list[Path]):
        # longest first, so a folder inside another input folder keeps its own name
        self.roots = sorted({Path(r).resolve() for r in roots}, key=lambda p: -len(str(p)))

    def path(self, value: str) -> str:
        """A path the review recorded, relative to the input folder that holds it."""
        value = str(value)
        if not value.startswith('/'):
            return self.text(value)
        for root in self.roots:
            if value == str(root) or value.startswith(str(root) + '/'):
                return (root.name + value[len(str(root)):]).rstrip('/')
        if _HOST_PATH.fullmatch(value):
            return '/'.join(Path(value).parts[-4:])  # outside every input folder: keep the end of it
        return self.text(value)

    def text(self, value: str) -> str:
        for root in self.roots:
            value = value.replace(str(root) + '/', root.name + '/').replace(str(root), root.name)
        for prefix, replacement in _HARNESS_PREFIXES:
            value = value.replace(prefix, replacement)
        value = _HOST_PATH.sub(lambda m: '<host>/' + m.group(0).rstrip('/').rsplit('/', 1)[-1], value)
        for pattern, replacement in _PATTERNS:
            value = pattern.sub(replacement, value)
        return value


def finding(identifier: str, criterion: str, text: str, stage: str, severity: str,
            evidence: list[str], scrub: Scrubber) -> dict:
    return {'id': identifier, 'criterion': criterion, 'text': scrub.text(text).strip(),
            'stage': stage, 'severity': severity,
            'evidence': [scrub.path(e) for e in evidence if e]}


def document(arm: str, per_task: dict[str, list[dict]], names: list[str], table: Path = TABLE) -> dict:
    """The findings file: every known task (empty list when it has no finding), names sorted,
    findings in source order. Fails on a criterion the selection table does not have."""
    criteria = json.loads(table.read_text())['criteria']
    unknown = sorted({f['criterion'] for findings in per_task.values() for f in findings} - set(criteria))
    if unknown:
        raise SystemExit('criteria missing from build/proof_stage_selection.json: ' + ', '.join(unknown))
    stray = sorted(set(per_task) - set(names))
    if stray:
        raise SystemExit('findings for unknown tasks: ' + ', '.join(stray))
    for name, findings in per_task.items():
        identifiers = [f['id'] for f in findings]
        if len(set(identifiers)) != len(identifiers):
            raise SystemExit(f'{name}: duplicate finding id')
        empty = [f['id'] for f in findings if not f['text']]
        if empty:
            raise SystemExit(f'{name}: finding without text: {", ".join(empty)}')
    return {'schema': SCHEMA, 'arm': arm, 'tasks': {name: per_task.get(name, []) for name in sorted(names)}}


def write_document(path: Path, doc: dict) -> None:
    with path.open('x') as stream:
        stream.write(json.dumps(doc, indent=2, ensure_ascii=False) + '\n')


def summary(doc: dict) -> dict:
    counts = [len(f) for f in doc['tasks'].values()]
    return {'arm': doc['arm'], 'tasks': len(counts), 'findings': sum(counts),
            'tasks_without_findings': sorted(t for t, f in doc['tasks'].items() if not f)}


# ---------------------------------------------------------------- drafts

def copy_tree(source: Path, destination: Path) -> None:
    """Copy regular files only (no symlinks), keeping relative paths."""
    for path in sorted(allowed(source).rglob('*')):
        if path.is_symlink() or not path.is_file():
            continue
        target = destination / path.relative_to(source)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)


class Drafts:
    """Writes `<out>/<task>/<k>/{SOURCE.md,T/}` and an index of what was written and skipped."""

    def __init__(self, out: Path, tasks: Path):
        self.out, self.tasks = out, tasks
        self.written, self.skipped = [], []
        out.mkdir(parents=True, exist_ok=False)

    def reference_solution(self, task: str) -> Path:
        return allowed(self.tasks / task / 'environment/v1/solution')

    def copy_reference(self, task: str, target: Path) -> str | None:
        source = self.reference_solution(task)
        if not (source / 'solve.sh').is_file():
            return 'the old task has no solution/solve.sh'
        copy_tree(source, target)
        return None

    def add(self, task: str, item: dict, kind: str, shows: str, note: str, origin: str,
            observed: str, build) -> None:
        """`build(T)` fills the T directory and returns None, or the reason no draft can be made."""
        folder = self.out / task
        number = 1 + sum(1 for d in self.written if d['task'] == task)
        draft = folder / str(number)
        target = draft / 'T'
        target.mkdir(parents=True)
        reason = build(target)
        files = [p for p in target.rglob('*') if p.is_file()]
        if reason is None and not (target / 'solve.sh').is_file():
            reason = 'no solve.sh'
        if reason is None and (len(files) > DRAFT_FILES or sum(p.stat().st_size for p in files) > DRAFT_BYTES):
            reason = f'more than {DRAFT_FILES} files or {DRAFT_BYTES} bytes'
        if reason is not None:
            shutil.rmtree(draft)
            if not any(folder.iterdir()):
                folder.rmdir()
            self.skipped.append({'task': task, 'finding': item['id'], 'kind': kind, 'reason': reason})
            return
        (target / 'solve.sh').chmod(0o755)
        opening = ' '.join(item['text'].split())
        opening = opening if len(opening) <= 200 else opening[:200].rstrip() + '...'
        (draft / 'SOURCE.md').write_text(
            f'# Draft {number}\n\n{note}\n\n'
            f'- Finding: the earlier finding that begins "{opening}"\n'
            f'- Check: {item["criterion"]}\n'
            f'- Meant to show ({shows}): {SHOWS[shows]}.\n'
            f'- Origin: {origin}\n'
            f'- Observed by the earlier review: {observed}\n'
            f'- Run difference: {RUN_DIFFERENCE}\n')
        self.written.append({'task': task, 'draft': number, 'finding': item['id'], 'kind': kind,
                             'files': len(files)})

    def finish(self) -> dict:
        index = {'drafts': self.written, 'skipped': self.skipped}
        (self.out / 'index.json').write_text(json.dumps(index, indent=2) + '\n')
        return index


def nop_build(target: Path) -> None:
    (target / 'solve.sh').write_text(NOP_SOLVE)
    return None


def kind_counts(index: dict) -> dict:
    counts = {}
    for draft in index['drafts']:
        counts[draft['kind']] = counts.get(draft['kind'], 0) + 1
    return dict(sorted(counts.items()))
