"""Host-only, answer-free semantic appeal inputs.

The manifest identifies a previously judged source binding and an ambiguity to
reconsider. Only old-v1 environment and reference-solution files may be supplied.
The answer must come from a fresh content-bound host model call, never the manifest.
"""
import json
from pathlib import Path

from semantic_evidence import _trusted, digest


ALLOWED_SOURCE_PREFIXES = ('tests/v1/environment/', 'tests/v1/solution/',
                           'environment/v1/')


def _sources(problem, record):
    problem = Path(problem).resolve(strict=True)
    result = []
    for source in record['sources']:
        if set(source) not in ({'path', 'sha256'}, {'path', 'sha256', 'absolute_path'}) or not isinstance(source['path'], str):
            raise ValueError('appeal source must have path and sha256 only')
        relative = Path(source['path'])
        name = relative.as_posix()
        if relative.is_absolute() or '..' in relative.parts or not name.startswith(ALLOWED_SOURCE_PREFIXES):
            raise ValueError('appeal source must be old-v1 environment or solution')
        path = (problem / relative).resolve(strict=True)
        allowed_roots = [(problem / prefix.rstrip('/')).resolve(strict=True)
                         for prefix in ALLOWED_SOURCE_PREFIXES
                         if (problem / prefix.rstrip('/')).is_dir()]
        if (not any(root in path.parents for root in allowed_roots)
                or not path.is_file() or digest(path) != source['sha256']):
            raise ValueError(f'stale/tampered semantic appeal source: {name}')
        result.append({'path': name, 'sha256': source['sha256'], 'absolute_path': str(path)})
    return result


def load_appeals(path, problem, forbidden):
    if path is None:
        return None
    path = _trusted(path, [Path(p).resolve() for p in forbidden])
    document = json.loads(path.read_text())
    if set(document) != {'schema_version', 'records'} or document['schema_version'] != 1 or not isinstance(document['records'], list):
        raise ValueError('invalid semantic appeal manifest schema')
    records = []
    seen = set()
    for record in document['records']:
        if set(record) != {'binding', 'issue', 'sources'}:
            raise ValueError('appeal is answer-free: binding, issue, sources only')
        if not isinstance(record['binding'], dict) or not isinstance(record['issue'], str) or not record['issue'].strip():
            raise ValueError('appeal requires a source binding and nonempty issue')
        if record['binding'].get('semantic_kind') != 'fn_instruction':
            raise ValueError('semantic appeal currently supports fn_instruction only')
        if not isinstance(record['sources'], list) or not record['sources']:
            raise ValueError('appeal requires old-v1 source files')
        if any(not isinstance(source, dict) or set(source) != {'path', 'sha256'}
               for source in record['sources']):
            raise ValueError('appeal source must have path and sha256 only')
        sources = _sources(problem, record)
        key = json.dumps(record['binding'], sort_keys=True)
        if key in seen:
            raise ValueError('duplicate semantic appeal binding')
        seen.add(key)
        records.append({**record, 'sources': sources})
    return {'manifest': str(path), 'manifest_sha256': digest(path), 'records': records}


def appeal_for(bundle, binding):
    if bundle is None:
        return None
    return next((record for record in bundle['records'] if record['binding'] == binding), None)


def verify_sources(problem, record):
    return _sources(problem, record)


def appeal_suffix(record, real_paths=False):
    """Same content in a portable binding prompt and the actual local prompt."""
    lines = [
        'Appeal: reassess the old v1 instruction from scratch. A prior answer is contested.',
        'The issue and old-v1 references are review inputs, not a desired answer.',
        'Actively search for other concrete material violations. Do not inspect v2 or scorer results.',
        f'Issue: {record["issue"]}',
        'Old-v1 reference paths (read only if needed):',
    ]
    for source in record['sources']:
        path = source['absolute_path'] if real_paths else source['path']
        lines.append(f'- {path} sha256={source["sha256"]}')
    return '\n' + '\n'.join(lines)
