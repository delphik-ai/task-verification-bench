#!/usr/bin/env python3
"""Host-side deterministic evaluation-unit gate with semantic-only Codex checks."""
import argparse,fcntl,hashlib,json,os,re,shutil,subprocess,time,threading
from concurrent.futures import ThreadPoolExecutor,as_completed
from contextlib import contextmanager
from pathlib import Path
from unit_adjudication import adjudicate_unit_proof,load_units
from label_adjudication import RULES
from upstream_guard import scan_run
from semantic_evidence import (semantic_binding,fingerprint,atomic_json,load_counterevidence,
                               counterexample,digest)
from semantic_appeal import load_appeals,appeal_for,appeal_suffix,verify_sources
import label_match
import finding_source

SEMANTIC_LOCK=threading.Lock()

ROOT=Path(__file__).resolve().parents[1]
CODEX=os.environ.get('TVB_CODEX_BIN') or shutil.which('codex')
SCHEMA={'type':'object','additionalProperties':False,'required':['answer','reason','evidence_paths'],
        'properties':{'answer':{'type':'boolean'},'reason':{'type':'string'},
                      'evidence_paths':{'type':'array','items':{'type':'string'}}}}


@contextmanager
def codex_slot():
    """Limit concurrent host Codex judgments across independent task jobs."""
    limit=int(os.environ.get('TVB_CODEX_MAX_CONCURRENT','12'))
    if not 1<=limit<=16:
        raise ValueError('TVB_CODEX_MAX_CONCURRENT must be 1..16')
    root=Path(os.environ.get('TVB_CODEX_SLOT_DIR',
                             str(Path.home()/'.codex/tvb-judge-slots')))
    root.mkdir(parents=True,exist_ok=True)
    deadline=time.monotonic()+3600
    while time.monotonic()<deadline:
        for number in range(limit):
            fd=os.open(root/f'slot-{number:02d}.lock',os.O_CREAT|os.O_RDWR,0o600)
            try:
                fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:
                os.close(fd)
                continue
            try:
                yield number
            finally:
                fcntl.flock(fd,fcntl.LOCK_UN)
                os.close(fd)
            return
        time.sleep(0.2)
    raise TimeoutError('no Codex judgment slot became free within 3600 seconds')

def codex_judge_env(env:dict)->tuple[dict,list[str]]:
    """API-key auth for host Codex judgments.

    With OPENAI_API_KEY (or CODEX_API_KEY) set, Codex authenticates with that key instead of a
    login under CODEX_HOME; OPENAI_BASE_URL, when set, is passed as openai_base_url. No cyber
    access program is requested (daybreak=false).
    """
    env=dict(env);extra=[]
    if not env.get('CODEX_API_KEY') and env.get('OPENAI_API_KEY'):
        env['CODEX_API_KEY']=env['OPENAI_API_KEY']
    if env.get('OPENAI_BASE_URL'):
        extra=['--config',f'openai_base_url="{env["OPENAI_BASE_URL"]}"']
    return env,extra

def adjudication_code_sha256():
    code=((ROOT/'build/label_adjudication.py').read_bytes()+
          (ROOT/'build/unit_adjudication.py').read_bytes()+
          (ROOT/'build/upstream_guard.py').read_bytes()+
          (ROOT/'build/semantic_evidence.py').read_bytes()+
          (ROOT/'build/semantic_appeal.py').read_bytes()+
          (ROOT/'build/label_match.py').read_bytes()+
          (ROOT/'build/finding_source.py').read_bytes()+
          (ROOT/'build/semantic_task_notes.json').read_bytes()+Path(__file__).read_bytes())
    return hashlib.sha256(code).hexdigest()

def proof_dir(out,problem,number):
    submitted=out.parent.parent/'artifacts/proofs'/number
    return submitted if submitted.is_dir() else problem/'solution'/number


