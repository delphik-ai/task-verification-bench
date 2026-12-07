"""Apply the test-function gate to connected scored label units."""
import json
from pathlib import Path

from label_adjudication import RULES, adjudicate_proof

ROOT = Path(__file__).resolve().parents[1]
FN_TYPES = ('fn_verifier', 'fn_instruction')
# A proof that the old task rejects a submission the fixed task accepts is read against the
# false-negative units and the environment units of the task alike.
REJECTION_TYPES = FN_TYPES + ('infra',)
# Records made before the scorer replayed a false-negative proof for every fn
# label type carry this reason when the claimed type had no label on the task.
OLD_TYPE_GATE_REASON = 'no scored label of claimed type'
OLD_KIND_GATE_REASON = 'no scored label of claimed kind'
# When no view credits a unit, the report shows the view that got furthest.
STATUS_ORDER = ('mechanical_match', 'ambiguous_shared_test', 'unstable', 'needs_scorer_replay',
                'blocked_by_other_defect', 'contradicted_success_side', 'no_label_test_failure',
                'pattern_not_shown', 'missing_execution')


def load_units():
    return json.loads((ROOT/'build/units.json').read_text())


def fn_views(proof: dict) -> dict:
    """The replays of a false-negative proof, read once per fn label type.

    A verifier-fix label is judged on T against v1 and v2. An instruction-fix
    label is judged on T against v1 and T_prime against v1 and v2. The claimed
    fn type does not choose the view: every view whose runs were recorded is
    tried. Records made under the earlier claimed-type gate hold only the
    claimed type's runs (`v1`/`v2` for fn_verifier).
    """
    claimed = proof.get('proof_type')
    t_v1 = proof.get('T_v1') or (proof.get('v1') if claimed == 'fn_verifier' else None)
    t_v2 = proof.get('T_v2') or (proof.get('v2') if claimed == 'fn_verifier' else None)
    views = {}
    if claimed == 'infra':
        # An environment proof holds one list of runs per version. Its own view is the
        # record; the verifier-fix view reads the run that decides each version.
        old = [run for run in (proof.get('v1') if isinstance(proof.get('v1'), list) else [proof.get('v1')]) if isinstance(run, dict)]
        new = [run for run in (proof.get('v2') if isinstance(proof.get('v2'), list) else [proof.get('v2')]) if isinstance(run, dict)]
        if old and new:
            views['infra'] = {'proof_type': 'infra', 'v1': old, 'v2': new}
            if RULES['cross_kind']:
                views['fn_verifier'] = {'proof_type': 'fn_verifier',
                                        'v1': next((run for run in old if run.get('reward', 0) < 1), old[0]),
                                        'v2': next((run for run in new if run.get('reward') != 1), new[0])}
        return views
    if RULES['cross_kind'] and isinstance(t_v1, dict) and isinstance(t_v2, dict):
        views['infra'] = {'proof_type': 'infra', 'v1': [t_v1], 'v2': [t_v2]}
    if isinstance(t_v1, dict) and isinstance(t_v2, dict):
        views['fn_verifier'] = {'proof_type': 'fn_verifier', 'v1': t_v1, 'v2': t_v2}
    if isinstance(t_v1, dict) and isinstance(proof.get('T_prime_v1'), dict) \
            and isinstance(proof.get('T_prime_v2'), dict):
        views['fn_instruction'] = {'proof_type': 'fn_instruction', 'T_v1': t_v1,
                                   'T_prime_v1': proof['T_prime_v1'],
                                   'T_prime_v2': proof['T_prime_v2']}
    return views


def view_pattern_shown(view: dict) -> bool:
    """The reward pattern of one fn view, with no run cut off by a time limit."""
    runs = [value for value in view.values() if isinstance(value, dict)]
    if any(run.get('timed_out') or run.get('stage') == 'timeout' for run in runs):
        return False
    if view['proof_type'] == 'infra':
        return False  # lists of runs: read by infra_pattern_shown
    if view['proof_type'] == 'fn_verifier':
        return view['v1'].get('reward', 0) < 1 and view['v2'].get('reward') == 1
    return (view['T_v1'].get('reward', 0) < 1 and view['T_prime_v1'].get('reward') == 1
            and view['T_prime_v2'].get('reward') == 1)


def infra_pattern_shown(view: dict) -> bool:
    runs = view['v1'] + view['v2']
    if any(run.get('timed_out') or run.get('stage') == 'timeout' for run in runs):
        return False
    return any(run.get('reward', 0) < 1 for run in view['v1']) and all(run.get('reward') == 1 for run in view['v2'])


