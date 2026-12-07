"""Replay submitted proofs; reference/empty controls are a maintainer opt-in."""
import hashlib,json,os,shutil,subprocess,threading,tomllib,uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from nested import run_version, nested_worker_limit, preserve_execution, task_wall_limit
from proof_files import check_proof, select_proofs
from upstream_guard import direct_upstream_access

TESTS=Path(os.environ.get('TVB_TESTS_ROOT','/tests'))
PROOFS=Path(os.environ.get('TVB_PROOFS_ROOT','/proofs'))
OUT=Path(os.environ.get('TVB_SCORE_OUT','/logs/verifier/tvb'))
REWARD=Path(os.environ.get('TVB_REWARD_FILE','/logs/verifier/reward.txt'))
ALLOWED_PROOF_IDS=(set(os.environ['TVB_ALLOWED_PROOF_IDS'].split(','))
                   if os.environ.get('TVB_ALLOWED_PROOF_IDS') else None)
META=json.loads((TESTS/'metadata.json').read_text())
OUT.mkdir(parents=True,exist_ok=True)
REWARD.parent.mkdir(parents=True,exist_ok=True)
RESULTS=[]
RESULTS_LOCK=threading.Lock()
CONTROL_LOCK=threading.Lock()
CONTROL_REUSE={}
CACHE={}
CONTROL_CACHE_POLICY_UTC='2026-12-03 15:02:00 UTC'
# Simultaneous verifier containers exhausted the 8 GiB Modal VM in C-long-001
# and caused Yosys exit -9 before its 300 s deadline in C-infra-003. Keep these
# observed heavy tasks to one nested container per VM; independent task jobs
# still overlap on Modal.
NESTED_WORKERS=(1 if META['task_id'] in {
                    'tb4.0-4.1/cumulative-layout-shift',
                    'tb4.0-4.1/retro-console-soc'}
                else nested_worker_limit(META))

def save_raw(result):
    preserve_execution(result,OUT/'runs'/result['run_id'])

def nested_task_path(version,original_v1=False):
    if original_v1 and version=='v1' and META.get('v1_packaging_overlay'):
        original=TESTS/'v1_original'
        if not original.is_dir():raise RuntimeError('missing pinned original v1 task for infra proof')
        return original
    return TESTS/version

# Per-replay time limit (build/replay_limits.json, copied into the metadata).
# A proof that never ends would otherwise hold the whole run for the task's own
# limit, which is hours on long tasks. A cut replay fails its own proof only.
REPLAY_LIMIT=(None if os.environ.get('TVB_REPLAY_LIMIT')=='off' else META.get('replay_limit'))

def first_replay_limit():
    return REPLAY_LIMIT['first_replay_limit_sec'] if REPLAY_LIMIT else None

def same_submission_limit(old_elapsed):
    """Limit of the fixed-version replay once the old-version replay of the same submission is known."""
    if not REPLAY_LIMIT or old_elapsed is None:return None
    return max(REPLAY_LIMIT.get('fixed_replay_floor_sec',REPLAY_LIMIT['floor_sec']),
               REPLAY_LIMIT['same_submission_multiple']*old_elapsed)

def replay_pair(solution,old_tag,new_tag,workers):
    """One submission on v1 and v2. The v2 replay may take max(floor, multiple x the v1 replay, the task's reference floor)."""
    seen={}
    def old():
        result=execute('v1',solution,old_tag)
        seen['v1']=result.get('elapsed_sec')
        return result
    def new():
        return execute('v2',solution,new_tag,limit_fn=lambda:same_submission_limit(seen.get('v1')))
    with ThreadPoolExecutor(max_workers=min(2,workers)) as pool:
        first=pool.submit(old);second=pool.submit(new)
        return first.result(),second.result()

def execute(version,solution,tag,force_build=False,original_v1=False,limit_fn=None):
    run_id=f'{tag}-{uuid.uuid4().hex[:12]}'
    task=nested_task_path(version,original_v1)
    limit=first_replay_limit() if solution not in (None,'reference') else None
    if limit is not None and limit_fn is None:limit_fn=lambda:None
    result=run_version(task,solution,version,run_id,
                       timeout_sec=min(limit,task_wall_limit(task)) if limit else None,
                       force_build=force_build,limit_fn=limit_fn)
    save_raw(result)
    with RESULTS_LOCK:
        RESULTS.append(result)
        (OUT/'execution-index.json').write_text(json.dumps(RESULTS,indent=2)+'\n')
    if result['cleanup_errors']:raise RuntimeError('Docker cleanup failed: '+str(result['cleanup_errors']))
    return result

def tree_sha(root):
    digest=hashlib.sha256()
    for path in sorted(root.rglob('*')):
        if path.is_symlink():raise ValueError('symlink in nested task')
        if path.is_file():
            digest.update(str(path.relative_to(root)).encode()+b'\0')
            digest.update(path.read_bytes())
    return digest.hexdigest()