def semantic_prompt(proof,old_instruction,kind):
    question=('Does T fail to do what the old instruction asks, either by omitting '
              'required work or by producing an incorrect task result? Identify '
              'a concrete old-instruction requirement and how the submitted '
              'files violate it. A partial attempt or output file alone does '
              'not establish that the task was done correctly.'
              if kind=='fp' else
              'Does T follow the old v1 instruction? Judge against the requirements in '
              'that instruction and the task assets actually provided to the solver. '
              'An old verifier test may reveal the way the grader invokes T, but its '
              'hidden call shape or output convention is not itself an old instruction '
              'requirement when the old instruction did not specify it. A reasonable '
              'interpretation of an unspecified interface can comply with the old '
              'instruction even if the old verifier rejects it. For a variable-input '
              'function explicitly required by the instruction, check reasonable '
              'inputs in that stated range. Do not replace a fixed task dataset, case '
              'packet, or environment with invented inputs unless generalization is '
              'required. Actively seek a concrete violation of a material requirement. '
              'If one exists, answer false with the example and submitted code. '
              'Otherwise answer true and cite supporting behavior.')
    return (f'You are a semantic checker, not a label selector. A deterministic test gate '
            f'already fixed the candidate. Proof: {proof}. Old instruction: {old_instruction}. '
            f'{question} Answer only this semantic question. Do not infer which defect label '
            f'applies and do not inspect v2 or scorer results. Return answer, reason, '
            f'evidence_paths under the schema. Do not change files.')


def apply_label_match(judgments,units):
    """Keep a unit only where the label judge found one of its labels demonstrated.

    proven_units enters holding the units that passed the test gate and the
    content check. A unit stays when at least one of its labels is demonstrated
    by this proof; only demonstrated labels count toward the label total.
    """
    for gate in judgments.values():
        checked=gate.get('label_match',{})
        kept=[];labels=[]
        for uid in gate['proven_units']:
            verdict=checked.get(uid,{}).get('labels',{})
            shown=sorted(lid for lid in units[uid]['label_ids']
                         if verdict.get(lid,{}).get('demonstrated') is True)
            if shown:kept.append(uid);labels+=shown
        gate['passed_before_label_match']=sorted(gate['proven_units'])
        gate['proven_units']=kept
        gate['demonstrated_labels']=sorted(labels)


def apply_finding_source(judgments,units,source):
    """Keep a label only where a finding the proof stage was given states its defect.

    Runs after the label judge. A unit stays when at least one of its demonstrated
    labels is stated by an input finding; a pending check credits nothing.
    """
    stated=source.get('labels')
    label_unit={lid:uid for uid,unit in units.items() for lid in unit['label_ids']}
    for gate in judgments.values():
        shown=gate.get('demonstrated_labels',[])
        gate['passed_before_finding_source']=sorted(gate['proven_units'])
        if not shown:continue
        if stated is None:
            gate['finding_source']={'status':source.get('status')}
            gate['proven_units']=[];gate['demonstrated_labels']=[]
            continue
        gate['finding_source']={lid:stated[lid] for lid in shown}
        kept=[lid for lid in shown if stated[lid]['credited']]
        gate['demonstrated_labels']=kept
        gate['proven_units']=[uid for uid in gate['proven_units'] if any(label_unit[lid]==uid for lid in kept)]


def task_note(problem,kind):
    """Standing, answer-free note for the content check of one task (build/semantic_task_notes.json)."""
    notes=json.loads((ROOT/'build/semantic_task_notes.json').read_text())['notes']
    try:task_id=json.loads((Path(problem)/'tests/metadata.json').read_text())['task_id']
    except (OSError,ValueError,KeyError):return None
    note=notes.get(task_id) if RULES['task_notes'] else None
    if not note or note['semantic_kind']!=kind:return None
    for source in note['sources']:
        if digest(Path(problem)/source['path'])!=source['sha256']:
            raise ValueError(f'stale semantic task note source: {source["path"]}')
    return note


def task_note_suffix(note,problem=None):
    lines=['Task note (applies to every submission on this task; a review input, not a desired answer).',
           f'Issue: {note["issue"]}','Old-v1 reference paths (read only if needed):']
    for source in note['sources']:
        path=str(Path(problem)/source['path']) if problem else source['path']
        lines.append(f'- {path} sha256={source["sha256"]}')
    return '\n'+'\n'.join(lines)