def _virtual_table(units_doc: dict, task_id: str, category: str, proof_type: str,
                   label_type: str | None = None) -> dict:
    """Units of one task and kind as rows of the label gate.

    With label_type, only the test evidence of labels of that proof type is
    kept, so each label's own credit condition is applied to the proof.
    """
    labels = {}
    for unit_id, unit in units_doc['units'].items():
        if unit['task_id'] != task_id or unit['kind'] != category:
            continue
        fallback = (unit.get('proof_types') or [None])[0]
        evidence = {test: [source for source in sources
                           if label_type is None or
                           source.get('proof_type', fallback) == label_type]
                    for test, sources in unit['test_evidence'].items()}
        evidence = {test: sources for test, sources in evidence.items() if sources}
        if not evidence:
            continue
        labels[unit_id] = {'task_id': unit['task_id'], 'proof_type': proof_type,
                           'tests': sorted(evidence),
                           'causal_evidence_by_test': evidence,
                           'prerequisites_by_test': {
                               test: [source.get('prerequisite_tests', []) for source in sources]
                               for test, sources in evidence.items()}}
    return {'labels': labels, 'v1_reports': units_doc.get('v1_reports', {})}


def _rename(result: dict) -> dict:
    result['matched_units'] = result.pop('matched_labels')
    # A shared observed outcome can still map to different units through
    # runner aliases. Keep such records uncredited for later investigation.
    for entry in result['ambiguous_shared_test']:
        entry['unit_ids'] = entry.pop('label_ids')
    for entry in result.get('blocked_labels', []):
        entry['unit_id'] = entry.pop('label_id')
    return result


def adjudicate_unit_proof(score_dir: Path, proof: dict, task_id: str,
                          units_doc: dict, claim: dict | None = None) -> dict:
    # a record of a proof the scorer never replayed may lack the type: the claim has it
    proof_type = proof.get('proof_type') or (claim or {}).get('proof_type')
    if proof_type not in REJECTION_TYPES or not RULES['fn_any_type'] or \
            (proof_type == 'infra' and not RULES['cross_kind']):
        # With fn_any_type off this is the earlier behaviour: the claimed fn
        # type's runs are read against every fn unit of the task.
        category = 'fn' if proof_type in FN_TYPES else proof_type
        virtual = _virtual_table(units_doc, task_id, category, proof_type)
        return _rename(adjudicate_proof(score_dir, proof, task_id, virtual, claim))
    # A false-negative proof is tried against every false-negative unit of the
    # task, each under the credit condition of its own labels.
    views = fn_views(proof)
    old_gate = proof.get('status') == 'unmatched' and proof.get('reason') in (OLD_TYPE_GATE_REASON, OLD_KIND_GATE_REASON)
    results = {}
    for label_type in (REJECTION_TYPES if RULES['cross_kind'] else FN_TYPES):
        virtual = (_virtual_table(units_doc, task_id, 'infra', 'infra') if label_type == 'infra' else
                   _virtual_table(units_doc, task_id, 'fn', label_type, label_type))
        if not virtual['labels']:
            continue  # the task has no label with this credit condition
        view = views.get(label_type)
        if view is None:
            # Never replayed under the earlier gate, or T never run on v2:
            # the record cannot answer and the scorer has to replay the proof.
            # A proof without T_prime simply has no instruction-fix view.
            needs_replay = old_gate or (label_type in ('fn_verifier', 'infra')
                                        and isinstance(proof.get('T_v1'), dict))
            results[label_type] = {
                'status': 'needs_scorer_replay' if needs_replay else 'missing_execution',
                'matched_units': [], 'ambiguous_shared_test': [],
                **({'missing_test_results': [{'reason': 'not_replayed_for_this_fn_label_type'}]}
                   if needs_replay else {})}
            continue
        result = _rename(adjudicate_proof(score_dir, view, task_id, virtual, claim))
        shown = infra_pattern_shown(view) if label_type == 'infra' else view_pattern_shown(view)
        if result['matched_units'] and not shown:
            result.update(status='pattern_not_shown', matched_units=[])
        results[label_type] = result
    if not results:
        return {'status': proof.get('status', 'invalid'), 'matched_units': [],
                'ambiguous_shared_test': [], 'fn_views': {}}
    matched_by = {unit_id: label_type for label_type, result in results.items()
                  for unit_id in result['matched_units']}
    best = min(results.values(), key=lambda r: STATUS_ORDER.index(r['status'])
               if r['status'] in STATUS_ORDER else len(STATUS_ORDER))
    merged = dict(best)
    merged['matched_units'] = sorted(matched_by)
    merged['matched_by'] = matched_by
    merged['ambiguous_shared_test'] = [entry for result in results.values()
                                       for entry in result['ambiguous_shared_test']]
    merged['fn_views'] = {label_type: {key: result.get(key) for key in
                                       ('status', 'matched_units', 'blocked_labels',
                                        'missing_test_results')
                                       if result.get(key) is not None}
                          for label_type, result in results.items()}
    return merged
