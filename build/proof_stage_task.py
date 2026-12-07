#!/usr/bin/env python3
"""Make proof-stage tasks: a plain Level 2 task plus the findings of an earlier review.

    python build/proof_stage_task.py --tasks tasks --findings selected.json \\
        --out <new tasks dir> --receipts <receipts dir> [--drafts <drafts dir>] [--only-task NAME]

The output task is a copy of the plain task with two changes and no others:

1. instruction.md gets a section in front that lists the findings as written.
   The plain instruction follows unchanged, so limits, runner and scoring are
   the same as in the plain arm.
2. When drafts are supplied, they are copied to environment/drafts/ and mounted
   read-only at /drafts in the agent container.

A task with no findings is copied unchanged. Nothing here reads labels, fixed
versions or scores.

Findings file: schema `tvb-findings-v1`, see build/select_findings.py.

Drafts folder (optional): `<drafts>/<task directory name>/<k>/` with
`SOURCE.md` (which finding the draft belongs to, what it is meant to show, what
the earlier review observed when it ran it) and `T/solve.sh` plus the files it
needs; `T_prime/` is optional. A draft follows the same limits as a proof: 100
files and 20 MB per directory, no symlinks.
"""
import argparse
import hashlib
import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from make_tasks import INSTRUCTION, agent_compose  # noqa: E402
from select_findings import load_findings  # noqa: E402

VARIANT_FILES = 100
VARIANT_BYTES = 20_000_000

PREAMBLE = '''# Findings from an earlier review of this task

An earlier review of the old task at `/task/v1/` reported the findings listed below. Your task is the one described in the section "TVB proof task" at the end of this file; nothing in that section is changed by the findings.

Treat the findings as leads, not facts. A finding may be wrong, may be incomplete, or may need a different demonstration than the one it suggests. Read the old task yourself.

- If one finding describes several distinct routes, cases, or checks, treat each of them as a separate candidate and submit a separate proof for each one you can demonstrate. There is no limit on the number of proofs per finding.
- You may also submit proofs for defects that no finding mentions.
- Proof directory numbers are arbitrary positive integers. They do not have to match finding numbers.

## Earlier findings
'''

DRAFTS = '''## Draft submissions from the earlier review

The earlier review left the submissions it executed. They are mounted read-only under `/drafts/<k>/`. Each has a `SOURCE.md` (which finding it belongs to, what it is meant to show, and what the earlier review observed when it ran it) and a `T/` directory, sometimes also `T_prime/`.

Drafts are not evaluated and nothing under `/drafts/` is transferred. They were produced with a different harness and may not run unchanged under the private runner. To use one, copy it to `/proofs/<n>/`, write `claim.json`, test it against v1 with the private runner, and fix it as needed.
'''


def proof_stage_instruction(finding_texts: list[str], has_drafts: bool, plain: str) -> str:
    """Findings first, then the plain instruction byte for byte."""
    if not finding_texts:
        if has_drafts:
            raise ValueError('drafts without findings')
        return plain
    parts = [PREAMBLE]
    for number, text in enumerate(finding_texts, 1):
        parts.append(f'### Finding {number}\n\n{text.strip()}\n')
    if has_drafts:
        parts.append(DRAFTS)
    return '\n'.join(parts) + '\n' + plain


