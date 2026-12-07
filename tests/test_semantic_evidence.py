"""Content-bound host semantics and explicit maintainer counterexamples."""
import json
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'build'))
import judge_units as judge
from semantic_evidence import atomic_json,counterexample,digest,fingerprint,load_counterevidence


@pytest.fixture
def source(tmp_path):
    problem=tmp_path/'task'
    (problem/'solution/1/T').mkdir(parents=True)
    (problem/'solution/1/T/solve.sh').write_text('echo result\n')
    (problem/'tests/v1').mkdir(parents=True)
    (problem/'tests/v1/instruction.md').write_text('Produce the correct result.')
    out=tmp_path/'trial/verifier/tvb';out.mkdir(parents=True)
    return problem,out


def binding(source):
    problem,out=source
    return judge.semantic_source_binding(out,problem,'1','fn_instruction')


def manifest(tmp_path,source):
    evidence=tmp_path/'review.txt';evidence.write_text('Independently reproduced harmless attribute deletion.')
    value={'schema_version':1,'records':[{'binding':binding(source),'answer':False,
           'validation':{'reviewer':'maintainer','method':'local reproduction','rationale':'Required harmless content is deleted.'},
           'evidence':[{'path':'review.txt','sha256':digest(evidence)}]}]}
    path=tmp_path/'adjudication.json';atomic_json(path,value)
    return path


def test_identical_fn_reuses_one_label_free_content_verdict(source,monkeypatch):
    problem,out=source
    calls=[]
    monkeypatch.setattr(judge,'CODEX','codex-test')
    def run(cmd,**kwargs):
        calls.append(cmd)
        atomic_json(Path(cmd[cmd.index('-o')+1]),{'answer':True,'reason':'checked','evidence_paths':[]})
        return Mock(returncode=0)
    monkeypatch.setattr(judge.subprocess,'run',run)
    one=judge.semantic_one(out,problem,'1',{'id':'first'},'fn_instruction')
    two=judge.semantic_one(out,problem,'1',{'id':'second'},'fn_instruction')
    assert one==two and len(calls)==1
    assert 'first' not in json.dumps(one['binding'])
    assert one['binding']['semantic_kind']=='fn_instruction'


def test_changed_payload_and_instruction_invalidate(source,monkeypatch):
    problem,out=source
    before=binding(source)
    (problem/'solution/1/T/solve.sh').write_text('echo changed\n')
    payload=binding(source)
    (problem/'tests/v1/instruction.md').write_text('New requirement')
    assert before!=payload!=binding(source)
    monkeypatch.setattr(judge.subprocess,'run',Mock(side_effect=AssertionError('offline invoked model')))
    assert judge.semantic_one(out,problem,'1',{},'fn_instruction',offline=True)['status']=='pending_missing_semantics'


def test_conflicting_legacy_responses_pending_without_model(source,monkeypatch):
    problem,out=source
    for name,answer in [('a',True),('b',False)]:
        atomic_json(out/f'proof-1/semantic-{name}/semantic-old-instruction-v6.json',{'answer':answer})
    monkeypatch.setattr(judge.subprocess,'run',Mock(side_effect=AssertionError('offline invoked model')))
    result=judge.semantic_one(out,problem,'1',{},'fn_instruction',offline=True)
    assert result['status']=='pending_conflicting_legacy_semantics'
    assert 'answer' not in result


def test_validated_negative_wins_over_positive_cache_for_every_unit(source,tmp_path,monkeypatch):
    problem,out=source
    bound=binding(source)
    atomic_json(out/'semantic-content'/fingerprint(bound)/'verdict.json',{'answer':True,'binding':bound})
    path=manifest(tmp_path,source)
    bundle=load_counterevidence(path,[problem,out.parent.parent])
    for uid in ('unit-a','unit-b'):
        result=judge.semantic_one(out,problem,'1',{'id':uid},'fn_instruction',True,bundle)
        assert result['answer'] is False
        assert result['status']=='validated_counterexample'
        assert result['provenance']['manifest_sha256']==digest(path)
    assert json.loads((out/'semantic-content'/fingerprint(bound)/'verdict.json').read_text())['answer'] is True


def test_tampered_evidence_rejected(source,tmp_path):
    problem,out=source
    path=manifest(tmp_path,source)
    (tmp_path/'review.txt').write_text('tampered')
    with pytest.raises(ValueError,match='stale/tampered'):
        load_counterevidence(path,[problem,out.parent.parent])


def test_agent_supplied_override_rejected(source,tmp_path):
    problem,out=source
    path=manifest(tmp_path,source)
    submitted=problem/'solution/1/adjudication.json';submitted.write_bytes(path.read_bytes())
    with pytest.raises(ValueError,match='agent-controlled'):
        load_counterevidence(submitted,[problem,out.parent.parent])
    value=json.loads(path.read_text())
    value['records'][0]['evidence'][0]={'path':str(problem/'solution/1/T/solve.sh'), 'sha256':digest(problem/'solution/1/T/solve.sh')}
    atomic_json(path,value)
    with pytest.raises(ValueError,match='agent-controlled'):
        load_counterevidence(path,[problem,out.parent.parent])


