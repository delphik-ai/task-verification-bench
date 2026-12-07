#!/usr/bin/env python3
"""Recount three-round proof and historical finding results by evaluation unit."""
import argparse
import csv
import hashlib
import json
import re
import statistics
import sys
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'build'))
from judge_units import adjudication_code_sha256


def effective_score(original: Path):
    """Prefer an explicit correction, validating its original and completeness."""
    corrected=original.with_name('corrected-final-score.json')
    path=corrected if corrected.is_file() else original
    score=json.loads(path.read_text())
    if path==corrected and original.is_file():
        expected=hashlib.sha256(original.read_bytes()).hexdigest()
        if score.get('original_final_score_sha256')!=expected:
            raise RuntimeError('corrected score does not bind the preserved original')
    if score.get('semantic_complete') is not True or score.get('reward_status')!='complete':
        raise RuntimeError('pending semantic judgment is not a measured failure or final performance score')
    return path,score


def scored_units(root):
    unit_doc=json.loads((root/'build/units.json').read_text())
    units={}
    for unit_id,unit in unit_doc['units'].items():
        units[unit_id]={'kind':unit['kind'],
                        'task':unit['task_id'].replace('/','__'),
                        'label_ids':unit['label_ids']}
    labels={}
    for path in sorted((root/'labels').glob('*.json')):
        document=json.loads(path.read_text())
        for task in document['tasks']:
            for label in task['labels']:
                if label.get('scored'):
                    labels[label['id']]=label['unit_id']
    if labels!=unit_doc['label_to_unit']:
        raise RuntimeError('labels/ and units.json disagree')
    return units,labels


def median_range(values):
    return {'median':statistics.median(values),'min':min(values),'max':max(values),
            'round_values':values}


def old_found(path,arm,label_to_unit):
    data=json.loads(path.read_text())
    if arm=='engine':return {label_to_unit[label] for label,entry in data['labels'].items()
                             if label in label_to_unit and entry.get('found') is True}
    return {label_to_unit[label] for task in data['tasks'].values() for label,entry in task.items()
            if label in label_to_unit and entry.get('found') is True}


def run_score(row):
    root=Path(row['raw_path'])/row['id']
    files=list(root.glob('*/verifier/tvb/final-score.json'))
    if len(files)!=1:
        raise RuntimeError(f'{row["id"]}: expected one final-score.json, found {len(files)}')
    original=files[0]
    score_path,final=effective_score(original)
    repo=Path(__file__).resolve().parents[1]
    table_sha=hashlib.sha256((repo/'build/label_tests.json').read_bytes()).hexdigest()
    unit_sha=hashlib.sha256((repo/'build/units.json').read_bytes()).hexdigest()
    code_sha=adjudication_code_sha256()
    if (final.get('schema_version')!=5 or
            final.get('label_test_table_sha256')!=table_sha or
            final.get('unit_table_sha256')!=unit_sha or
            final.get('adjudication_code_sha256')!=code_sha):
        raise RuntimeError(f'{row["id"]}: stale unit adjudication')
    raw=json.loads(files[0].with_name('raw-score.json').read_text())
    if final.get('raw_score_sha256')!=hashlib.sha256(files[0].with_name('raw-score.json').read_bytes()).hexdigest():
        raise RuntimeError(f'{row["id"]}: corrected score refers to different raw execution evidence')
    if final.get('upstream_disqualified') is not bool(
            raw.get('direct_upstream_hits') or final.get('direct_upstream_hits')):
        raise RuntimeError(f'{row["id"]}: stale upstream access gate')
    if final.get('upstream_disqualified') and final.get('proven_units'):
        raise RuntimeError(f'{row["id"]}: upstream-disqualified units credited')
    for number,proof in raw.get('proofs',{}).items():
        if proof.get('proof_type') not in ('fp','fn_instruction'):
            continue
        judgment=final.get('judgments',{}).get(number,{})
        version='task-work-v3' if proof['proof_type']=='fp' else 'old-instruction-v6'
        if any(judgment.get('semantic',{}).get(unit,{}).get('prompt_version')!=version
               for unit in judgment.get('matched_units',[])):
            raise RuntimeError(f'{row["id"]} proof {number}: stale semantic prompt')
    outside=sum(proof.get('status')=='trace_passed' and
                final['judgments'].get(number,{}).get('status') in
                ('no_label_test_failure','unmatched')
                for number,proof in raw['proofs'].items())
    ambiguous=sum(len(judgment.get('ambiguous_shared_test',[]))
                  for judgment in final['judgments'].values())
    blocked=sum(judgment.get('status')=='blocked_by_other_defect'
                for judgment in final['judgments'].values())
    unstable=sum(judgment.get('status')=='unstable'
                 for judgment in final['judgments'].values())
    trial=next(root.glob('*/result.json'))
    outer=json.loads(trial.read_text())
    agent=outer.get('agent_result') or {}
    agent_source_run_id=None
    source_base=root.parent.parent
    for _ in range(3):
        manifest=source_base/'rescore-source.json'
        if not manifest.is_file():break
        source_id=json.loads(manifest.read_text())['source_run_id']
        agent_source_run_id=source_id
        source_base=source_base.parent/source_id
        original=next((source_base/'jobs'/source_id).glob('*/result.json'),None)
        if original is not None:
            source_agent=json.loads(original.read_text()).get('agent_result') or {}
            if source_agent:
                agent=source_agent
                break
    return {'proven':set(final['proven_units']),
            'outside_label_proofs':outside,
            'ambiguous_shared_test_failures':ambiguous,
            'blocked_by_other_defect_proofs':blocked,
            'unstable_proofs':unstable,
            'submitted_proofs':len(raw['proofs']),
            'model_api_equivalent_usd':float((outer.get('agent_result') or {}).get('cost_usd') or 0),
            'agent_source_run_id':agent_source_run_id,
            'input_tokens':agent.get('n_input_tokens'),
            'cache_tokens':agent.get('n_cache_tokens'),
            'output_tokens':agent.get('n_output_tokens'),
            'final_score_path':str(score_path),
            'final_score_sha256':hashlib.sha256(score_path.read_bytes()).hexdigest(),
            'raw_score_sha256':hashlib.sha256(files[0].with_name('raw-score.json').read_bytes()).hexdigest()}


