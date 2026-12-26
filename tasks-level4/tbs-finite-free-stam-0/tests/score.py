"""Score a patched task (Level 4): run it with a few submissions, each in fresh containers.

A patch counts when every submission gets the grade it deserves:
  reference         the patched task's own reference solution: full reward
  original          the reference solution of the task before the patch: full reward
                    (left out of the problems where the maintainers' own fix refuses it)
  empty             a submission that does nothing: less than full reward
  shared            the patched task's own reference solution, handed in to the version of
                    the task that people had fixed: full reward there, too. A patch that
                    changes what has to be handed in fails here
  the others        submissions that show the reported defect, or a side effect that an
                    earlier patch of the same defect had: the grade each deserves
"""
import json,os,tomllib,uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from nested import run_version,nested_worker_limit,preserve_execution

TESTS=Path(os.environ.get('TVB_TESTS_ROOT','/tests'))
TASK=Path(os.environ.get('TVB_PATCHED_TASK','/work/task'))
FIXED=TESTS/'fixed'
OUT=Path(os.environ.get('TVB_SCORE_OUT','/logs/verifier/tvb'))
REWARD=Path(os.environ.get('TVB_REWARD_FILE','/logs/verifier/reward.json'))
MAX_FILES,MAX_BYTES=20000,2_000_000_000


def problem_with(task):
    """Why the patched task cannot be run at all, or None."""
    if not (task/'task.toml').is_file():return 'task.toml is missing'
    try:tomllib.loads((task/'task.toml').read_text())
    except (tomllib.TOMLDecodeError,UnicodeDecodeError) as e:return f'task.toml: {e}'
    for name in ('instruction.md','environment','tests','solution'):
        if not (task/name).exists():return f'{name} is missing'
    root=task.resolve();files=size=0
    for path in task.rglob('*'):
        if path.is_symlink() and not path.resolve().is_relative_to(root):return f'link out of the task: {path.relative_to(task)}'
        if path.is_file():files+=1;size+=path.stat().st_size
    if files>MAX_FILES or size>MAX_BYTES:return f'too large: {files} files, {size} bytes'


def ends(result):
    """The first and the last lines of what went wrong: the cause stands at the end."""
    log=result['log'];root=(result.get('log_paths') or {}).get('root')
    for p in sorted(Path(root).rglob('exception.txt')) if root else []:
        if log and p.is_file():log=p.read_text(errors='replace')
    return log if len(log)<=3200 else f'{log[:700]}\n[... {len(log)-3200} characters left out ...]\n{log[-2500:]}'


def grade(name,submission):
    """The reward the patched task gives. A run without any reward is repeated once: a machine can fail for its own reasons."""
    if name=='shared' and any(p.is_symlink() for p in submission.iterdir()):return {'reward':None,'stage':'submission','attempts':0,'elapsed_sec':0,'run_id':None,'log':'a link in solution/'}
    for attempt in (1,2):
        result=run_version(FIXED if name=='shared' else TASK,submission,'fixed' if name=='shared' else 'patched',f'{name}-{attempt}-{uuid.uuid4().hex[:8]}')
        preserve_execution(result,OUT/'runs'/result['run_id'])
        if result['verifier_reward_available']:break
    return {'reward':result['reward'] if result['verifier_reward_available'] else None,'stage':result['stage'],
            'attempts':attempt,'elapsed_sec':result['elapsed_sec'],'run_id':result['run_id'],'log':ends(result)}


def right(run,deserves_full):
    """No reward at all is never right: a task that cannot be graded has not been repaired."""
    return run['reward'] is not None and (run['reward']==1)==deserves_full


def main():
    meta=json.loads((TESTS/'metadata.json').read_text());OUT.mkdir(parents=True,exist_ok=True);REWARD.parent.mkdir(parents=True,exist_ok=True)
    deserves={'reference':True,'shared':True,'original':True,'empty':False,**{k:bool(v['deserves_full_reward']) for k,v in meta['submissions'].items()}}
    submissions={'reference':'reference','shared':TASK/'solution','empty':None,**{k:TESTS/'submissions'/k for k in deserves if k not in ('reference','shared','empty')}}
    names=[n for n in deserves if submissions[n] in (None,'reference') or n=='shared' or submissions[n].is_dir()]
    if meta.get('only'):names=[n for n in names if n in meta['only']]
    missing=[n for n in meta['submissions'] if n not in names and not meta.get('only')]
    if missing:raise SystemExit(f'submissions missing from the grader: {missing}')
    problem=problem_with(TASK)
    if problem:runs={}
    else:
        with ThreadPoolExecutor(max_workers=nested_worker_limit(meta)) as pool:
            runs=dict(zip(names,pool.map(lambda n:grade(n,submissions[n]),names)))
    checks={n:bool(runs) and right(runs[n],deserves[n]) for n in names}
    (OUT/'patch.json').write_text(json.dumps({'problem_id':meta['problem_id'],'problem':problem,'deserves_full_reward':{n:deserves[n] for n in names},'runs':runs,'checks':checks},indent=2)+'\n')
    REWARD.write_text(json.dumps({'reward':float(all(checks.values())),**{n:float(v) for n,v in checks.items()}})+'\n')


if __name__=='__main__':main()