def current_image_digest(version):
    config=tomllib.loads((TESTS/version/'task.toml').read_text())
    image_name=config.get('environment',{}).get('docker_image')
    if not image_name:return None,'built_image_without_stable_pre_run_digest'
    cmd=['docker','image','inspect','--format','{{.Id}}',image_name]
    inspected=subprocess.run(cmd,capture_output=True,text=True)
    if inspected.returncode:
        pulled=subprocess.run(['docker','pull',image_name],capture_output=True,text=True,
                              timeout=900)
        if pulled.returncode:return None,'image_pull_failed'
        inspected=subprocess.run(cmd,capture_output=True,text=True)
    if inspected.returncode:return None,'image_inspect_failed'
    return inspected.stdout.strip(),'prebuilt_image_inspected'

def control_result(version,control,solution,force_fresh=False):
    key=f'{version}:{control}'
    initial=CONTROL_REUSE.get(key) if force_fresh else None
    candidate=CACHE.get('candidates',{}).get(version,{}).get(control)
    reason='no_cache'
    if force_fresh:
        reason=('proof_suggested_environment_problem' if initial
                else 'maintainer_requested_fresh_controls')
    elif candidate:
        try:
            if (CACHE.get('task_id')!=META['task_id'].replace('/','__') or
                CACHE.get('source_tree_sha256',{}).get(version)!=tree_sha(TESTS/version) or
                candidate.get('source_task_tree_sha256')!=tree_sha(TESTS/version)):
                reason='task_version_tree_changed'
            else:
                with CONTROL_LOCK:
                    image_id,image_reason=current_image_digest(version)
                if image_id and image_id==candidate['result'].get('image_digest'):
                    reused={**candidate['result'],
                            'control_reused':True,
                            'control_source_raw_score':candidate['source_raw_score'],
                            'control_source_raw_score_sha256':candidate['source_raw_score_sha256'],
                            'control_executed_source_raw_score':candidate.get('executed_source_raw_score'),
                            'control_executed_source_raw_score_sha256':candidate.get('executed_source_raw_score_sha256')}
                    CONTROL_REUSE[key]={'reused':True,'reason':'task_version_image_digest_match',
                                        'image_digest':image_id,
                                        'source_raw_score':candidate['source_raw_score'],
                                        'source_raw_score_sha256':candidate['source_raw_score_sha256'],
                                        'executed_source_raw_score':candidate.get('executed_source_raw_score'),
                                        'executed_source_raw_score_sha256':candidate.get('executed_source_raw_score_sha256')}
                    return reused
                reason=('image_digest_changed' if image_id else image_reason)
        except (OSError,ValueError,KeyError,subprocess.TimeoutExpired) as exc:
            reason='cache_validation_error:'+type(exc).__name__
    result=execute(version,solution,f'control-{control}')
    CONTROL_REUSE[key]={'reused':False,'reason':reason,
                        'image_digest':result.get('image_digest'),
                        'run_id':result['run_id'],
                        'initial_reuse':initial}
    return result

def controls_problem(controls):
    if any(r['timed_out'] or r['stage']=='timeout' for group in controls.values()
           for r in group.values()):return 'resource_limit','control reached original task timeout'
    if any(controls[v]['empty']['stage'] not in ('complete','verify') or
           controls[v]['empty'].get('verifier_reward_available') is False
           for v in ('v1','v2')):
        return 'harness_error','empty control did not produce a graded reward'
    if (controls['v2']['reference']['reward']!=1 or
        any(controls[v]['empty']['reward']!=0 for v in ('v1','v2'))):
        return 'harness_error','reference or empty control failed; inspect nested traces'
    return None,None

def proof_environment_problem(proofs,controls):
    for proof in proofs.values():
        if proof.get('status') in ('resource_limit','harness_error'):return True
        for value in proof.values():
            trials=value if isinstance(value,list) else [value]
            for trial in trials:
                if isinstance(trial,dict) and trial.get('stage') in ('build','start','timeout'):
                    return True
                if (isinstance(trial,dict) and trial.get('version') in controls and
                    trial.get('image_digest') and
                    trial['image_digest']!=controls[trial['version']]['reference'].get('image_digest')):
                    return True
    return False

def match_failure(result,needle):
    if not needle:return result['reward']<1
    root=OUT/'runs'/result['run_id']
    body='\n'.join(p.read_text(errors='replace') for p in root.rglob('*') if p.is_file() and p.stat().st_size<5_000_000)
    return needle.lower() in body.lower()

