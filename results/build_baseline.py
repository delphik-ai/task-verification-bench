#!/usr/bin/env python3
"""Publish one compact C trace record per scored evaluation unit."""
import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'build'))
from judge_units import adjudication_code_sha256


def digest(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def tree_digest(path):
    h=hashlib.sha256()
    for file in sorted(path.rglob('*')):
        if file.is_symlink():raise RuntimeError(f'symlink in proof: {file}')
        if file.is_file():
            h.update(str(file.relative_to(path)).encode()+b'\0')
            h.update(file.read_bytes())
    return h.hexdigest()


def scored():
    doc=json.loads((ROOT/'build/units.json').read_text())
    return {uid:{'kind':unit['kind'],'task':unit['task_id'].replace('/','__'),
                 'label_ids':unit['label_ids']}
            for uid,unit in doc['units'].items()}


def compact(run):
    return {'stage':run['stage'],'reward':run['reward'],
            'run_id':run['run_id'],'version':run['version'],
            'image_digest':run.get('image_digest'),
            'elapsed_sec':run.get('elapsed_sec')}


def proof_trace(proof,execution_index=None):
    kind=proof['proof_type']
    if kind=='fn_instruction':
        if 'T_v1' in proof:
            return {'T_v1':compact(proof['T_v1']),
                    'T_prime_v1':compact(proof['T_prime_v1']),
                    'T_prime_v2':compact(proof['T_prime_v2'])}
        if execution_index is None:raise RuntimeError('old instruction proof lacks index')
        candidates=[run for run in execution_index
                    if run['run_id'].startswith('proof-Tprime-v2-')]
        if len(candidates)!=1:raise RuntimeError('old Tprime-v2 trace absent')
        return {'T_v1':compact(proof['v1']),'T_prime_v1':compact(proof['v2']),
                'T_prime_v2':compact(candidates[0])}
    if kind=='infra':
        return {'v1':[compact(x) for x in proof['v1']],
                'v2':[compact(x) for x in proof['v2']]}
    return {'v1':compact(proof['v1']),'v2':compact(proof['v2'])}


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--index',type=Path,required=True)
    ap.add_argument('--reused-dir',type=Path)
    ap.add_argument('--out',type=Path,required=True)
    a=ap.parse_args()
    units=scored();index=json.loads(a.index.read_text())
    table_hash=digest(ROOT/'build/label_tests.json')
    unit_hash=digest(ROOT/'build/units.json')
    code_hash=adjudication_code_sha256()
    unit_for=json.loads((ROOT/'build/units.json').read_text())['label_to_unit']
    for path in (a.reused_dir.glob('*.json') if a.reused_dir else []):
        manifest=json.loads(path.read_text());records=manifest['records']
        original_raw=Path(records['raw-score.json'][0]['path'])
        original_final=Path(records['final-score.json'][0]['path'])
        if digest(original_raw)!=records['raw-score.json'][0]['sha256'] or \
           digest(original_final)!=records['final-score.json'][0]['sha256']:
            raise RuntimeError(f'{path.stem}: reused source record hash changed')
        if manifest['label_id'] not in unit_for:
            # Its original proof stays in the archive after a later release
            # decision excludes the entire task from this score.
            continue
        task_id=json.loads(original_raw.read_text())['metadata']['task_id'].replace('/','__')
        rejudged=a.reused_dir.parent/'rejudged-reuse'/path.stem/task_id/'verifier/tvb'
        raw_path=rejudged/'raw-score.json';final_path=rejudged/'final-score.json'
        if not raw_path.is_file() or not final_path.is_file():
            raise RuntimeError(f'{path.stem}: function-level rejudgment missing')
        unit_id=unit_for[manifest['label_id']]
        index[unit_id]={
            'run_id':path.stem,'proof_number':'1',
            'source_label_id':manifest['label_id'],
            'raw_score_path':str(raw_path),
            'raw_score_sha256':digest(raw_path),
            'final_score_path':str(final_path),
            'final_score_sha256':digest(final_path),
            'goal1_original_raw_score_path':str(original_raw),
            'goal1_original_raw_score_sha256':records['raw-score.json'][0]['sha256'],
            'goal1_original_final_score_path':str(original_final),
            'goal1_original_final_score_sha256':records['final-score.json'][0]['sha256'],
            'execution_index_path':records['execution-index.json'][0]['path'],
            'execution_index_sha256':records['execution-index.json'][0]['sha256']}
    if set(index)!=set(units):
        raise RuntimeError(f'baseline evidence mismatch: missing={sorted(set(units)-set(index))}')
    results={}
    for unit_id,meta in sorted(units.items()):
        entry=index[unit_id];raw_path=Path(entry['raw_score_path'])
        final_path=Path(entry['final_score_path'])
        if digest(raw_path)!=entry['raw_score_sha256'] or digest(final_path)!=entry['final_score_sha256']:
            raise RuntimeError(f'{unit_id}: raw record hash changed')
        raw=json.loads(raw_path.read_text());final=json.loads(final_path.read_text())
        number=entry['proof_number'];proof=raw['proofs'][number]
        executions=None
        if 'execution_index_path' in entry:
            path=Path(entry['execution_index_path'])
            if digest(path)!=entry['execution_index_sha256']:
                raise RuntimeError(f'{unit_id}: execution index hash changed')
            executions=json.loads(path.read_text())
        label=entry['source_label_id']
        published=ROOT/'build/baseline_proofs'/meta['task']/label
        if not published.is_dir():raise RuntimeError(f'{unit_id}: published proof missing')
        judgment=final['judgments'].get(number,{})
        version='task-work-v3' if proof['proof_type']=='fp' else 'old-instruction-v6'
        semantic_current=(proof['proof_type'] not in ('fp','fn_instruction') or
                          all(judgment.get('semantic',{}).get(candidate,{}).get('prompt_version')==version
                              for candidate in judgment.get('matched_units',[])))
        if final.get('schema_version')!=5 or \
           final.get('label_test_table_sha256')!=table_hash or \
           final.get('unit_table_sha256')!=unit_hash or \
           final.get('adjudication_code_sha256')!=code_hash or \
           final.get('upstream_disqualified') is not False or \
           proof['status']!='trace_passed' or \
           not semantic_current or \
           final.get('upstream_disqualified') or \
           unit_id not in judgment.get('proven_units',[]):
            raise RuntimeError(f'{unit_id}: baseline trace or judgment not proved')
        results[unit_id]={'task':meta['task'],'kind':meta['kind'],
                        'label_ids':meta['label_ids'],'source_label_id':label,
                        'proof_type':proof['proof_type'],
                        'source_run_id':entry['run_id'],
                        'proof_path':str(published.relative_to(ROOT)),
                        'proof_sha256':tree_digest(published),
                        'raw_score_sha256':entry['raw_score_sha256'],
                        'final_score_sha256':entry['final_score_sha256'],
                        'controls':{version:{kind:compact(run) for kind,run in group.items()}
                                    for version,group in raw['controls'].items()},
                        'trace':proof_trace(proof,executions),
                        'judgment':{field:judgment.get(field) for field in
                                    ('status','matched_units','proven_units',
                                     'semantic','ambiguous_shared_test')},
                        'label_test_table_sha256':final['label_test_table_sha256'],
                        'unit_table_sha256':final['unit_table_sha256']}
    doc={'schema_version':2,'denominator':len(units),
         'scored_label_count':sum(len(item['label_ids']) for item in units.values()),
         'task_count':len({item['task'] for item in units.values()}),
         'units':results}
    a.out.parent.mkdir(parents=True,exist_ok=True)
    a.out.write_text(json.dumps(doc,indent=2,sort_keys=True)+'\n')
    print(len(results),'baseline trace records',a.out)


if __name__=='__main__':main()
