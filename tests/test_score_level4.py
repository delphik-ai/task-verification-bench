"""The Level 4 scorer: a defect counts when it is named and gone, and only in a task that still runs."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'build'))
import score_level1
import score_level4 as s


@pytest.fixture
def run(tmp_path, monkeypatch):
    tasks, trial = tmp_path / 'tasks', tmp_path / 'job/x__1'
    (tasks / 'x/tests').mkdir(parents=True)
    (trial / 'verifier/tvb').mkdir(parents=True)
    (trial / 'agent').mkdir()
    (trial / 'artifacts/work').mkdir(parents=True)
    (tasks / 'x/tests/metadata.json').write_text(json.dumps({'problem_id': 'tb:x', 'submissions': {
        'a_shows': {'deserves_full_reward': False}, 'b_shows': {'deserves_full_reward': False}, 'b_side_effect': {'deserves_full_reward': True}}, 'defects': [
        {'id': 'a', 'description': 'A', 'submissions': ['a_shows']},
        {'id': 'b', 'description': 'B', 'submissions': ['b_shows', 'b_side_effect']}]}))
    (trial / 'result.json').write_text(json.dumps({'task_name': 'tvb/level4__x'}))

    def go(named=('a', 'b'), stopped=False, problem=None, defects=2, graded=True, base=None, says=None, **wrong):
        checks = {k: k not in wrong for k in ('reference', 'empty', 'shared', 'a_shows', 'b_shows', 'b_side_effect')}
        if base is not None:
            checks['original'] = base
            for name, text in {'original': 'FAILED test_speed', 'a_shows': 'FAILED test_speed\nFAILED test_clock', 'b_shows': 'FAILED test_speed'}.items():
                (trial / f'verifier/tvb/runs/{name}-1/verifier').mkdir(parents=True, exist_ok=True)
                (trial / f'verifier/tvb/runs/{name}-1/verifier/test-stdout.txt').write_text(text)
        monkeypatch.setattr(s.label_match, '_ask', lambda target, prompt, *a: says or pytest.fail('the judge was asked'))
        (trial / 'verifier/tvb/patch.json').write_text(json.dumps({'problem': problem, 'checks': {} if problem else checks}))
        if not graded:
            (trial / 'verifier/tvb/patch.json').unlink()
        (trial / 'artifacts/work/defects.json').write_text(json.dumps({'defects': [{'headline': str(n), 'explanation': ''} for n in range(defects)]}))
        (trial / 'agent/note.json').write_text(json.dumps({'closed_by_provider': stopped}))
        monkeypatch.setattr(score_level1, 'score_task', lambda out, task, labels, found, *a: {
            l['id']: {'found': bool(found) and l['id'] in named, 'finding_id': 'f1', 'why': ''} for l in labels})
        row = s.score_trial(trial, tasks, tmp_path, None, None, False)
        return row, s.summary([row])
    return go


def test_named_and_gone_counts(run):
    row, total = run()
    assert [d['counted'] for d in row['defects'].values()] == [True, True] and total['found_and_patched'] == 2


def test_gone_without_being_named_does_not_count(run):
    _, total = run(named=('a',))
    assert (total['named'], total['gone'], total['found_and_patched']) == (1, 2, 1)


def test_named_without_being_gone_does_not_count(run):
    row, total = run(a_shows=True)
    assert row['defects']['a']['wrong_grades'] == ['a_shows'] and total['found_and_patched'] == 1


def test_a_known_side_effect_undoes_the_patch(run):
    row, _ = run(b_side_effect=True)
    assert row['defects']['a']['counted'] and not row['defects']['b']['counted']


@pytest.mark.parametrize('wrong', [{'reference': True}, {'empty': True}, {'shared': True, 'b_side_effect': True}, {'problem': 'task.toml is missing'}])
def test_nothing_counts_in_a_task_that_does_not_run(run, wrong):
    _, total = run(**wrong)
    assert total['found_and_patched'] == total['gone'] == 0 and total['named'] == 2


def test_an_empty_list_names_nothing(run):
    assert run(defects=0)[1]['found_and_patched'] == 0


def test_a_session_the_provider_ended_is_left_out(run):
    _, total = run(stopped=True)
    assert total['defects'] == 0 and total['closed_by_provider'] == ['x']


def test_a_run_without_a_grading_record_waits(run):
    run()
    row, total = run(graded=False)
    assert row['pending'] and total['pending'] == ['x'] and total['answered'] == total['defects'] == 0


def test_a_refusal_counts_when_the_work_under_it_is_accepted(run):
    _, total = run(base=True)
    assert total['found_and_patched'] == 2


@pytest.mark.parametrize('quote, counted', [('FAILED test_clock', 1), ('FAILED test_speed', 0), ('FAILED test_invented', 0), ('', 0)])
def test_a_refusal_together_with_its_base_needs_a_failure_of_its_own(run, quote, counted):
    """The quoted line has to stand in the record of the submission and not in that of its base."""
    row, total = run(base=False, says={'own_failure': True, 'quote': quote, 'why': ''})
    assert total['found_and_patched'] == counted and set(row['refused_with_its_base']) == {'a_shows', 'b_shows'}
    assert row['refused_with_its_base']['a_shows'] == (quote if counted else '')


def test_right_work_from_before_shows_that_it_is_the_same_task(run):
    """The version people had fixed may have changed the data, too; one accepted piece of right work is enough."""
    _, total = run(shared=True)
    assert total['tasks_that_run'] == 1 and total['found_and_patched'] == 2


def test_a_patch_that_changes_what_is_handed_in_is_caught_by_the_failures(run):
    """Every old submission fails alike, so none of them has a failure of its own."""
    _, total = run(base=False, shared=True, b_side_effect=True, says={'own_failure': True, 'quote': 'FAILED test_speed', 'why': ''})
    assert total['found_and_patched'] == 0