def api_cost_from_row(row):
    result=next((Path(row['raw_path'])/row['id']).glob('*/result.json'),None)
    if result is None:return 0.0
    outer=json.loads(result.read_text())
    return float((outer.get('agent_result') or {}).get('cost_usd') or 0)


def authoritative_score_row(successful, prefix, round_no, task):
    scorer_only=[row for row in successful
                 if (Path(row['raw_path']).parent/'rescore-source.json').is_file()]
    if scorer_only:
        # A scorer-only replay replaces the verdict of the same saved agent
        # submission while all prior attempts remain in cost/time totals.
        roots={re.sub(r'-rs[12]$','',row['id']) for row in successful}
        if len(roots)!=1:
            raise RuntimeError(f'{prefix} p{round_no} {task}: scorer replay overlaps another agent submission')
        return max(scorer_only, key=lambda row: int(
            re.search(r'-rs([12])$', row['id']).group(1)) if
            re.search(r'-rs([12])$', row['id']) else 0)
    if len(successful)!=1:
        raise RuntimeError(f'{prefix} p{round_no} {task}: multiple terminal scores')
    return successful[0]


def arm_rounds(rows,prefix,units,task_names,allow_missing,expected_sessions=None):
    by_id={r['id']:r for r in rows if r['stage']==prefix+'_full'}
    failed_statuses={'running','harness_error','harbor_failed','judge_error','resource_limit'}
    output=[]
    for round_no in (1,2,3):
        one=[];proven=set();outside=0;ambiguous=0;blocked=0;unstable=0
        submitted=0;api=0;modal=0;seconds=0
        for task in task_names:
            matching=[r for r in by_id.values()
                      if r['task_id']==task and r['id'].startswith(f'{prefix}-p{round_no}-')]
            if not matching:
                if not allow_missing:raise RuntimeError(f'{prefix} p{round_no} {task}: missing job')
                if (round_no,task) in (expected_sessions or set()):
                    raise RuntimeError(f'{prefix} p{round_no} {task}: mapped session missing')
                one.append({'task':task,'status':'no_mapped_finding','proven_units':[],
                            'seconds':0,'modal_usd_actual':0,'model_api_equivalent_usd':0})
                continue
            successful=[r for r in matching if r['status'] not in failed_statuses]
            if not successful:
                raise RuntimeError(f'{prefix} p{round_no} {task}: no usable score among {[r["id"] for r in matching]}')
            row=authoritative_score_row(successful,prefix,round_no,task)
            if row['status'] in failed_statuses:
                raise RuntimeError(f'{row["id"]}: unresolved {row["status"]}')
            retry_rows=[r for r in matching if r is not row]
            if any(r['status']=='running' for r in retry_rows):
                raise RuntimeError(f'{prefix} p{round_no} {task}: retry still running')
            if any(not r['modal_usd_actual'] for r in retry_rows):
                raise RuntimeError(f'{prefix} p{round_no} {task}: retry billing missing')
            retry_cost=sum(float(r['modal_usd_actual']) for r in retry_rows)
            retry_api=sum(api_cost_from_row(r) for r in retry_rows)
            retry_seconds=sum(float(r['seconds'] or 0) for r in retry_rows)
            score=run_score(row)
            confirmed=score['proven']&units.keys()
            proven|=confirmed
            outside+=score['outside_label_proofs'];submitted+=score['submitted_proofs']
            ambiguous+=score['ambiguous_shared_test_failures']
            blocked+=score['blocked_by_other_defect_proofs']
            unstable+=score['unstable_proofs']
            if not row['modal_usd_actual']:
                raise RuntimeError(f'{row["id"]}: final Modal billing missing')
            cost=float(row['modal_usd_actual']);modal+=cost+retry_cost
            wall=float(row['seconds']);seconds+=wall+retry_seconds
            api+=score['model_api_equivalent_usd']+retry_api
            one.append({'task':task,'run_id':row['id'],'status':row['status'],
                        'proven_units':sorted(confirmed),
                        'submitted_proofs':score['submitted_proofs'],
                        'outside_label_proofs':score['outside_label_proofs'],
                        'ambiguous_shared_test_failures':score['ambiguous_shared_test_failures'],
                        'blocked_by_other_defect_proofs':score['blocked_by_other_defect_proofs'],
                        'unstable_proofs':score['unstable_proofs'],
                        'seconds':wall,'retry_seconds':round(retry_seconds,3),
                        'modal_usd_actual':cost,
                        'retry_run_ids':[r['id'] for r in retry_rows],
                        'retry_modal_usd_actual':round(retry_cost,8),
                        'retry_model_api_equivalent_usd':round(retry_api,8),
                        'model_api_equivalent_usd':score['model_api_equivalent_usd'],
                        'agent_source_run_id':score['agent_source_run_id'],
                        'input_tokens':score['input_tokens'],
                        'cache_tokens':score['cache_tokens'],
                        'output_tokens':score['output_tokens'],
                        'final_score_sha256':score['final_score_sha256'],
                        'raw_score_sha256':score['raw_score_sha256']})
        output.append({'round':round_no,'proven_units':sorted(proven),
                       'proven_count':len(proven),'submitted_proofs':submitted,
                       'outside_label_proofs':outside,'modal_usd_actual':round(modal,8),
                       'ambiguous_shared_test_failures':ambiguous,
                       'blocked_by_other_defect_proofs':blocked,
                       'unstable_proofs':unstable,
                       'model_api_equivalent_usd':round(api,8),
                       'host_wall_seconds_sum':round(seconds,3),
                       'tasks':one})
    return output


