#!/usr/bin/env python3
"""Host-side evaluation-unit scorer entry point."""
import argparse
import json
from pathlib import Path

from finding_source import load_findings
from judge_units import codex_slot, finalize, finalize_credit, semantic_prompt


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--task', required=True, type=Path)
    parser.add_argument('--verifier', required=True, type=Path)
    parser.add_argument('--mechanical-only', action='store_true')
    parser.add_argument('--offline', '--cached-only', action='store_true',
                        help='Never invoke a model; missing/unbound semantics remain pending')
    parser.add_argument('--semantic-evidence', type=Path,
                        help='Explicit host-owned, hash-bound negative counterevidence manifest')
    parser.add_argument('--semantic-appeal', type=Path,
                        help='Answer-free host appeal manifest; new bound model answer decides')
    parser.add_argument('--input-findings', type=Path,
                        help='Findings file the proof stage of this arm was given (select_findings.py output); '
                             'labels no finding states are not credited. Omit for an arm without input findings')
    args = parser.parse_args()
    print(json.dumps(finalize(args.task, args.verifier,
                              semantic=not args.mechanical_only,
                              offline=args.offline,
                              semantic_evidence=args.semantic_evidence,
                              semantic_appeal=args.semantic_appeal,
                              input_findings=(load_findings(args.input_findings, args.task.resolve().name)
                                              if args.input_findings else None)), indent=2))
