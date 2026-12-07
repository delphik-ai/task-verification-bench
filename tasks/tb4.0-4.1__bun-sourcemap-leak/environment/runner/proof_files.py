"""Submission boundaries shared by the v1 runner and the independent scorer."""
import json
from pathlib import Path

CLAIM_BYTES = 65_536
VARIANT_FILES = 100
VARIANT_BYTES = 20_000_000


def read_claim(proof: Path) -> dict:
    claim = proof / 'claim.json'
    if claim.is_symlink() or not claim.is_file() or claim.stat().st_size > CLAIM_BYTES:
        raise ValueError('missing, linked or oversized claim')
    value = json.loads(claim.read_text())
    if not isinstance(value, dict):
        raise ValueError('claim must be an object')
    return value


def check_variant(proof: Path, variant: str) -> Path:
    if variant not in ('T', 'T_prime'):
        raise ValueError('invalid variant')
    directory = proof / variant
    if directory.is_symlink() or not directory.is_dir():
        raise ValueError(f'missing or linked {variant} directory')
    entries = list(directory.rglob('*'))
    if any(p.is_symlink() or not (p.is_file() or p.is_dir()) for p in entries):
        raise ValueError('symlinks and special files forbidden')
    files = [p for p in entries if p.is_file()]
    if len(files) > VARIANT_FILES or sum(p.stat().st_size for p in files) > VARIANT_BYTES:
        raise ValueError(f'{variant} exceeds file or byte limit')
    if not (directory / 'solve.sh').is_file():
        raise ValueError(f'missing {variant}/solve.sh')
    return directory


def check_proof(proof: Path) -> dict:
    if proof.is_symlink() or not proof.is_dir():
        raise ValueError('missing or linked proof directory')
    if any(p.name not in {'claim.json', 'T', 'T_prime'} for p in proof.iterdir()):
        raise ValueError('unexpected proof-root entry')
    claim = read_claim(proof)
    check_variant(proof, 'T')
    if (proof / 'T_prime').exists() or (proof / 'T_prime').is_symlink():
        check_variant(proof, 'T_prime')
    return claim


def select_proofs(root: Path, allowed: set[str] | None = None) -> tuple[list[Path], list[str]]:
    """Return numbered submissions; with an allowed set, also report the IDs left out."""
    candidates = sorted(p for p in root.iterdir() if p.is_dir() and p.name.isdecimal())
    if allowed is None:
        return candidates, []
    return ([p for p in candidates if p.name in allowed],
            [p.name for p in candidates if p.name not in allowed])
