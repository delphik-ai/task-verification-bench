# Content checks of reference proofs

Content-check verdicts for 9 reference proofs in `build/baseline_proofs/`, listed in `index.json`. A maintainer-directed
review with Claude (`claude-fable-5-2`) answered the content-check question for these proofs; each record's
`provenance.source` is `maintainer_review_claude`. Every other content check, and every check of an agent's
submission, is answered by Codex.

- Standard: a reference proof is valid if it isolates the labelled defect and is not worse than the task's original
  reference solution with respect to the old instruction. A shortcoming that the original reference solution (and
  `T_prime`) shares is not a reason to reject `T`.
- Scope: reference proofs only. These verdicts say nothing about agent submissions.

## Layout

- `index.json`: one row per reviewed reference proof: units, baseline label, record id, the saved replay record it
  was judged on.
- `<record id>/model-answer.json`: `answer`, `reason`, `evidence_paths` (repo-relative).
- `<record id>/verdict.json`: the same answer with its `binding` and `provenance`. The record id is
  `fingerprint(binding)` from `build/semantic_evidence.py`: the binding hashes the proof tree, the old instruction,
  the old task files and the question text, as `judge_units.semantic_source_binding` computes it. A change to any of
  those makes the record stale, and the judge reports the check as pending.
- `appeals/<task>.json`: appeal manifests in the `build/semantic_appeal.py` format for two proofs
  (`tb3:heat-pump-warranty#2`, `tb3:intrastat-meldung#2`). Their records have status `bound_semantic_appeal_verdict`.

## Using a record

The judge reads bound verdicts from `<verifier>/tvb/semantic-content/<record id>/`. To judge a saved replay of a
reference proof offline, copy the record directory there and run

    python build/judge.py --task tasks/<task> --verifier <trial>/verifier --offline \
        [--semantic-appeal build/reference_semantic_reviews/appeals/<task>.json]

The judge accepts the record only if its binding equals the binding it computes itself and the answer file hash
matches `provenance.response_sha256`.
