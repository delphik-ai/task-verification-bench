"""Private rehearsal and final replay retain the same input and log evidence."""
import hashlib
import importlib.util
import io
import json
import sys
from pathlib import Path

import pytest

RUNTIME=Path(__file__).resolve().parents[1]/'build/tvb_runtime'
sys.path.insert(0,str(RUNTIME))
import nested
import proof_files


def test_nested_workers_fit_outer_cpu_and_memory():
    meta={'cpu_cores':2,'memory_mb':6144,'nested_cpu_v1':2,'nested_cpu_v2':2,
          'nested_memory_mb_v1':4096,'nested_memory_mb_v2':4096}
    assert nested.nested_worker_limit(meta)==1
    assert nested.nested_worker_limit({**meta,'cpu_cores':4,'memory_mb':10240})==2
    assert nested.nested_worker_limit({**meta,'cpu_cores':4,'memory_mb':6144})==1
    assert nested.nested_worker_limit({'cpu_cores':2})==1


def test_input_snapshot_survives_later_agent_revision(tmp_path):
    solution=tmp_path/'solution';solution.mkdir()
    solve=solution/'solve.sh';solve.write_text('original witness');solve.chmod(0o755)
    run=tmp_path/'run';run.mkdir()
    manifest=nested.record_input(run,solution,version='v1',force_build=True,
                                 timeout_sec=100,submitted=True)
    solve.write_text('changed after private run')
    assert (run/'submitted-solution/solve.sh').read_text()=='original witness'
    assert manifest['files'][0]['sha256']==hashlib.sha256(b'original witness').hexdigest()
    assert manifest['files'][0]['executable']
    assert json.loads((run/'input-manifest.json').read_text())==manifest


@pytest.mark.parametrize('claim', [{'force_build':'false'},
                                  {'proof_type':'fp','force_build':True}])
def test_invalid_force_build_never_changes_private_or_scored_execution(tmp_path,claim):
    (tmp_path/'claim.json').write_text(json.dumps(claim))
    with pytest.raises(ValueError,match='force_build'):
        proof_files.read_claim(tmp_path)


def test_agent_runner_returns_the_result_and_writes_nothing_the_agent_can_read(tmp_path,monkeypatch):
    agent_runner=RUNTIME/'agent_runner'
    monkeypatch.syspath_prepend(str(agent_runner))
    for name in ('nested','proof_files'):monkeypatch.delitem(sys.modules,name,raising=False)
    spec=importlib.util.spec_from_file_location('agent_runner_test',agent_runner/'runner.py')
    runner=importlib.util.module_from_spec(spec);spec.loader.exec_module(runner)
    for name in ('nested','proof_files'):monkeypatch.delitem(sys.modules,name,raising=False)
    proofs=tmp_path/'proofs';variant=proofs/'1/T';variant.mkdir(parents=True)
    (variant/'solve.sh').write_text('#!/bin/sh\n')
    (proofs/'1/claim.json').write_text(json.dumps({'proof_type':'infra','force_build':True}))
    monkeypatch.setattr(runner,'PROOFS',proofs)
    monkeypatch.setattr(runner,'task_wall_limit',lambda task:1000)
    monkeypatch.setattr(runner.tomllib,'loads',lambda text:{'task':{'name':'example'}})
    path_type=type(RUNTIME)
    read_text=path_type.read_text
    monkeypatch.setattr(path_type,'read_text',lambda p,*a,**kw:
        '' if p==Path('/task/v1/task.toml') else read_text(p,*a,**kw))
    calls=[]
    def execute(task,solution,version,run_id,limit,**kwargs):
        calls.append((version,kwargs))
        return {'run_id':run_id,'version':version,'reward':0,'stage':'verify','timed_out':False,'log':''}
    monkeypatch.setattr(runner,'run_version',execute)
    before=sorted(p.relative_to(proofs).as_posix() for p in proofs.rglob('*'))
    handler=object.__new__(runner.Handler)
    body=json.dumps({'proof_path':str(proofs/'1'),'variant':'T'}).encode()
    handler.path='/v1/runs';handler.headers={'Content-Length':str(len(body))}
    handler.rfile=io.BytesIO(body)
    responses=[];handler._send=lambda status,obj:responses.append((status,obj))
    handler.do_POST()
    assert responses[0][0]==200, responses
    # Private runs take no options from the claim and add no path to the response.
    assert calls==[('v1',{})]
    assert 'artifact_path' not in responses[0][1]
    assert sorted(p.relative_to(proofs).as_posix() for p in proofs.rglob('*'))==before
    source=(agent_runner/'runner.py').read_text()
    assert '_tvb_private_runs' not in source and 'preserve_execution' not in source