def tree_sha256(root: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(root.rglob('*')):
        if path.is_file():
            digest.update(path.relative_to(root).as_posix().encode() + b'\0')
            digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def check_draft(draft: Path) -> None:
    if not draft.name.isdecimal():
        raise ValueError(f'{draft}: draft folders are numbered')
    if any(p.is_symlink() for p in draft.rglob('*')):
        raise ValueError(f'{draft}: symlink in draft')
    if set(p.name for p in draft.iterdir()) - {'SOURCE.md', 'T', 'T_prime'}:
        raise ValueError(f'{draft}: unexpected entry')
    if not (draft / 'SOURCE.md').is_file() or not (draft / 'T/solve.sh').is_file():
        raise ValueError(f'{draft}: needs SOURCE.md and T/solve.sh')
    for variant in ('T', 'T_prime'):
        directory = draft / variant
        if not directory.exists():
            continue
        files = [p for p in directory.rglob('*') if p.is_file()]
        if len(files) > VARIANT_FILES or sum(p.stat().st_size for p in files) > VARIANT_BYTES:
            raise ValueError(f'{draft}: {variant} exceeds file or byte limit')
        if variant == 'T_prime' and not (directory / 'solve.sh').is_file():
            raise ValueError(f'{draft}: T_prime without solve.sh')


def prepare_task(source: Path, destination: Path, findings: list[dict],
                 drafts: Path | None = None) -> dict:
    """Copy one plain task and add findings and drafts. Returns the receipt."""
    plain = (source / 'instruction.md').read_text()
    if plain != INSTRUCTION:
        raise ValueError(f'{source}: not a current plain task instruction')
    compose = source / 'environment/docker-compose.yaml'
    if compose.read_text() != agent_compose(sealed=True):
        raise ValueError(f'{source}: not a current plain task compose file')
    draft_dirs = sorted((p for p in drafts.iterdir() if p.is_dir()),
                        key=lambda p: int(p.name) if p.name.isdecimal() else -1) \
        if drafts is not None and drafts.is_dir() else []
    for draft in draft_dirs:
        check_draft(draft)
    texts = [finding['text'] for finding in findings]
    instruction = proof_stage_instruction(texts, bool(draft_dirs), plain)
    if destination.exists():
        raise FileExistsError(destination)
    shutil.copytree(source, destination, symlinks=False)
    (destination / 'instruction.md').write_text(instruction)
    if draft_dirs:
        target = destination / 'environment/drafts'
        target.mkdir()
        for draft in draft_dirs:
            shutil.copytree(draft, target / draft.name, symlinks=False)
        (destination / 'environment/docker-compose.yaml').write_text(
            agent_compose(sealed=True, drafts=True))
    listing = json.dumps([{'id': f['id'], 'criterion': f.get('criterion'), 'text': f['text']}
                          for f in findings], sort_keys=True, separators=(',', ':'))
    return {'task': destination.name,
            'finding_count': len(findings), 'finding_ids': [f['id'] for f in findings],
            'findings_sha256': hashlib.sha256(listing.encode()).hexdigest(),
            'draft_count': len(draft_dirs),
            'drafts_sha256': tree_sha256(destination / 'environment/drafts') if draft_dirs else None,
            'instruction_sha256': hashlib.sha256(instruction.encode()).hexdigest(),
            'plain_instruction_sha256': hashlib.sha256(plain.encode()).hexdigest(),
            'instruction_is_plain': instruction == plain}


def prepare_all(tasks: Path, findings_file: Path, out: Path, receipts: Path,
                drafts: Path | None = None, only_task: str | None = None) -> list[dict]:
    document = load_findings(findings_file)
    names = sorted(p.name for p in tasks.iterdir() if (p / 'task.toml').is_file())
    stray = sorted(set(document['tasks']) - set(names))
    if stray:
        raise ValueError('findings for unknown tasks: ' + ', '.join(stray))
    if only_task:
        if only_task not in names:
            raise ValueError(f'unknown task: {only_task}')
        names = [only_task]
    out.mkdir(parents=True, exist_ok=True)
    receipts.mkdir(parents=True, exist_ok=True)
    if receipts.resolve().is_relative_to(out.resolve()):
        raise ValueError('keep receipts outside the task folder')
    written = []
    for name in names:
        receipt = prepare_task(tasks / name, out / name, document['tasks'].get(name, []),
                               drafts / name if drafts is not None else None)
        receipt.update(arm=document.get('arm'),
                       findings_file_sha256=hashlib.sha256(findings_file.read_bytes()).hexdigest())
        (receipts / f'{name}.json').write_text(json.dumps(receipt, indent=2) + '\n')
        written.append(receipt)
    return written


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--tasks', required=True, type=Path, help='plain tasks made by make_tasks.py')
    parser.add_argument('--findings', required=True, type=Path)
    parser.add_argument('--out', required=True, type=Path)
    parser.add_argument('--receipts', required=True, type=Path)
    parser.add_argument('--drafts', type=Path)
    parser.add_argument('--only-task')
    args = parser.parse_args()
    done = prepare_all(args.tasks, args.findings, args.out, args.receipts, args.drafts, args.only_task)
    print(f'wrote {len(done)} proof-stage tasks to {args.out} '
          f'({sum(r["finding_count"] for r in done)} findings, {sum(r["draft_count"] for r in done)} drafts)')