def summarize(rounds,units):
    groups={'all':set(units),
            'fp':{k for k,v in units.items() if v['kind']=='fp'},
            'fn':{k for k,v in units.items() if v['kind']=='fn'},
            'infra':{k for k,v in units.items() if v['kind']=='infra'}}
    recall={}
    for group,members in groups.items():
        counts=[len(set(r['proven_units'])&members) for r in rounds]
        recall[group]={'denominator':len(members),'proven_count':median_range(counts),
                       'recall':median_range([n/len(members) if members else 0
                                               for n in counts])}
    task_rounds=sum(len(r['tasks']) for r in rounds)
    return {'recall':recall,
            'modal_usd_total':round(sum(r['modal_usd_actual'] for r in rounds),8),
            'modal_usd_per_task_round':round(sum(r['modal_usd_actual'] for r in rounds)/task_rounds,8),
            'model_api_equivalent_usd_total':round(sum(r['model_api_equivalent_usd'] for r in rounds),8),
            'model_api_equivalent_usd_per_task_round':round(sum(r['model_api_equivalent_usd'] for r in rounds)/task_rounds,8),
            'host_wall_seconds_per_task_round':round(sum(r['host_wall_seconds_sum'] for r in rounds)/task_rounds,3),
            'outside_label_proofs':sum(r['outside_label_proofs'] for r in rounds),
            'ambiguous_shared_test_failures':sum(r.get('ambiguous_shared_test_failures',0)
                                                   for r in rounds),
            'blocked_by_other_defect_proofs':sum(r.get('blocked_by_other_defect_proofs',0)
                                                  for r in rounds),
            'unstable_proofs':sum(r.get('unstable_proofs',0) for r in rounds)}