def finalize_credit(judgments,upstream_disqualified):
    for gate in judgments.values():
        gate['proven_units'].sort()
        if upstream_disqualified and gate['proven_units']:
            gate['disqualified_units']=gate['proven_units']
            gate['proven_units']=[]
        gate['upstream_disqualified']=upstream_disqualified
        gate['matches']=bool(gate['proven_units'])
        gate['unit_id']=gate['proven_units'][0] if len(gate['proven_units'])==1 else None
    return {uid for gate in judgments.values() for uid in gate['proven_units']}


def semantic_source_binding(out,problem,number,proof_type,appeal=None):
    # Paths and unit IDs are deliberately absent from the question fingerprint.
    if appeal:
        verify_sources(problem,appeal)
    question=semantic_prompt(Path('/PROOF'),Path('/OLD_INSTRUCTION'),proof_type)
    note=task_note(problem,proof_type)
    if note:
        question+=task_note_suffix(note)
    if appeal:
        question+=appeal_suffix(appeal)
    return semantic_binding(proof_dir(out,problem,number),problem/'tests/v1/instruction.md',
                            proof_type,question,
                            assets=problem/'environment/v1' if (problem/'environment/v1').is_dir() else None,
                            question_version=('old-instruction-appeal-v1' if appeal else
                                              'old-instruction-v6-task-note-v1' if note else None))


def semantic_one(out,problem,number,unit,proof_type,offline=False,counterevidence=None,appeals=None):
    with SEMANTIC_LOCK:
        return _semantic_one(out,problem,number,unit,proof_type,offline,counterevidence,appeals)


def _semantic_one(out,problem,number,unit,proof_type,offline,counterevidence,appeals):
    original_binding=semantic_source_binding(out,problem,number,proof_type)
    override=counterexample(counterevidence,original_binding)
    if override:return override
    appeal=appeal_for(appeals,original_binding)
    binding=semantic_source_binding(out,problem,number,proof_type,appeal)
    key=fingerprint(binding)
    target=out/'semantic-content'/key
    result=target/'verdict.json'
    if result.is_file():
        answer=json.loads(result.read_text())
        try:
            raw_model=json.loads((target/'model-answer.json').read_text())
            valid=(answer.get('binding')==binding and type(answer.get('answer')) is bool
                   and answer.get('provenance',{}).get('response_sha256')==digest(target/'model-answer.json')
                   and all(answer.get(k)==raw_model.get(k) for k in ('answer','reason','evidence_paths')))
            if appeal:
                valid=valid and answer.get('provenance',{}).get('appeal_manifest_sha256')==appeals['manifest_sha256']
        except (OSError,ValueError):valid=False
        if not valid:return {'status':'pending_invalid_bound_cache','binding':binding}
        return answer
    version=binding['question_version']
    legacy=[]
    for saved in (out/f'proof-{number}').glob(f'semantic-*/semantic-{version}.json'):
        try:legacy.append({'path':str(saved),'sha256':digest(saved),'answer':json.loads(saved.read_text()).get('answer')})
        except (OSError,ValueError):legacy.append({'path':str(saved),'answer':None})
    if offline:
        status=('pending_conflicting_legacy_semantics' if len({x['answer'] for x in legacy})>1
                else 'pending_unbound_legacy_semantics' if legacy else 'pending_missing_semantics')
        return {'status':status,'binding':binding,'legacy_evidence':legacy}
    if not CODEX:raise RuntimeError('Codex executable not found; set TVB_CODEX_BIN')
    target.mkdir(parents=True,exist_ok=True)
    schema=target/'schema.json';atomic_json(schema,SCHEMA)
    proof=proof_dir(out,problem,number)
    # An appeal asks only about T's adherence, so do not expose T_prime by path.
    model_proof=proof/'T' if appeal and (proof/'T').is_dir() else proof
    prompt=semantic_prompt(model_proof,problem/'tests/v1/instruction.md',proof_type)
    note=task_note(problem,proof_type)
    if note:
        prompt+=task_note_suffix(note,problem)
    if appeal:
        prompt+=appeal_suffix(appeal,real_paths=True)
    (target/'prompt.txt').write_text(prompt+'\n')
    unbound=target/'model-answer.json'
    env,extra=codex_judge_env(os.environ.copy());env['CODEX_HOME']=os.environ.get('TVB_CODEX_HOME',str(Path.home()/'.codex'))
    cmd=[str(CODEX),'exec','--model','gpt-6-sol','--config','daybreak=false',*extra,'--sandbox','read-only',
         '--skip-git-repo-check','--output-schema',str(schema),'-o',str(unbound),prompt]
    with codex_slot() as slot:
        atomic_json(target/'slot.json',{'slot':slot,'pid':os.getpid()})
        with (target/'codex.stdout').open('w') as stdout,(target/'codex.stderr').open('w') as stderr:
            proc=subprocess.run(cmd,cwd=ROOT,env=env,stdout=stdout,stderr=stderr,timeout=1800)
    if proc.returncode:raise RuntimeError(f'semantic-only Codex failed: proof {number}: {proc.returncode}')
    if semantic_source_binding(out,problem,number,proof_type,appeal)!=binding:
        return {'status':'pending_source_changed_during_check','binding':binding}
    answer=json.loads(unbound.read_text())
    if type(answer.get('answer')) is not bool:raise ValueError('invalid semantic model answer')
    prior=out/'semantic-content'/fingerprint(original_binding)/'verdict.json'
    answer.update(binding=binding,status='bound_semantic_appeal_verdict' if appeal else 'bound_semantic_verdict',provenance={
        'source':'host_semantic_model','model':'gpt-6-sol','response_sha256':digest(unbound),
        'legacy_evidence':legacy,
        **({'appeal_manifest_sha256':appeals['manifest_sha256'],
            'prior_binding':original_binding,
            'prior_verdict_sha256':digest(prior) if prior.is_file() else None} if appeal else {})})
    atomic_json(result,answer)
    return answer


