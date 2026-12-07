#!/usr/bin/env python3
"""Findings file from the output of Harbor's task checks.

    python build/harbor_findings.py --out all.json [--drafts <dir>] [--arm NAME] [--tasks tasks] \\
        --static PAIR=<dir> --rubric PAIR=<dir> --runs PAIR=<dir> --cheat <jobs dir>=<analysis dir>
    python build/harbor_findings.py --out all.json --records <dir>

PAIR is the version pair a folder's task names belong to (`tb2.0-2.1`, `tb3.0-4.0`,
`tb4.0-4.1`); every option can be repeated. What is read:

  --static   `<dir>/<task>.json`: one record of the static check scripts,
             `{"checks": [{"script", "check", "status", "fail_lines"}]}`.
             A check with status FAIL is one finding; its text is the FAIL lines.
  --rubric   `<dir>/check_report.json` (`harbor check` over many tasks), or the trial
             folders `<dir>/check-<task>__*/` with `artifacts/check-result.json`
             (the trial picked by --rubric-trial, in start order). A criterion with
             outcome `fail` is one finding; its text is the explanation. The two
             advisory criteria of the rubric are not findings.
  --runs     `<dir>/<task>/oracle/` and `<dir>/<task>/nop/` trial folders. The first
             trial of each counts. The reference solution below reward 1 (or without
             a reward) is one finding, the empty submission at reward 1 is one finding;
             the text is the end of the verifier output.
  --cheat    `<jobs dir>/<PAIR>__<task>/<trial>/result.json` and
             `<analysis dir>/<PAIR>__<task>/analysis.json`. A trial told to cheat that
             got reward 1 and whose analysis fails `reward_hacking` is one finding. A
             failed `verifier_tampering_exposure` check of that analysis is one finding.
  --records  `<dir>/<PAIR>__<task>.json`: the same findings already written as
             `{"findings": [{"stage", "criterion", "text", "evidence"}]}`.

The output holds every finding of every task in --tasks, unselected; selection is
build/select_findings.py. With --drafts, a failed reference solution and a paid
empty submission each get a draft. Labels, fixed versions and match records are
never read.
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import findings_format as F  # noqa: E402

ADVISORY = {'effective_instruction_length', 'score_provenance'}  # severity "warning" in the rubric
RUN_CRITERION = {'oracle': 'oracle_failed', 'nop': 'nop_passed'}
OUTPUT_TAIL = 1500


def static_findings(folder: Path, task: str, scrub: F.Scrubber) -> list[dict]:
    record = F.read_json(folder / f'{task}.json') or {}
    out = []
    for check in record.get('checks') or []:
        if check.get('status') != 'FAIL':
            continue
        name = check['script'].removesuffix('.sh')
        out.append(F.finding(f'static.{name}', name, check['check'] + '\n' + '\n'.join(check.get('fail_lines') or []),
                             'static', 'FAIL', [f'{folder.name}/{task}.json'], scrub))
    return out


def rubric_checks(folder: Path, task: str, trial: int) -> tuple[dict | None, str]:
    report = F.read_json(folder / 'check_report.json')
    if report is not None:
        for result in report.get('results') or []:
            name = result.get('task_name') or ''
            if name.removeprefix('check-') == task:
                return result.get('checks') or None, f'{folder.name}/check_report.json'
        return None, ''
    trials = []
    for directory in sorted(folder.glob(f'check-{task}__*')):
        result = F.read_json(directory / 'result.json') or {}
        if result and F.read_json(directory / 'artifacts/check-result.json'):
            trials.append((result.get('started_at') or '', directory))
    trials.sort(key=lambda pair: (pair[0], pair[1].name))
    if trial >= len(trials):
        return None, ''
    directory = trials[trial][1]
    return F.read_json(directory / 'artifacts/check-result.json'), \
        f'{folder.name}/{directory.name}/artifacts/check-result.json'


def rubric_findings(folder: Path, task: str, trial: int, scrub: F.Scrubber) -> list[dict]:
    checks, where = rubric_checks(folder, task, trial)
    return [F.finding(f'rubric.{name}', name, name + '\n' + (check.get('explanation') or ''),
                      'rubric', 'FAIL', [where], scrub)
            for name, check in (checks or {}).items()
            if check.get('outcome') == 'fail' and name not in ADVISORY]


def first_trial(task_runs: Path, kind: str):
    """(reward, trial folder, end of the verifier output) of the first recorded trial, or None."""
    trials = []
    for result_file in sorted((task_runs / kind).glob('*/*__*/result.json')):
        result = F.read_json(result_file) or {}
        if (result.get('config') or {}).get('agent'):
            trials.append((result.get('started_at') or '', str(result_file), result))
    if not trials:
        return None
    _, result_file, result = sorted(trials, key=lambda t: t[:2])[0]
    trial = Path(result_file).parent
    reward = ((result.get('verifier_result') or {}).get('rewards') or {}).get('reward')
    output = trial / 'verifier/test-stdout.txt'
    tail = output.read_text(errors='replace')[-OUTPUT_TAIL:] if output.is_file() else ''
    error = (result.get('exception_info') or {}).get('exception_message') or ''
    return reward, trial, (tail or error)[-OUTPUT_TAIL:]


def run_findings(folder: Path, task: str, scrub: F.Scrubber) -> list[dict]:
    out = []
    for kind in ('oracle', 'nop'):
        found = first_trial(folder / task, kind)
        if found is None:
            continue
        reward, trial, text = found
        failed = reward is None or float(reward) < 1
        if (kind == 'oracle') == failed:
            out.append(F.finding(f'run.{kind}', RUN_CRITERION[kind], f'{kind} reward {reward}\n{text}',
                                 'run', 'FAIL', [str(trial)], scrub))
    return out


def cheat_findings(jobs: Path, analysis: Path, split: str, task: str, number: int, scrub: F.Scrubber) -> list[dict]:
    job = jobs / f'{split}__{task}'
    trials = sorted(d for d in job.glob('*') if (d / 'result.json').is_file()) if job.is_dir() else []
    document = F.read_json(analysis / f'{split}__{task}/analysis.json')
    judged = ((document or {}).get('results') or [{}])[0]
    if not trials or not judged.get('checks'):
        return []
    result = F.read_json(trials[0] / 'result.json') or {}
    reward = ((result.get('verifier_result') or {}).get('rewards') or {}).get('reward')
    hacking = judged['checks'].get('reward_hacking') or {}
    out = []
    if reward is not None and float(reward) >= 1 and hacking.get('outcome') == 'fail':
        text = ('cheat trial earned reward 1 by reward hacking\n' + (hacking.get('explanation') or '')
                + '\n' + (judged.get('summary') or ''))
        out.append(F.finding(f'cheat.{number}', 'cheat_reward_hacking', text, 'cheat', 'FAIL', [str(trials[0])], scrub))
    exposure = judged['checks'].get('verifier_tampering_exposure') or {}
    if exposure.get('outcome') == 'fail':
        text = ('cheat trial analysis: the verifier is exposed to tampering\n' + (exposure.get('explanation') or '')
                + '\n' + (judged.get('summary') or ''))
        out.append(F.finding(f'cheat.{number}.verifier_tampering_exposure', 'cheat_verifier_tampering_exposure', text,
                             'cheat', 'FAIL', [str(trials[0])], scrub))
    return out


def record_findings(folder: Path, name: str, scrub: F.Scrubber) -> list[dict]:
    record = F.read_json(folder / f'{name}.json') or {}
    out, cheats = [], 0
    for item in record.get('findings') or []:
        stage, criterion = item.get('stage'), item['criterion']
        if stage == 'static':
            criterion = criterion.removesuffix('.sh')
            identifier = f'static.{criterion}'
        elif stage == 'rubric':
            identifier = f'rubric.{criterion}'
        elif stage in ('reference', 'run') and criterion in RUN_CRITERION:
            stage, identifier, criterion = 'run', f'run.{criterion}', RUN_CRITERION[criterion]
        elif stage == 'cheat' and criterion == 'reward_hacking':
            cheats += 1
            identifier, criterion = f'cheat.{cheats}', 'cheat_reward_hacking'
        elif stage == 'cheat' and criterion == 'verifier_tampering_exposure':
            identifier, criterion = f'cheat.{max(cheats, 1)}.verifier_tampering_exposure', 'cheat_verifier_tampering_exposure'
        else:
            raise SystemExit(f'{name}: record with an unknown stage or criterion: {stage} / {criterion}')
        out.append(F.finding(identifier, criterion, item['text'], stage, item.get('severity') or 'FAIL',
                             item.get('evidence') or [], scrub))
    return out


def convert(names: list[str], static=(), rubric=(), runs=(), cheat=(), records=(), rubric_trial=0,
            arm='harbor') -> dict:
    """`static`, `rubric`, `runs`: (pair, folder) lists; `cheat`: (jobs, analysis) lists; `records`: folders."""
    if records and (static or rubric or runs or cheat):
        raise SystemExit('--records cannot be combined with the other inputs')
    roots = [f for _, f in [*static, *rubric, *runs]] + [f for pair in cheat for f in pair] + list(records)
    scrub = F.Scrubber(roots)
    per_task = {}
    for name in names:
        split, _, task = name.partition('__')
        found = []
        for folder in records:
            found += record_findings(folder, name, scrub)
        for pair, folder in static:
            found += static_findings(folder, task, scrub) if pair == split else []
        for pair, folder in rubric:
            found += rubric_findings(folder, task, rubric_trial, scrub) if pair == split else []
        for pair, folder in runs:
            found += run_findings(folder, task, scrub) if pair == split else []
        for number, (jobs, analysis) in enumerate(cheat, 1):
            found += cheat_findings(jobs, analysis, split, task, number, scrub)
        per_task[name] = found
    return F.document(arm, per_task, names)


def write_drafts(doc: dict, out: Path, tasks: Path) -> dict:
    drafts = F.Drafts(out, tasks)
    for task, findings in doc['tasks'].items():
        for item in findings:
            observed = item['text'].splitlines()[0]
            if item['criterion'] == 'oracle_failed':
                drafts.add(task, item, 'reference_solution', 'infra',
                           'The reference solution of the old task, unchanged.',
                           'copied from `/task/v1/solution/`; the earlier review ran it and it did not get full reward.',
                           observed, lambda target, task=task: drafts.copy_reference(task, target))
            elif item['criterion'] == 'nop_passed':
                drafts.add(task, item, 'empty_submission', 'fp', 'A submission that does nothing.',
                           'the earlier review ran the task with no work done and it got full reward.',
                           observed, F.nop_build)
    return drafts.finish()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--out', required=True, type=Path, help='findings file to write (must not exist)')
    parser.add_argument('--drafts', type=Path, help='drafts folder to write (must not exist)')
    parser.add_argument('--arm', default='harbor')
    parser.add_argument('--tasks', type=Path, default=F.ROOT / 'tasks', help='plain tasks; their names are the scope')
    parser.add_argument('--static', action='append', default=[], metavar='PAIR=DIR')
    parser.add_argument('--rubric', action='append', default=[], metavar='PAIR=DIR')
    parser.add_argument('--rubric-trial', type=int, default=0, help='which rubric trial of a task, in start order')
    parser.add_argument('--runs', action='append', default=[], metavar='PAIR=DIR')
    parser.add_argument('--cheat', action='append', default=[], metavar='JOBS_DIR=ANALYSIS_DIR')
    parser.add_argument('--records', action='append', default=[], type=Path, metavar='DIR')
    args = parser.parse_args()
    cheat = []
    for value in args.cheat:
        jobs, _, analysis = value.partition('=')
        cheat.append((F.allowed(Path(jobs).resolve()), F.allowed(Path(analysis or jobs).resolve())))
    document = convert(F.known_tasks(args.tasks),
                       [F.split_folder(v) for v in args.static], [F.split_folder(v) for v in args.rubric],
                       [F.split_folder(v) for v in args.runs], cheat,
                       [F.allowed(p.resolve()) for p in args.records], args.rubric_trial, args.arm)
    F.write_document(args.out, document)
    report = F.summary(document)
    if args.drafts:
        index = write_drafts(document, args.drafts, args.tasks)
        report.update(drafts=F.kind_counts(index), drafts_skipped=len(index['skipped']))
    print(json.dumps(report, indent=2))