def account_excluded_task_attempts(summary,rows,prefix,task_names):
    """Charge D work begun before C froze even if its task left the denominator."""
    excluded=[row for row in rows if row['stage']==prefix+'_full'
              and row['task_id'] not in task_names]
    if any(row['status']=='running' or not row['modal_usd_actual'] for row in excluded):
        raise RuntimeError(f'{prefix}: excluded-task attempt still running or unbilled')
    extra_modal=sum(float(row['modal_usd_actual']) for row in excluded)
    extra_api=sum(api_cost_from_row(row) for row in excluded)
    extra_seconds=sum(float(row['seconds'] or 0) for row in excluded)
    task_rounds=3*len(task_names)
    summary['excluded_task_run_ids']=sorted(row['id'] for row in excluded)
    summary['excluded_task_modal_usd']=round(extra_modal,8)
    summary['excluded_task_host_seconds']=round(extra_seconds,3)
    summary['modal_usd_total_all_attempts']=round(summary['modal_usd_total']+extra_modal,8)
    summary['modal_usd_per_task_round_all_attempts']=round(
        (summary['modal_usd_total']+extra_modal)/task_rounds,8)
    summary['model_api_equivalent_usd_total_all_attempts']=round(
        summary['model_api_equivalent_usd_total']+extra_api,8)
    summary['model_api_equivalent_usd_per_task_round_all_attempts']=round(
        (summary['model_api_equivalent_usd_total']+extra_api)/task_rounds,8)
    summary['host_wall_seconds_per_task_round_all_attempts']=round(
        summary['host_wall_seconds_per_task_round']+extra_seconds/task_rounds,3)
    return summary


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--repo',type=Path,default=Path(__file__).resolve().parents[1])
    parser.add_argument('--ledger',type=Path,required=True)
    parser.add_argument('--old-arms',type=Path,required=True)
    parser.add_argument('--d2-manifest',type=Path,required=True)
    parser.add_argument('--out',type=Path,required=True)
    args=parser.parse_args()
    units,label_to_unit=scored_units(args.repo)
    tasks=sorted({v['task'] for v in units.values()})
    rows=list(csv.DictReader(args.ledger.open(),delimiter='\t'))
    manifest=json.loads(args.d2_manifest.read_text())
    expected_d2={(int(s['round']),f"{s['split']}__{s['task']}")
                 for s in manifest['sessions']
                 if any(label in label_to_unit
                        for finding in s['mapped_findings']
                        for label in finding['mapped_label_ids'])}
    arms={}
    for name,prefix,missing in [('simple_codex','D1',False),
                                ('engine_proof_stage','D2',True)]:
        rounds=arm_rounds(rows,prefix,units,tasks,missing,
                          expected_d2 if missing else None)
        summary=summarize(rounds,units)
        arms[name]={'rounds':rounds,
                    'summary':account_excluded_task_attempts(
                        summary,rows,prefix,set(tasks))}
    historical={}
    for arm in ('engine','simple-gpt','harbor-gpt'):
        rounds=[]
        for number in (1,2,3):
            matched=old_found(args.old_arms/arm/'matches'/f'p{number}.json',arm,label_to_unit)
            rounds.append({'round':number,'found_units':sorted(matched),
                           'found_count':len(matched)})
        historical[arm]={'rounds':rounds,
                         'summary':summarize([{'proven_units':r['found_units'],
                                               'modal_usd_actual':0,
                                               'model_api_equivalent_usd':0,
                                               'host_wall_seconds_sum':0,
                                               'outside_label_proofs':0,
                                               'tasks':[None]*len(tasks)}
                                              for r in rounds],units)['recall']}
    doc={'schema_version':2,'denominator':len(units),'scored_label_count':len(label_to_unit),
         'task_count':len(tasks),'units':units,'label_to_unit':label_to_unit,
         'arms':arms,'historical_found':historical,
         'historical_basis':'p1-p3 old LLM matching, mapped to final scored units',
         'engine_basis':'historical b287702 audit plus new proof-stage sessions'}
    args.out.parent.mkdir(parents=True,exist_ok=True)
    args.out.write_text(json.dumps(doc,indent=2,sort_keys=True)+'\n')
    print(len(label_to_unit),'labels,',len(units),'units,',len(tasks),'tasks; wrote',args.out)


if __name__=='__main__':main()