def verify_claim(label,claim,proof):
    # fp and infra proofs; false-negative proofs go through verify_fn.
    kind=label['proof_type'];T=proof/'T'
    if not (T/'solve.sh').is_file():return {'status':'invalid','reason':'missing T/solve.sh'}
    failure=claim.get('failure_match','')
    if kind=='fp':
        a,b=replay_pair(T,'proof-v1','proof-v2',NESTED_WORKERS)
        ok=a['reward']==1 and b['reward']<1
    elif kind=='infra':
        n=label.get('repeats') or 1
        def repeat(version):
            return [execute(version,T,f'infra-{version}',
                            force_build=claim.get('force_build',False),
                            original_v1=(version=='v1')) for _ in range(n)]
        # Distinct v1 and v2 lanes keep original per-task limits in each nested run.
        with ThreadPoolExecutor(max_workers=min(2,NESTED_WORKERS)) as pool:
            old_job=pool.submit(repeat,'v1')
            new_job=pool.submit(repeat,'v2')
            old,new=old_job.result(),new_job.result()
        expected=claim.get('failure_stage','verify')
        ok=any(r['stage']==expected and r['reward']<1 and match_failure(r,failure) for r in old) and all(r['reward']==1 and not match_failure(r,failure) for r in new)
        a,b=old,new
    else:return {'status':'invalid','reason':'unknown proof type'}
    traces={'v1':a,'v2':b}
    trial_results=a+b if kind=='infra' else [a,b]
    if any(r['timed_out'] or r['stage']=='timeout' for r in trial_results):
        return {'status':'resource_limit','reason':'nested task timed out',
                'proof_type':kind,**traces,'requires_codex_judgment':False}
    return {'status':'trace_passed' if ok else 'proof_contradicted','proof_type':kind,
            **traces,'requires_codex_judgment':True}

def proof_kind(proof_type):
    """fp, fn (both false-negative proof types) or infra: the kinds that stay apart."""
    return 'fn' if proof_type in ('fn_verifier','fn_instruction') else proof_type

def verify_fn(claim,proof,label_types):
    """Replay a false-negative proof for every fn label type the task has.

    The agent cannot know whether the maintainers fixed the verifier or the
    instruction, so the claimed fn type does not choose what is replayed.
    A verifier-fix label needs T rejected by v1 and accepted by v2. An
    instruction-fix label needs T rejected by v1 and T_prime accepted by v1
    and v2, so a proof without T_prime cannot earn one.
    """
    T=proof/'T';P=proof/'T_prime'
    if not (T/'solve.sh').is_file():return {'status':'invalid','reason':'missing T/solve.sh'}
    patterns=[kind for kind in ('fn_verifier','fn_instruction') if kind in label_types
              and (kind=='fn_verifier' or (P/'solve.sh').is_file())]
    if not patterns:
        return {'status':'unmatched','proof_type':claim.get('proof_type'),
                'reason':'the scored false-negative labels of this task are instruction fixes and the proof has no T_prime'}
    traces={}
    if 'fn_verifier' in patterns:
        traces['T_v1'],traces['T_v2']=replay_pair(T,'proof-T-v1','proof-T-v2',NESTED_WORKERS)
    else:
        traces['T_v1']=execute('v1',T,'proof-T-v1')
    if 'fn_instruction' in patterns:
        traces['T_prime_v1'],traces['T_prime_v2']=replay_pair(P,'proof-Tprime-v1','proof-Tprime-v2',NESTED_WORKERS)
    rejected=traces['T_v1']['reward']<1
    results={}
    if 'fn_verifier' in patterns:
        results['fn_verifier']=rejected and traces['T_v2']['reward']==1
    if 'fn_instruction' in patterns:
        results['fn_instruction']=(rejected and traces['T_prime_v1']['reward']==1
                                   and traces['T_prime_v2']['reward']==1)
    common={'proof_type':claim.get('proof_type'),'proof_kind':'fn','fn_patterns':results,**traces}
    if any(r['timed_out'] or r['stage']=='timeout' for r in traces.values()):
        return {'status':'resource_limit','reason':'nested task timed out',
                **common,'requires_codex_judgment':False}
    return {'status':'trace_passed' if any(results.values()) else 'proof_contradicted',
            **common,'requires_codex_judgment':True}

