"""Run a submitted solution through Harbor's unmodified oracle in fresh Docker containers."""
import json,math,os,re,shutil,subprocess,threading,time,tomllib
from pathlib import Path

WORK=Path(os.environ.get('TVB_SHARED_WORK','/harbor/environment/work'))


def task_wall_limit(task_tree: Path) -> int:
    """Allow the original build, agent and verifier caps plus Harbor overhead."""
    cfg=tomllib.loads((task_tree/'task.toml').read_text())
    build=float(cfg.get('environment',{}).get('build_timeout_sec',600))
    agent=float(cfg.get('agent',{}).get('timeout_sec',3600))
    verifier=float(cfg.get('verifier',{}).get('timeout_sec',3600))
    if min(build,agent,verifier)<=0:raise ValueError('nonpositive source task timeout')
    return math.ceil(build+agent+verifier+300)

def _copy_solution(src:Path,dest:Path):
    if dest.exists():shutil.rmtree(dest)
    dest.mkdir(parents=True)
    if src is None:
        (dest/'solve.sh').write_text('#!/bin/sh\nexit 0\n')
        (dest/'solve.sh').chmod(0o755)
        return
    for p in src.iterdir():
        target=dest/p.name
        if p.is_symlink():raise ValueError('symlink in proof solution')
        if p.is_dir():shutil.copytree(p,target,symlinks=False)
        elif p.is_file():shutil.copy2(p,target)
    if not (dest/'solve.sh').is_file():raise ValueError('missing solve.sh')
    (dest/'solve.sh').chmod(0o755)

def _file(path:Path,limit=100000):
    return path.read_text(errors='replace')[:limit] if path.is_file() else ''


def _docker_ids():
    p=subprocess.run(['docker','ps','-aq'],capture_output=True,text=True)
    return set(p.stdout.split()) if p.returncode==0 else set()


def _watch_images(done,seen):
    """Capture full IDs while Harbor's temporary built images still exist."""
    while not done.is_set():
        p=subprocess.run(['docker','image','ls','--format','{{json .}}'],capture_output=True,text=True)
        for line in p.stdout.splitlines():
            if not line.startswith('{'):continue
            try:entry=json.loads(line)
            except ValueError:continue
            name=entry.get('Repository','')
            if 'hb__' not in name and not name.startswith('task__'):continue
            image=subprocess.run(['docker','image','inspect','--format','{{.Id}}',entry['ID']],
                                 capture_output=True,text=True)
            if image.returncode==0:seen[name]=image.stdout.strip()
        done.wait(1)


def _cleanup(before,run_root):
    """Remove only containers owned by this nested trial, never another user's work."""
    remaining=_docker_ids()-before
    trial_names=[p.name.lower() for p in (run_root/'jobs'/'nested').glob('task__*') if p.is_dir()]
    owned=[]
    for cid in remaining:
        p=subprocess.run(['docker','inspect','--format','{{.Name}} {{index .Config.Labels "com.docker.compose.project"}}',cid],
                         capture_output=True,text=True)
        identity=p.stdout.lower()
        if any(name in identity for name in trial_names):owned.append(cid)
    if owned:subprocess.run(['docker','rm','-f',*sorted(owned)],capture_output=True,text=True)
    return sorted(_docker_ids() & set(owned))