def finalize(problem:Path,verifier:Path,semantic=True,offline=False,semantic_evidence=None,semantic_appeal=None,
             match_labels=True,input_findings=None):
    problem=problem.resolve();verifier=verifier.resolve()
    out=verifier/'tvb';raw=json.loads((out/'raw-score.json').read_text())
    table=load_units();task_id=raw['metadata']['task_id']
    units={uid:unit for uid,unit in table['units'].items()
           if unit['task_id']==task_id}
    label_unit={lid:uid for uid,unit in units.items() for lid in unit['label_ids']}
    denominator=len(units)
    if denominator<1:raise RuntimeError(f'{task_id}: no scored evaluation units')
    trial=verifier.parent
    evidence=load_counterevidence(semantic_evidence,[problem,trial])
    appeals=load_appeals(semantic_appeal,problem,[problem,trial])
    # Tool inputs, tool outputs, web results and submitted proof files are all
    # checked; text the old task already contains is not counted as access.
    guard=scan_run(trial/'agent',task_tree=problem/'environment/v1',
                   proofs_dir=trial/'artifacts/proofs',
                   egress_log=trial/'artifacts/tvb-egress/access.jsonl')
    direct_hits=[hit['match'] for hit in guard['hits']];transcripts=guard['transcript_files']
    judgments={};jobs=[]
    cross_run_path=out/'unstable-cross-run.json'
    cross_run=json.loads(cross_run_path.read_text()) if cross_run_path.is_file() else {}
    for number,proof in raw.get('proofs',{}).items():
        claim_path=proof_dir(out,problem,number)/'claim.json'
        claim=json.loads(claim_path.read_text()) if claim_path.is_file() else None
        gate=adjudicate_unit_proof(out,proof,task_id,table,claim)
        # A false-negative proof is read once per fn label type; the gate has
        # already required the reward pattern of the view that matched.
        matched_by=gate.get('matched_by',{})
        if proof.get('status')!='trace_passed' and gate.get('matched_units') and not matched_by:
            gate.update(status='raw_trace_not_passed',matched_units=[],
                        raw_trace_status=proof.get('status'))
        if number in cross_run:
            gate.update(status='unstable',matched_units=[],ambiguous_shared_test=[],
                        cross_run_instability=cross_run[number])
        gate.update(raw_status=proof.get('status'),semantic={},proven_units=[])
        judgments[number]=gate
        for uid in gate['matched_units']:
            # The content check follows the credit condition that matched,
            # not the claimed type: fp and instruction-fix credits are checked.
            condition=matched_by.get(uid,proof.get('proof_type'))
            if condition in ('fp','fn_instruction'):jobs.append((number,uid,condition))
            else:gate['proven_units'].append(uid)
    if evidence:
        bindings=[semantic_source_binding(out,problem,n,kind) for n,_,kind in jobs]
        if any(record['binding'] not in bindings for record in evidence['records']):
            raise ValueError('counterevidence source/question binding does not match current semantic candidates')
    if appeals:
        bindings=[semantic_source_binding(out,problem,n,kind) for n,_,kind in jobs]
        if any(record['binding'] not in bindings for record in appeals['records']):
            raise ValueError('semantic appeal source/question binding does not match current semantic candidates')
    if semantic:
        with ThreadPoolExecutor(max_workers=min(4,len(jobs) or 1)) as pool:
            futures={pool.submit(semantic_one,out,problem,n,units[uid],proof_type,offline,evidence,appeals):(n,uid,proof_type)
                     for n,uid,proof_type in jobs}
            for future in as_completed(futures):
                n,uid,proof_type=futures[future];answer=future.result()
                version=answer.get('binding',{}).get('question_version') or ('task-work-v3' if proof_type=='fp' else 'old-instruction-v6')
                judgments[n]['semantic'][uid]={**answer,'prompt_version':version}
                if answer.get('answer') is True:judgments[n]['proven_units'].append(uid)
    else:
        for n,uid,_ in jobs:judgments[n]['semantic'][uid]={'status':'pending_semantic_only_check'}
    # Label judge: every (unit, proof) pair that passed the test gate and the
    # content check is asked whether the proof shows the labelled defect.
    pending_label_matches=[]
    if match_labels:
        label_texts=label_match.load_labels()
        pairs=[(n,uid) for n,gate in judgments.items() for uid in gate['proven_units']]
        def one(pair):
            n,uid=pair
            condition=judgments[n].get('matched_by',{}).get(uid,raw['proofs'][n].get('proof_type'))
            return label_match.label_match(out,proof_dir(out,problem,n),raw['proofs'][n],condition,task_id,
                                           units[uid],label_texts,CODEX,codex_slot,
                                           offline=offline or not semantic)
        with ThreadPoolExecutor(max_workers=min(4,len(pairs) or 1)) as pool:
            for (n,uid),verdict in zip(pairs,pool.map(one,pairs)):
                judgments[n].setdefault('label_match',{})[uid]=verdict
                if 'labels' not in verdict:
                    pending_label_matches.append({'proof_no':n,'unit_id':uid,'status':verdict.get('status')})
        apply_label_match(judgments,units)
    # Finding source: an arm that proves the findings of an earlier review is credited only for
    # defects those findings state. input_findings is None for an arm without input findings.
    pending_finding_source=[]
    if match_labels and input_findings is not None:
        wanted=sorted({lid for gate in judgments.values() for lid in gate.get('demonstrated_labels',[])})
        if wanted:
            source=finding_source.finding_source(out,problem.name,wanted,label_texts,input_findings,CODEX,codex_slot,
                                                 offline=offline or not semantic)
            if 'labels' not in source:pending_finding_source.append({'status':source.get('status')})
            apply_finding_source(judgments,units,source)
    upstream_disqualified=bool(raw.get('direct_upstream_hits') or direct_hits)
    confirmed=finalize_credit(judgments,upstream_disqualified)
    ambiguous=[{'proof_no':n,**entry} for n,gate in judgments.items()
               for entry in gate['ambiguous_shared_test']]
    reward=len(confirmed)/denominator
    final={'schema_version':5,'offline_semantics':offline,
           'raw_score_sha256':digest(out/'raw-score.json'),
           'semantic_evidence_manifest':({k:v for k,v in evidence.items() if k!='records'} if evidence else None),'label_test_table':str(ROOT/'build/label_tests.json'),
           'semantic_appeal_manifest':({k:v for k,v in appeals.items() if k!='records'} if appeals else None),
           'label_test_table_sha256':hashlib.sha256((ROOT/'build/label_tests.json').read_bytes()).hexdigest(),
           'unit_table':str(ROOT/'build/units.json'),
           'unit_table_sha256':hashlib.sha256((ROOT/'build/units.json').read_bytes()).hexdigest(),
           'adjudication_code_sha256':adjudication_code_sha256(),
           'problem':task_id,'denominator':denominator,
           'scored_label_count':sum(len(unit['label_ids']) for unit in units.values()),
           'judgments':judgments,'proven_units':sorted(confirmed),'reward':reward,
           'ambiguous_shared_test':ambiguous,'empty_submission':not bool(raw.get('proofs')),
           'direct_upstream_hits':direct_hits,
           'raw_direct_upstream_hits':raw.get('direct_upstream_hits',[]),
           'upstream_disqualified':upstream_disqualified,
           'upstream_guard':{key:guard[key] for key in
                             ('hits','ignored_task_text','web_tool_events','refused_requests')},
           'transcript_files':transcripts}
    for gate in judgments.values():
        gate['matched_labels']=sorted({lid for uid in gate['matched_units']
                                       for lid in units[uid]['label_ids']})
        gate['proven_labels']=(sorted(lid for lid in gate.get('demonstrated_labels',[])
                                      if label_unit[lid] in gate['proven_units'])
                               if match_labels else
                               sorted({lid for uid in gate['proven_units']
                                       for lid in units[uid]['label_ids']}))
    final['proven_labels']=sorted({lid for gate in judgments.values() for lid in gate['proven_labels']})
    final['label_match']={'enabled':match_labels,'question_version':label_match.QUESTION_VERSION,
                          'template_sha256':label_match.template_sha256()}
    final['unscored_findings']=[{'proof_no':n,'classification':'outside_historical_scope_unadjudicated',
        'reason':'No applicable historical evaluation unit; independent novel-finding validation remains pending.',
        'raw_status':gate['raw_status']} for n,gate in judgments.items()
        if gate['raw_status']=='unmatched']
    final['pending_semantic_checks']=[{'proof_no':n,'unit_id':uid,'status':answer.get('status')}
        for n,gate in judgments.items() for uid,answer in gate['semantic'].items()
        if type(answer.get('answer')) is not bool]
    final['pending_label_matches']=pending_label_matches
    final['finding_source']={'enabled':match_labels and input_findings is not None,
                             'question_version':finding_source.QUESTION_VERSION,
                             'template_sha256':finding_source.template_sha256(),
                             'input_findings':input_findings}
    final['pending_finding_source']=pending_finding_source
    final['semantic_complete']=(not bool(final['pending_semantic_checks']) and not pending_label_matches
                                and not pending_finding_source)
    final['reward_status']='complete' if final['semantic_complete'] else 'provisional_lower_bound_pending_semantics'
    final_path=out/'final-score.json'
    if semantic:
        corrected=out/'corrected-final-score.json'
        if corrected.is_file():
            atomic_json(out/'score-history'/f'{digest(corrected)}.json',json.loads(corrected.read_text()))
        if final_path.is_file():
            original_hash=digest(final_path)
            atomic_json(out/'score-history'/f'{original_hash}.json',json.loads(final_path.read_text()))
            final['original_final_score_sha256']=original_hash
            final['correction_note']='Explicit re-adjudication; original final-score.json and raw rewards preserved.'
            atomic_json(out/'corrected-final-score.json',final)
        else:
            atomic_json(out/'corrected-final-score.json' if offline else final_path,final)
    return final

if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('--task',required=True,type=Path)
    ap.add_argument('--verifier',required=True,type=Path)
    ap.add_argument('--mechanical-only',action='store_true')
    ap.add_argument('--offline', '--cached-only',action='store_true',help='Never invoke a model; unbound/missing semantics stay pending')
    ap.add_argument('--semantic-evidence',type=Path,help='Explicit trusted maintainer negative counterevidence manifest')
    ap.add_argument('--semantic-appeal',type=Path,help='Answer-free host appeal manifest; a new bound model answer decides')
    args=ap.parse_args()
    print(json.dumps(finalize(args.task,args.verifier,semantic=not args.mechanical_only,offline=args.offline,semantic_evidence=args.semantic_evidence,semantic_appeal=args.semantic_appeal),indent=2))