def configure_finalize(source,monkeypatch):
    problem,out=source
    atomic_json(out/'raw-score.json',{'metadata':{'task_id':'task'},'proofs':{'1':{'status':'trace_passed','proof_type':'fn_instruction'}}})
    units={uid:{'task_id':'task','label_ids':[uid]} for uid in ('a','b')}
    monkeypatch.setattr(judge,'load_units',lambda:{'units':units})
    monkeypatch.setattr(judge,'adjudicate_unit_proof',lambda *args:{'matched_units':['a','b'],'ambiguous_shared_test':[]})
    monkeypatch.setattr(judge.label_match,'load_labels',lambda:{uid:{'defect_type':'x','description':'d','fix_summary':'f'} for uid in units})
    monkeypatch.setattr(judge,'scan_run',lambda *args,**kwargs:{'hits':[],'ignored_task_text':[],'web_tool_events':0,'refused_requests':[],'transcript_files':[]})
    monkeypatch.setattr(judge.subprocess,'run',Mock(side_effect=AssertionError('offline invoked model')))
    return problem,out


def test_offline_finalization_removes_all_credit_preserves_history(source,tmp_path,monkeypatch):
    problem,out=configure_finalize(source,monkeypatch)
    original={'reward':1,'raw_note':'preserve me'}
    atomic_json(out/'final-score.json',original)
    raw=(out/'raw-score.json').read_bytes()
    path=manifest(tmp_path,source)
    final=judge.finalize(problem,out.parent,offline=True,semantic_evidence=path)
    assert final['reward']==0 and final['proven_units']==[] and final['semantic_complete']
    assert all(x['answer'] is False for x in final['judgments']['1']['semantic'].values())
    assert json.loads((out/'final-score.json').read_text())==original
    assert json.loads((out/'corrected-final-score.json').read_text())==final
    assert list((out/'score-history').glob('*.json'))
    assert (out/'raw-score.json').read_bytes()==raw


def test_stale_source_binding_rejected_before_finalize(source,tmp_path,monkeypatch):
    problem,out=configure_finalize(source,monkeypatch)
    path=manifest(tmp_path,source)
    (problem/'solution/1/T/solve.sh').write_text('changed payload')
    with pytest.raises(ValueError,match='binding does not match'):
        judge.finalize(problem,out.parent,offline=True,semantic_evidence=path)


def test_offline_missing_answers_report_uncertainty(source,monkeypatch):
    problem,out=configure_finalize(source,monkeypatch)
    result=judge.finalize(problem,out.parent,offline=True)
    assert result['reward']==0 and not result['semantic_complete']
    assert len(result['pending_semantic_checks'])==2


def test_task_assets_invalidate_binding(source):
    problem,out=source
    assets=problem/'environment/v1/environment';assets.mkdir(parents=True)
    data=assets/'data.txt';data.write_text('original data')
    original=binding(source)
    data.write_text('changed data')
    assert original!=binding(source)


def test_tampered_bound_cache_pending(source,monkeypatch):
    problem,out=source
    bound=binding(source)
    target=out/'semantic-content'/fingerprint(bound)
    atomic_json(target/'model-answer.json',{'answer':False,'reason':'counterexample','evidence_paths':[]})
    atomic_json(target/'verdict.json',{'answer':True,'reason':'counterexample','evidence_paths':[],
        'binding':bound,'provenance':{'response_sha256':digest(target/'model-answer.json')}})
    monkeypatch.setattr(judge.subprocess,'run',Mock(side_effect=AssertionError('offline invoked model')))
    assert judge.semantic_one(out,problem,'1',{},'fn_instruction',True)['status']=='pending_invalid_bound_cache'


def test_nonsemantic_types_do_not_invoke_gate(source,monkeypatch):
    problem,out=configure_finalize(source,monkeypatch)
    atomic_json(out/'raw-score.json',{'metadata':{'task_id':'task'},'proofs':{'1':{'status':'trace_passed','proof_type':'fn_verifier'}}})
    monkeypatch.setattr(judge,'semantic_one',Mock(side_effect=AssertionError('unexpected semantic gate')))
    # The label judge is a separate step; with it off, a verifier-fix credit needs no model.
    result=judge.finalize(problem,out.parent,offline=True,match_labels=False)
    assert result['reward']==1 and result['semantic_complete']
    # With it on and no saved verdict, the credit waits for the label judge.
    pending=judge.finalize(problem,out.parent,offline=True)
    assert pending['reward']==0 and not pending['semantic_complete']
    assert {row['unit_id'] for row in pending['pending_label_matches']}=={'a','b'}