def run_version(task_tree:Path,solution:Path|None,version:str,run_id:str,timeout_sec:int|None=None,force_build=False)->dict:
    """Return structured result and raw log paths. WORK is a shared host bind mount."""
    maximum=task_wall_limit(task_tree)
    if timeout_sec is None:timeout_sec=maximum
    if not 1<=timeout_sec<=maximum:raise ValueError(f'timeout outside 1..{maximum}')
    run_root=WORK/'runs'/run_id
    run_root.mkdir(parents=True,exist_ok=False)
    task=run_root/'dataset'/'task'
    shutil.copytree(task_tree,task,symlinks=False)
    if solution=='reference':
        pass
    else:_copy_solution(solution,task/'solution')
    cmd=['harbor','run','-p',str(run_root/'dataset'),'-i','task','-a','oracle','-e','docker',
         '--job-name','nested','--jobs-dir',str(run_root/'jobs'),'--n-concurrent','1','--max-retries','0','--yes']
    if force_build:cmd.append('--force-build')
    started=time.monotonic();timed_out=False;before=_docker_ids()
    observed={};watch_done=threading.Event()
    watcher=threading.Thread(target=_watch_images,args=(watch_done,observed),daemon=True)
    watcher.start()
    try:
        proc=subprocess.run(cmd,capture_output=True,text=True,timeout=timeout_sec)
        exit_code=proc.returncode;stdout,stderr=proc.stdout,proc.stderr
    except subprocess.TimeoutExpired as e:
        timed_out=True;exit_code=124;stdout=(e.stdout or b'').decode(errors='replace') if isinstance(e.stdout,bytes) else (e.stdout or '')
        stderr=(e.stderr or b'').decode(errors='replace') if isinstance(e.stderr,bytes) else (e.stderr or '')
    finally:
        watch_done.set();watcher.join(timeout=5)
        cleanup_errors=_cleanup(before,run_root)
    elapsed=time.monotonic()-started
    (run_root/'harbor.stdout').write_text(stdout)
    (run_root/'harbor.stderr').write_text(stderr)
    job=run_root/'jobs'/'nested'
    jr=job/'result.json'
    reward=None;trial=None;exception=''
    if jr.exists():
        for p in job.glob('task__*/result.json'):
            trial=p.parent;break
        if trial:
            rp=trial/'verifier/reward.txt';rj=trial/'verifier/reward.json'
            if rp.exists():
                try:reward=float(rp.read_text().strip())
                except ValueError:pass
            elif rj.exists():
                try:reward=json.loads(rj.read_text()).get('reward')
                except (ValueError,TypeError):pass
            exception=_file(trial/'exception.txt')
    stage=('complete' if reward==1 else 'verify') if reward is not None else ('timeout' if timed_out else 'verify')
    if reward is None:
        logs='\n'.join([stdout,stderr,exception,_file(trial/'trial.log') if trial else '']).lower()
        if timed_out or 'timed out' in logs or 'timeoutexpired' in logs:
            stage='timeout'
        elif re.search(r'container\s+\S+\s+exited\s*\(\d+\)',logs) or 'failed to start' in logs:
            stage='start'
        elif 'build' in logs and any(x in logs for x in ('error','failed','exception')):stage='build'
        elif 'start' in logs and any(x in logs for x in ('error','failed','exception')):stage='start'
        reward=0
    inspect=subprocess.run(['docker','image','ls','--format','{{json .}}'],capture_output=True,text=True)
    images=[json.loads(x) for x in inspect.stdout.splitlines() if x.startswith('{')]
    (run_root/'images.json').write_text(json.dumps(images,indent=2)+'\n')
    (run_root/'image-observations.json').write_text(json.dumps(observed,indent=2)+'\n')
    main_images=[x for x in images if 'hb__' in str(x.get('Repository',''))]
    arch=subprocess.run(['docker','info','--format','{{.Architecture}}'],capture_output=True,text=True)
    resources=tomllib.loads((task/'task.toml').read_text()).get('environment',{})
    prebuilt=resources.get('docker_image')
    prebuilt_id=None
    if prebuilt:
        image_inspect=subprocess.run(['docker','image','inspect','--format','{{.Id}}',prebuilt],capture_output=True,text=True)
        if image_inspect.returncode==0:prebuilt_id=image_inspect.stdout.strip()
    trial_name=trial.name.lower() if trial else ''
    built_id=next((digest for name,digest in observed.items()
                   if trial_name and trial_name in name.lower()),None)
    base_id=None
    dockerfile=task/'environment/Dockerfile'
    if stage=='build' and dockerfile.is_file():
        base=next((line.split()[1] for line in dockerfile.read_text().splitlines()
                   if line.lstrip().upper().startswith('FROM ')),None)
        if base:
            base_inspect=subprocess.run(['docker','image','inspect','--format','{{.Id}}',base],
                                        capture_output=True,text=True)
            if base_inspect.returncode==0:base_id=base_inspect.stdout.strip()
    stage_code=exit_code
    if stage=='timeout' and stage_code==0:stage_code=124
    if stage in ('build','start'):
        codes=re.findall(r'Return code:\s*(\d+)|exit code:\s*(\d+)',exception,re.I)
        if codes:stage_code=int(next(x for x in codes[-1] if x))
    result={'run_id':run_id,'version':version,'stage':stage,'reward':reward,'exit_code':stage_code,
            'harbor_exit_code':exit_code,
            'timeout_limit_sec':timeout_sec,
            'log':(exception or stderr or stdout)[:4000] if stage in ('build','start','timeout') else '',
            'timed_out':timed_out,'elapsed_sec':round(elapsed,3),'log_paths':{'root':str(run_root),
            'harbor_stdout':str(run_root/'harbor.stdout'),'harbor_stderr':str(run_root/'harbor.stderr'),
            'trial':str(trial/'trial.log') if trial else None,
            'verifier':str(trial/'verifier/test-stdout.txt') if trial else None},
            'exception':exception[:4000], 'architecture':arch.stdout.strip(),
            'image_digest':prebuilt_id or built_id or base_id,
            'image_digest_kind':('prebuilt' if prebuilt_id else 'built' if built_id else
                                 'base_of_failed_build' if base_id else None),
            'image_digests':observed,
            'resources':resources,'cleanup_errors':cleanup_errors}
    (run_root/'result.json').write_text(json.dumps(result,indent=2)+'\n')
    return result