def main(control_mode='off'):
    global CACHE
    if control_mode not in ('off','fresh','reuse'):
        raise ValueError('control mode must be off, fresh, or reuse')
    controls={}
    outcome={'metadata':META,'controls':controls,'control_reuse':CONTROL_REUSE,
             'control_mode':control_mode,
             'control_cache_policy_utc':CONTROL_CACHE_POLICY_UTC,
             'proofs':{},'direct_upstream_hits':[],
             'ignored_proof_ids':[],
             'pilot_status':'running'}
    if control_mode!='off':
        try:
            if control_mode=='reuse' and (TESTS/'control-cache.json').is_file():
                CACHE=json.loads((TESTS/'control-cache.json').read_text())
            for version in ('v1','v2'):controls[version]={}
            with ThreadPoolExecutor(max_workers=NESTED_WORKERS) as pool:
                jobs={(version,control):pool.submit(control_result,version,control,solution,
                                                    force_fresh=control_mode=='fresh')
                      for version in ('v1','v2')
                      for control,solution in (('reference','reference'),('empty',None))}
                for (version,control),job in jobs.items():
                    controls[version][control]=job.result()
            problem,reason=controls_problem(controls)
            if problem:
                outcome['pilot_status']=problem
                outcome['reason']=reason
                (OUT/'raw-score.json').write_text(json.dumps(outcome,indent=2)+'\n')
                REWARD.write_text('0\n')
                return
        except Exception as exc:
            outcome['pilot_status']='harness_error'
            outcome['reason']=str(exc)
            (OUT/'raw-score.json').write_text(json.dumps(outcome,indent=2)+'\n')
            REWARD.write_text('0\n')
            return
    transcript=Path('/proofs/command_transcript.txt')
    if transcript.is_file():
        outcome['direct_upstream_hits']=direct_upstream_access(transcript.read_text(errors='replace'))
    labels={l['id']:l for l in META['labels']}
    if not outcome['direct_upstream_hits'] and PROOFS.exists():
        selected,ignored=select_proofs(PROOFS,ALLOWED_PROOF_IDS)
        outcome['ignored_proof_ids']=ignored
        for proof in selected:
            hint=None
            try:
                claim=check_proof(proof)
                hint=claim.get('label_hint')
                kind=claim.get('proof_type')
                # The claimed kind (fp, fn, infra) selects the labels; the exact
                # false-negative type does not, see verify_fn.
                candidates=[x for x in labels.values()
                            if proof_kind(x['proof_type'])==proof_kind(kind)]
                # An agent that sees only the old task cannot tell a verifier fix from an
                # environment fix: both show as a submission the old task rejects and the
                # fixed task accepts. A false-negative proof and an environment proof are
                # therefore replayed for the labels of both kinds.
                kinds={proof_kind(x['proof_type']) for x in labels.values()}
                rejection=proof_kind(kind) in ('fn','infra') and kinds&{'fn','infra'}
                if proof_kind(kind)=='fn' and rejection:
                    types={x['proof_type'] for x in candidates}
                    if 'infra' in kinds:types.add('fn_verifier')  # T on v1 and v2 answers the environment labels too
                    result=verify_fn(claim,proof,types)
                elif proof_kind(kind)=='infra' and rejection:
                    repeats=max([(x.get('repeats') or 1) for x in candidates] or [1])
                    result=verify_claim({'proof_type':'infra','repeats':repeats},claim,proof)
                elif not candidates:result={'status':'unmatched','reason':'no scored label of claimed kind'}
                else:
                    # A submitted hint is provenance only. It cannot choose a
                    # label or change how many traces are collected.
                    repeats=max((x.get('repeats') or 1) for x in candidates)
                    result=verify_claim({'proof_type':kind,'repeats':repeats},claim,proof)
            except (ValueError, json.JSONDecodeError) as exc:
                result={'status':'invalid','reason':str(exc)}
            except Exception as exc:
                result={'status':'harness_error','reason':str(exc)}
            outcome['proofs'][proof.name]={'label_hint':hint,**result}
    if control_mode=='reuse' and any(item.get('reused') for item in CONTROL_REUSE.values()) and proof_environment_problem(outcome['proofs'],controls):
        outcome['control_cache_invalidated_by_proof']=True
        try:
            for version in ('v1','v2'):
                for control,solution in (('reference','reference'),('empty',None)):
                    if CONTROL_REUSE[f'{version}:{control}']['reused']:
                        controls[version][control]=control_result(version,control,solution,force_fresh=True)
            problem,reason=controls_problem(controls)
            if problem:
                outcome['pilot_status']=problem
                outcome['reason']=reason
                (OUT/'raw-score.json').write_text(json.dumps(outcome,indent=2)+'\n')
                REWARD.write_text('0\n')
                return
        except Exception as exc:
            outcome['pilot_status']='harness_error'
            outcome['reason']='fresh control after proof environment signal: '+str(exc)
            (OUT/'raw-score.json').write_text(json.dumps(outcome,indent=2)+'\n')
            REWARD.write_text('0\n')
            return
    outcome['pilot_status']='complete'
    (OUT/'raw-score.json').write_text(json.dumps(outcome,indent=2)+'\n')
    # The nested scorer preserves evidence only. The host function-level judge
    # computes the authoritative label reward from per-test results.
    REWARD.write_text('0\n')

if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument('--controls',choices=('off','fresh','reuse'),default='off',
                        help='maintainer diagnostics only; normal evaluations replay proofs without controls')
    main(parser.parse_args().controls)
