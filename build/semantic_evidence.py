"""Public semantic evidence protocol (host/maintainer input, never submission input).

An explicit --semantic-evidence JSON has schema_version=1 and records=[...]. Each
record has binding=semantic_binding(...), answer=false, validation={reviewer,
method, rationale}, and evidence=[{path, sha256}]. Paths are relative to that JSON
or absolute. The host must supply this file from outside task/trial directories.
Only validated negative counterexamples are overrides; positive records cannot
create credit. The manifest and each evidence file are hashed in output provenance.
Legacy per-unit answers lack source bindings and are never promoted automatically.
"""
import hashlib
import json
import os
import tempfile
from pathlib import Path


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True)


def tree_digest(root):
    root = Path(root)
    rows = []
    for path in sorted(root.rglob('*')):
        if path.is_symlink():
            raise ValueError(f'semantic source contains symlink: {path}')
        if path.is_file():
            rows.append([path.relative_to(root).as_posix(), digest(path), path.stat().st_mode & 0o111])
    if not rows:
        raise ValueError(f'empty semantic source tree: {root}')
    return hashlib.sha256(canonical(rows).encode()).hexdigest()


def semantic_binding(proof, instruction, kind, question, assets=None, question_version=None):
    if kind not in ('fp', 'fn_instruction'):
        raise ValueError('semantic gate only supports fp and fn_instruction')
    return {'schema_version': 1, 'proof_tree_sha256': tree_digest(proof),
            'old_instruction_sha256': digest(instruction),
            'task_assets_sha256': tree_digest(assets) if assets is not None else None,
            'question_version': question_version or ('task-work-v3' if kind == 'fp' else 'old-instruction-v6'),
            'question_sha256': hashlib.sha256(question.encode()).hexdigest(),
            'semantic_kind': kind}


def fingerprint(binding):
    return hashlib.sha256(canonical(binding).encode()).hexdigest()


def atomic_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix='.' + path.name, dir=path.parent)
    try:
        with os.fdopen(fd, 'w') as stream:
            stream.write(json.dumps(value, indent=2) + '\n')
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def _trusted(path, forbidden):
    path = Path(path).resolve(strict=True)
    if any(path == root or root in path.parents for root in forbidden):
        raise ValueError(f'semantic evidence must be outside agent-controlled task/trial: {path}')
    return path


def load_counterevidence(path, forbidden):
    if path is None:
        return None
    forbidden = [Path(p).resolve() for p in forbidden]
    path = _trusted(path, forbidden)
    document = json.loads(path.read_text())
    if document.get('schema_version') != 1 or not isinstance(document.get('records'), list):
        raise ValueError('invalid semantic evidence manifest schema')
    records = []
    for record in document['records']:
        validation = record.get('validation', {})
        if record.get('answer') is not False or not all(isinstance(validation.get(k), str) and validation[k].strip()
                for k in ('reviewer', 'method', 'rationale')):
            raise ValueError('counterevidence requires validated negative answer and reviewer/method/rationale')
        if not record.get('binding') or not record.get('evidence'):
            raise ValueError('counterevidence requires source binding and hashed evidence')
        evidence = []
        for entry in record['evidence']:
            source = _trusted(path.parent / entry['path'], forbidden)
            if digest(source) != entry['sha256']:
                raise ValueError(f'stale/tampered semantic evidence: {source}')
            evidence.append({'path': str(source), 'sha256': entry['sha256']})
        records.append({**record, 'evidence': evidence})
    return {'manifest': str(path), 'manifest_sha256': digest(path), 'records': records}


def counterexample(bundle, binding):
    if bundle is None:
        return None
    matches = [record for record in bundle['records'] if record['binding'] == binding]
    if not matches:
        return None
    return {'answer': False, 'status': 'validated_counterexample',
            'reason': matches[0]['validation']['rationale'], 'binding': binding,
            'provenance': {'manifest': bundle['manifest'], 'manifest_sha256': bundle['manifest_sha256'],
                           'records': matches}}
