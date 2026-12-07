"""A saved-submission scorer replay replaces only its source verdict."""
import importlib.util
from pathlib import Path
import pytest
import hashlib
import json


SPEC = importlib.util.spec_from_file_location(
    'aggregate', Path(__file__).resolve().parents[1] / 'results/aggregate.py')
aggregate = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(aggregate)


def test_corrected_score_requires_matching_original_and_finished_semantics(tmp_path):
    original=tmp_path/'final-score.json';original.write_text('{"reward":1}')
    corrected=tmp_path/'corrected-final-score.json'
    score={'reward':0,'semantic_complete':True,'reward_status':'complete',
           'original_final_score_sha256':hashlib.sha256(original.read_bytes()).hexdigest()}
    corrected.write_text(json.dumps(score))
    assert aggregate.effective_score(original)==(corrected,score)
    score.update(semantic_complete=False,reward_status='provisional_lower_bound_pending_semantics')
    corrected.write_text(json.dumps(score))
    with pytest.raises(RuntimeError,match='pending semantic'):
        aggregate.effective_score(original)
    score.update(semantic_complete=True,reward_status='complete')
    corrected.write_text(json.dumps(score));original.write_text('{"reward":0.5}')
    with pytest.raises(RuntimeError,match='preserved original'):
        aggregate.effective_score(original)

def test_latest_scorer_replay_is_authoritative(tmp_path):
    rows = []
    for run in ('D1-p1-045', 'D1-p1-045-rs1', 'D1-p1-045-rs2'):
        jobs = tmp_path / run / 'jobs'
        jobs.mkdir(parents=True)
        if '-rs' in run:
            (jobs.parent / 'rescore-source.json').write_text('{}')
        rows.append({'id': run, 'raw_path': str(jobs)})
    chosen = aggregate.authoritative_score_row(rows, 'D1', 1, 'task')
    assert chosen['id'] == 'D1-p1-045-rs2'


def test_scorer_replay_cannot_supersede_different_agent_attempt(tmp_path):
    rows=[]
    for run in ('D1-p1-045-rs1','D1-p1-045-r2'):
        jobs=tmp_path/run/'jobs'
        jobs.mkdir(parents=True)
        if run.endswith('-rs1'):
            (jobs.parent/'rescore-source.json').write_text('{}')
        rows.append({'id':run,'raw_path':str(jobs)})
    with pytest.raises(RuntimeError,match='overlaps another agent submission'):
        aggregate.authoritative_score_row(rows,'D1',1,'task')
