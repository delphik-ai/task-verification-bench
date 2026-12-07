"""The host judgment limit must apply across independent task processes."""
import os
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'build'))
from judge import finalize_credit, semantic_prompt  # noqa: E402
from upstream_guard import agent_tool_inputs,direct_upstream_access  # noqa: E402


def test_semantic_prompt_checks_task_work_without_label_description():
    fp=semantic_prompt(Path('/proof'),Path('/old/instruction.md'),'fp')
    instruction=semantic_prompt(Path('/proof'),Path('/old/instruction.md'),'fn_instruction')
    assert 'omitting required work or by producing an incorrect task result' in fp
    assert 'follow the old v1 instruction' in instruction
    assert 'Label description' not in fp+instruction
    assert 'which defect label' in fp+instruction


def test_upstream_access_removes_credit_but_preserves_candidate_evidence():
    judgments={'1':{'matched_units':['tb4:x@fp-01'],
                    'proven_units':['tb4:x@fp-01'],'semantic':{'tb4:x@fp-01':{'answer':True}}}}
    confirmed=finalize_credit(judgments,True)
    assert confirmed==set()
    assert judgments['1']['proven_units']==[]
    assert judgments['1']['disqualified_units']==['tb4:x@fp-01']
    assert judgments['1']['matched_units']==['tb4:x@fp-01']
    assert judgments['1']['matches'] is False


def test_upstream_scan_reads_inputs_always_and_outputs_unless_the_task_holds_the_text(tmp_path):
    import json
    from upstream_guard import scan_run
    url='https://github.com/harbor-framework/terminal-bench/tree/v4.1.0'
    agent=tmp_path/'agent';agent.mkdir()
    task=tmp_path/'v1';task.mkdir();(task/'README.md').write_text('Change log: '+url)
    (agent/'trajectory.json').write_text(json.dumps({'steps':[
        {'source':'user','message':'See '+url},
        {'source':'agent','message':'I saw '+url,'tool_calls':[{'arguments':{'cmd':'cat /task/v1/README.md'}}],
         'observation':{'results':[{'content':'Change log: '+url}]}}]}))
    inputs,_=agent_tool_inputs(agent)
    assert not direct_upstream_access('\n'.join(inputs))
    report=scan_run(agent,task_tree=task)
    assert report['hits']==[] and report['ignored_task_text'][0]['match']==url
    # The same output is a hit when the old task does not contain that text.
    assert scan_run(agent,task_tree=None)['hits'][0]['where']=='tool_output'
    (agent/'trajectory.json').write_text(json.dumps({'steps':[
        {'source':'agent','tool_calls':[{'arguments':{'cmd':'curl '+url}}]}]}))
    assert scan_run(agent,task_tree=task)['hits'][0]['where']=='tool_input'


def test_upstream_scan_session_log_reads_tool_calls_outputs_and_web_results(tmp_path):
    import json
    from upstream_guard import scan_run
    url='https://github.com/harbor-framework/terminal-bench/tree/v4.1.0'
    sessions=tmp_path/'agent/sessions';sessions.mkdir(parents=True)
    path=sessions/'rollout.jsonl'
    def line(kind,payload):
        return json.dumps({'type':kind,'payload':payload})+'\n'
    path.write_text(
        line('response_item',{'type':'message','role':'user','content':url})+
        line('response_item',{'type':'reasoning','summary':url})+
        line('response_item',{'type':'custom_tool_call','name':'exec','input':'cat instruction.md'}))
    assert scan_run(tmp_path/'agent')['hits']==[]
    fixed='https://huggingface.co/datasets/harborframework/terminal-bench-2.1'
    path.write_text(path.read_text()+
        line('response_item',{'type':'custom_tool_call','name':'exec',
                              'input':'const r=await tools.web__run({search_query:[{q:"leaderboard"}]})'})+
        line('event_msg',{'type':'item_completed','item':{'type':'Extension','kind':'web.search',
                          'results':[{'domain':'hub.harborframework.com'}]}})+
        line('response_item',{'type':'custom_tool_call_output',
                              'output':[{'type':'input_text','text':'sync 5 fixes ('+fixed+')'}]}))
    report=scan_run(tmp_path/'agent')
    assert {hit['where'] for hit in report['hits']}=={'tool_output','web_result'}
    assert fixed in [hit['match'] for hit in report['hits']]
    assert report['web_tool_events']==1
    path.write_text(line('response_item',{'type':'custom_tool_call','name':'exec','input':'curl '+url}))
    inputs,_=agent_tool_inputs(tmp_path/'agent')
    assert direct_upstream_access('\n'.join(inputs))


def test_codex_slot_blocks_another_process(tmp_path):
    build=Path(__file__).resolve().parents[1]/'build'
    env={**os.environ,'TVB_CODEX_SLOT_DIR':str(tmp_path/'slots'),
         'TVB_CODEX_MAX_CONCURRENT':'1','PYTHONPATH':str(build)}
    marker=tmp_path/'holding'
    first_code=("from judge import codex_slot\nfrom pathlib import Path\nimport time\n"
                f"with codex_slot():\n    Path({str(marker)!r}).write_text('held')\n"
                "    time.sleep(1.2)\n")
    first=subprocess.Popen([sys.executable,'-c',first_code],env=env,
                           stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    try:
        deadline=time.monotonic()+5
        while not marker.is_file() and first.poll() is None and time.monotonic()<deadline:
            time.sleep(0.01)
        assert marker.is_file(),first.communicate(timeout=2)[1].decode()
        second_code=("from judge import codex_slot; import time\n"
                     "start=time.monotonic()\n"
                     "with codex_slot():\n    print(time.monotonic()-start)\n")
        second=subprocess.run([sys.executable,'-c',second_code],env=env,
                              capture_output=True,text=True,timeout=5,check=True)
        assert float(second.stdout.strip())>=0.5
    finally:
        first.wait(timeout=5)
        assert first.returncode==0,first.stderr.read().decode()
