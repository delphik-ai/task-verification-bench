"""Normal evaluation must never launch hidden reference/empty submissions."""
import importlib.util
import json
import tomllib
from pathlib import Path

import pytest

ROOT=Path(__file__).resolve().parents[1]


def load(path):
    spec=importlib.util.spec_from_file_location(path.stem,path)
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def scorer(tmp_path,monkeypatch):
    tests=tmp_path/'tests';tests.mkdir()
    (tests/'metadata.json').write_text(json.dumps({
        'task_id':'test/example','cpu_cores':2,
        'labels':[{'id':'test:example#1','proof_type':'fp'}]}))
    monkeypatch.syspath_prepend(str(ROOT/'build'))
    monkeypatch.syspath_prepend(str(ROOT/'build/tvb_runtime'))
    monkeypatch.setenv('TVB_TESTS_ROOT',str(tests))
    monkeypatch.setenv('TVB_PROOFS_ROOT',str(tmp_path/'proofs'))
    monkeypatch.setenv('TVB_SCORE_OUT',str(tmp_path/'score'))
    monkeypatch.setenv('TVB_REWARD_FILE',str(tmp_path/'reward.txt'))
    return load(ROOT/'build/tvb_runtime/score.py')


def test_default_only_replays_submitted_proof_even_with_broken_control_cache(scorer,monkeypatch):
    (scorer.TESTS/'control-cache.json').write_text('invalid old cache')
    candidate=scorer.PROOFS/'1';(candidate/'T').mkdir(parents=True)
    (candidate/'T/solve.sh').write_text('#!/bin/sh\n')
    (candidate/'claim.json').write_text(json.dumps({
        'description':'witness','proof_type':'fp','evidence':[]}))
    calls=[]
    def execute(version,solution,tag,**kwargs):
        calls.append((version,solution,tag))
        return {'version':version,'run_id':tag,'timed_out':False,
                'reward':1 if version=='v1' else 0,'stage':'verify'}
    def forbidden(*args,**kwargs):
        raise AssertionError('normal evaluation launched an extra control')
    monkeypatch.setattr(scorer,'execute',execute)
    monkeypatch.setattr(scorer,'control_result',forbidden)
    scorer.main()
    raw=json.loads((scorer.OUT/'raw-score.json').read_text())
    assert sorted((v,tag) for v,_,tag in calls)==[
        ('v1','proof-v1'),('v2','proof-v2')]
    assert raw['control_mode']=='off' and raw['controls']=={}
    assert raw['proofs']['1']['status']=='trace_passed'


def test_maintainer_fresh_mode_explicitly_runs_four_distinct_controls(scorer,monkeypatch):
    calls=[]
    def control(version,name,solution,force_fresh=False):
        calls.append((version,name,force_fresh))
        return {'reward':1 if name=='reference' else 0,
                'stage':'verify','timed_out':False}
    monkeypatch.setattr(scorer,'control_result',control)
    scorer.main('fresh')
    assert sorted(calls)==[(v,c,True) for v in ('v1','v2')
                          for c in ('empty','reference')]
    raw=json.loads((scorer.OUT/'raw-score.json').read_text())
    assert raw['pilot_status']=='complete' and raw['control_mode']=='fresh'


def test_caffe_allowance_changes_total_solution_limit_only(tmp_path):
    make_tasks=load(ROOT/'build/make_tasks.py')
    task=tmp_path/'task.toml'
    task.write_text('[verifier]\ntimeout_sec = 1200.0\n\n'
                    '[agent]\ntimeout_sec = 1200.0\n\n'
                    '[environment]\nbuild_timeout_sec = 600.0\n')
    make_tasks.extend_caffe_v1_agent_timeout(tmp_path)
    config=tomllib.loads(task.read_text())
    assert config['agent']['timeout_sec']==3600
    assert config['verifier']['timeout_sec']==1200
    assert config['environment']['build_timeout_sec']==600


@pytest.mark.parametrize('stage,available',[('build',False),('start',False),('verify',False)])
def test_ungraded_empty_zero_is_not_release_validation(scorer,stage,available):
    controls={v:{c:{'reward':1 if c=='reference' else 0,
                    'stage':'verify','timed_out':False}
                 for c in ('reference','empty')} for v in ('v1','v2')}
    controls['v1']['empty'].update(stage=stage,verifier_reward_available=available)
    assert scorer.controls_problem(controls)[0]=='harness_error'


def test_removed_tasks_cannot_enter_scored_units():
    policy=json.loads((ROOT/'build/release_policy.json').read_text())
    units=json.loads((ROOT/'build/units.json').read_text())
    assert not set(policy['excluded_tasks']) & {
        row['task_id'] for row in units['units'].values()}
