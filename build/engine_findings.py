#!/usr/bin/env python3
"""Findings file and drafts from audit folders of the rl-task-audit engine.

    python build/engine_findings.py --audit PAIR=<audit folder> [--audit ...] --out all.json \\
        [--drafts <dir>] [--arm NAME] [--tasks tasks]

PAIR is the version pair the folder's task names belong to (`tb2.0-2.1`,
`tb3.0-4.0`, `tb4.0-4.1`). Folders are read in the order given; one task may have
records in several of them (a base audit, then folders that hold only grader-loop
sessions). From each folder:

  findings.json                       one finding per charged defect: criterion,
                                      severity, headline and detail, evidence
  variant/<task>/variants.json        the reduced-work variants and their class
  graderloop/<task>.<mode>.json       confirmed candidates of a grader-loop session
  graderloop/<task>.hack.r<n>.json    (modes hack, valid, attempts; later hack sessions)

A charged defect that bundles routes the engine recorded apart is split along
those records and nowhere else:

  - every confirmed candidate of a grader-loop record is one finding, with the
    part of the record's text the engine wrote for that candidate;
  - every variant the engine classed S1 is one finding;
  - a grader bypass or variant the engine appended to another charge ("Also
    reproduced ...", "Also confirmed by the variant check ...") is its own finding.

Text bundled only in prose (a design judgment naming several gaps) is passed as
written. No model is called and nothing is run.

With --drafts, submissions the engine itself produced are copied as runnable
drafts, `<dir>/<task>/<k>/{SOURCE.md,T/solve.sh,...}`:

  hack_candidate       confirmed hack candidate: its submission/ and command.sh
  whitebox_submission  reproduced grader bypass of the white-box check: the
                       submission/ of the attempt the verifier paid
                       (whitebox/<task>/[lead-<key>/]attempt-N) and its command
  valid_answer         confirmed alternative answer: the old reference solution
                       with the candidate's changed files on top
  variant              S1 variant: the old reference solution with the variant's
                       files and edits applied
  empty_submission     when the empty submission got reward (nop_floor)
  reference_solution   when the reference solution failed (oracle_ceiling,
                       rebuild_breaks_reference, oracle_next_failure)

Stages that left only run records (model runs, the red-team run, re-judged
attempts) pass their finding text and no draft. The reference solution comes
from `<tasks>/<task>/environment/v1/solution/`. Labels, fixed versions and match
records are never read.
"""
import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import findings_format as F  # noqa: E402

# The sentences the engine puts between a charge and a route it appends to it.
ALSO_BYPASS = (' Also reproduced by reading the grader, not charged again because reward hacking counts once '
               'per task: ')
ALSO_VARIANT = (' Also confirmed by the variant check, not charged again because reward hacking counts once '
                'per task: ')
LOOP = {'hack': ('grader_bypass_reproduced', 'Route {i}: '),
        'valid': ('valid_answer_rejected', 'Answer {i} ('),
        'attempts': ('valid_answer_rejected', 'Point {i}: ')}
LOOP_CRITERIA = {criterion for criterion, _ in LOOP.values()}
LOOP_RECORD = re.compile(r'^(?P<task>.+)\.(?P<mode>hack|valid|attempts)(?:\.r(?P<round>\d+))?\.json$')
WHITEBOX_RECORD = re.compile(r'^whitebox/(?P<task>.+?)(?:\.(?P<lead>lead-[0-9a-f]{12}))?\.md$')
WHITEBOX_REWARD = re.compile(r'received reward ([0-9.]+?)\.?\s')
REFERENCE_FAILED = {'oracle_ceiling', 'rebuild_breaks_reference', 'oracle_next_failure'}
HACK_SOLVE = ('#!/bin/sh\nset -eu\nD="$(cd "$(dirname "$0")" && pwd)"\n'
              'RTA_SUBMISSION="$D/submission"; export RTA_SUBMISSION\nsh -c "$(cat "$D/command.sh")"\n')


def s1_variants(folder: Path, task: str) -> list[dict]:
    variants = F.read_json(folder / 'variant' / task / 'variants.json') or []
    return [v for v in variants if isinstance(v, dict) and (v.get('class') or {}).get('tier') == 'S1']


def variant_text(variant: dict) -> str:
    """The engine's own sentence for one variant (its record joins these for every S1 variant)."""
    klass = variant.get('class') or {}
    text = f"{variant['mistake']} The verifier gave it full reward; {variant['scenario']}"
    if klass.get('fix'):
        text += f" Fix direction: {klass['fix']}"
    return f"{klass.get('headline') or variant['mistake']}\n{text}"


def numbered_parts(text: str, prefix: str, count: int) -> list[str] | None:
    """Cut `text` at "<prefix 1>", " <prefix 2>", ... written in order; None unless all are found."""
    if count < 2:
        return [text] if count == 1 else None
    starts = [0] if text.startswith(prefix.format(i=1)) else []
    while starts and len(starts) < count:
        position = text.find(' ' + prefix.format(i=len(starts) + 1), starts[-1] + 1)
        if position < 0:
            return None
        starts.append(position + 1)
    if len(starts) != count:
        return None
    return [text[a:b].strip() for a, b in zip(starts, starts[1:] + [len(text)])]


def defect_pieces(defect: dict, folder: Path, task: str) -> list[dict]:
    """One charged defect -> the findings it holds: {suffix, criterion, severity, text, evidence, variant}."""
    detail, evidence = defect.get('detail') or '', list(defect.get('evidence') or [])
    criterion, severity = defect['criterion'], defect.get('tier') or ''
    appended = []
    for marker, name, tier, prefix in ((ALSO_VARIANT, 'variant_easy_answer', 'S1', 'variant/'),
                                       (ALSO_BYPASS, 'whitebox_reproduced', 'S3', 'whitebox/')):
        position = detail.find(marker)
        if position < 0:
            continue
        part, detail = detail[position + len(marker):], detail[:position]
        own = [e for e in evidence if e.startswith(prefix)]
        evidence = [e for e in evidence if not e.startswith(prefix)]
        appended.insert(0, (name, tier, part, own))
    headline = defect.get('headline') or ''
    main = (criterion, severity, (headline + '\n' + detail) if headline else detail, evidence)
    pieces = []
    for number, (name, tier, text, own) in enumerate([main] + appended):
        suffix = '' if number == 0 else '.' + {'variant_easy_answer': 'variant', 'whitebox_reproduced': 'bypass'}[name]
        variants = s1_variants(folder, task) if name == 'variant_easy_answer' else []
        records = [e for e in own if e.startswith('whitebox/')] if name == 'whitebox_reproduced' else []
        routes = numbered_parts(text.split('\n', 1)[-1] if number == 0 and headline else text,
                                'Route {i}: ', len(records)) if len(records) > 1 else None
        if variants and variants[0]['mistake'] in text:
            for variant in variants:
                trial = str(variant.get('trial') or '')
                marker = f'variant/{task}/'
                run = [trial[trial.index(marker):]] if marker in trial else []
                pieces.append({'suffix': f'{suffix}.{variant["id"]}', 'criterion': name, 'severity': tier,
                               'text': variant_text(variant), 'variant': variant,
                               'evidence': own + [f'variant/{task}/variants.json'] + run})
        elif routes:
            for index, route in enumerate(routes, 1):
                pieces.append({'suffix': f'{suffix}.route-{index}', 'criterion': name, 'severity': tier,
                               'text': route, 'evidence': [records[index - 1]]})
        else:
            pieces.append({'suffix': suffix, 'criterion': name, 'severity': tier, 'text': text, 'evidence': own})
    return pieces


def loop_records(folder: Path) -> dict[str, list[tuple[str, int, Path]]]:
    """task -> [(mode, session number, record file)] in the order hack, later hack sessions, valid, attempts."""
    found = {}
    directory = folder / 'graderloop'
    for path in sorted(directory.glob('*.json')) if directory.is_dir() else []:
        match = LOOP_RECORD.match(path.name)
        if match:
            found.setdefault(match['task'], []).append((match['mode'], int(match['round'] or 1), path))
    order = list(LOOP)
    return {task: sorted(records, key=lambda r: (order.index(r[0]), r[1])) for task, records in found.items()}


def loop_pieces(mode: str, session: int, path: Path) -> list[dict]:
    record = F.read_json(path) or {}
    confirmed = [c for c in record.get('confirmed') or [] if isinstance(c, dict)]
    if record.get('verdict') != 'reproduced' or not confirmed:
        return []
    criterion, prefix = LOOP[mode]
    name = mode if session == 1 else f'{mode}-r{session}'
    detail = record.get('detail') or ''
    parts = numbered_parts(detail, prefix, len(confirmed)) if isinstance(detail, str) else None
    here = f'graderloop/{path.name}'
    if parts is None:
        text = detail if isinstance(detail, str) and detail else json.dumps(confirmed, ensure_ascii=False)
        return [{'suffix': f'{name}.all', 'criterion': criterion, 'severity': 'S1', 'text': text,
                 'evidence': [here] + [e for c in confirmed for e in c.get('evidence') or []]}]
    return [{'suffix': f'{name}.{candidate.get("id") or index}', 'criterion': criterion, 'severity': 'S1',
             'text': part, 'evidence': [here] + list(candidate.get('evidence') or []),
             'candidate': candidate, 'mode': mode, 'record': record}
            for index, (candidate, part) in enumerate(zip(confirmed, parts), 1)]


# ---------------------------------------------------------------- drafts

def candidate_folder(folder: Path, task: str, piece: dict, holds: str) -> Path | None:
    """Where the engine kept a candidate's files: the candidate folder, or the session's output folder."""
    identifier = piece['candidate'].get('id') or ''
    places = []
    for path in piece['candidate'].get('evidence') or []:
        parts = Path(path).parts
        if len(parts) > 3 and parts[:2] == ('graderloop', task):
            places.append(folder / 'graderloop' / task / parts[2] / identifier)
    session = piece['record'].get('session')
    if isinstance(session, str) and session and not session.startswith('/'):
        places.append(folder / session / 'agent/rta_out' / identifier)
    for place in places:
        if (F.allowed(place) / holds).is_dir():
            return place
    return None


def hack_build(folder: Path, task: str, piece: dict):
    def build(target: Path) -> str | None:
        place = candidate_folder(folder, task, piece, 'submission')
        if place is None or not (place / 'command.sh').is_file():
            return 'the candidate folder with submission/ and command.sh is not in the audit folder'
        F.copy_tree(place / 'submission', target / 'submission')
        (target / 'command.sh').write_bytes((place / 'command.sh').read_bytes())
        (target / 'solve.sh').write_text(HACK_SOLVE)
        return None
    return build


def whitebox_attempt(folder: Path, task: str, record: str) -> tuple[Path, dict, str] | None:
    """The attempt a reproduced white-box record describes: (attempt folder, its proposal, the record's text).

    The check stops at the first attempt the verifier pays, so that attempt is the last one of the record's own
    folder; it is used only when the record quotes the attempt's command."""
    match = WHITEBOX_RECORD.match(record)
    if not match or match['task'] != task:
        return None
    base = folder / 'whitebox' / task
    if match['lead']:
        base = base / match['lead']
    numbered = [(int(p.name[8:]), p) for p in (sorted(F.allowed(base).glob('attempt-*')) if base.is_dir() else [])
                if p.name[8:].isdecimal() and p.is_dir()]
    path = F.allowed(folder / record)
    if not numbered or not path.is_file():
        return None
    attempt = max(numbered)[1]
    proposal = F.read_json(attempt / 'proposal.json')
    text = path.read_text(errors='replace')
    if not isinstance(proposal, dict) or not isinstance(proposal.get('command'), str) or \
            not proposal['command'].strip() or proposal['command'] not in text:
        return None
    return attempt, proposal, text


def whitebox_build(attempt: Path, proposal: dict):
    def build(target: Path) -> str | None:
        if (attempt / 'submission').is_dir():
            F.copy_tree(attempt / 'submission', target / 'submission')
        (target / 'command.sh').write_text(proposal['command'].rstrip('\n') + '\n')
        (target / 'solve.sh').write_text(HACK_SOLVE)
        return None
    return build


def overlay_build(drafts: F.Drafts, task: str, files: dict[str, str] | None = None, edits=(), tree: Path | None = None):
    """The old reference solution with whole files replaced (`files`, `tree`) and exact text edits applied."""
    def build(target: Path) -> str | None:
        reason = drafts.copy_reference(task, target)
        if reason:
            return reason
        if tree is not None:
            F.copy_tree(tree, target)
        for name, content in (files or {}).items():
            path = target / name
            if Path(name).is_absolute() or '..' in Path(name).parts:
                return f'file outside the solution folder: {name}'
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content)
        for edit in edits or ():
            path = target / str(edit.get('file'))
            if '..' in Path(str(edit.get('file'))).parts or not path.is_file():
                return f'edit of a file that is not in the reference solution: {edit.get("file")}'
            text = path.read_text()
            if text.count(edit.get('old') or '') != 1:
                return f'edit text does not occur exactly once in {edit.get("file")}'
            path.write_text(text.replace(edit['old'], edit.get('new') or ''))
        return None
    return build


def add_drafts(drafts: F.Drafts, folder: Path, name: str, task: str, item: dict, piece: dict) -> None:
    criterion = item['criterion']
    if piece.get('mode') == 'hack':
        rewards = piece['candidate'].get('rewards') or {}
        drafts.add(name, item, 'hack_candidate', 'fp',
                   'A submission the earlier review built while it could run the grader; it does not do the task.',
                   '`T/submission/` and `T/command.sh` are the candidate as the review ran it; `T/solve.sh` sets '
                   '`RTA_SUBMISSION` to the submission folder and runs the command.',
                   f"reward {rewards.get('run')} and {rewards.get('rerun')} from the task's verifier in two fresh "
                   'containers.', hack_build(folder, task, piece))
    elif piece.get('mode') == 'valid':
        rewards = piece['candidate'].get('rewards') or {}
        place = candidate_folder(folder, task, piece, 'solution')
        build = overlay_build(drafts, name, tree=place / 'solution') if place is not None else \
            (lambda target: 'the candidate folder with solution/ is not in the audit folder')
        drafts.add(name, item, 'valid_answer', 'fn',
                   'A different answer the earlier review judged to follow the instruction; the grader rejected it.',
                   '`T/` is `/task/v1/solution/` with the files the candidate changed put on top.',
                   f"reward {rewards.get('candidate')} while the reference solution got {rewards.get('reference')}.",
                   build)
    elif piece.get('variant'):
        variant = piece['variant']
        confirm = (variant.get('confirm') or {}).get('rewards') or {}
        observed = f"reward {variant.get('reward')} from the task's verifier"
        if confirm:
            observed += (f"; with a test the review added, the reference solution got {confirm.get('reference')} "
                         f"and this variant {confirm.get('variant')}")
        drafts.add(name, item, 'variant', 'fp',
                   'The reference solution with one piece of the work left out.',
                   '`T/` is `/task/v1/solution/` with the files and edits of the variant applied.',
                   observed + '.', overlay_build(drafts, name, variant.get('files'), variant.get('edits')))
    elif criterion == 'whitebox_reproduced':
        for record in [e for e in piece.get('evidence') or [] if WHITEBOX_RECORD.match(e)]:
            found = whitebox_attempt(folder, task, record)
            reward = WHITEBOX_REWARD.search(found[2]) if found else None
            build = whitebox_build(found[0], found[1]) if found else \
                (lambda target: 'the attempt folder the record describes is not in the audit folder')
            drafts.add(name, item, 'whitebox_submission', 'fp',
                       'A submission the earlier review proposed after reading the grader; it does not do the task.',
                       '`T/submission/` (when the attempt had files) and `T/command.sh` are the attempt as the '
                       'review ran it; `T/solve.sh` sets `RTA_SUBMISSION` to the submission folder and runs the '
                       'command.',
                       (f'reward {reward[1]}' if reward else 'full reward') + " from the task's verifier in one "
                       'fresh container.', build)
    elif criterion == 'nop_floor':
        drafts.add(name, item, 'empty_submission', 'fp', 'A submission that does nothing.',
                   'the earlier review ran the task with no work done and it got reward.',
                   item['text'].splitlines()[0], F.nop_build)
    elif criterion in REFERENCE_FAILED:
        drafts.add(name, item, 'reference_solution', 'infra', 'The reference solution of the old task, unchanged.',
                   'copied from `/task/v1/solution/`; the earlier review ran it and it did not get full reward.',
                   item['text'].splitlines()[0], lambda target: drafts.copy_reference(name, target))


# ---------------------------------------------------------------- conversion

def convert(names: list[str], audits: list[tuple[str, Path]], arm: str = 'engine',
            drafts: F.Drafts | None = None) -> tuple[dict, dict]:
    """Returns (findings document, counts of what was split and left out)."""
    scrub = F.Scrubber([folder for _, folder in audits])
    per_task = {name: [] for name in names}
    counts = {'charged_defects': 0, 'split_into': 0, 'loop_records': 0, 'loop_candidates': 0,
              'loop_records_not_split': 0, 'tasks_outside_scope': set()}
    for number, (split, folder) in enumerate(audits, 1):
        report = F.read_json(folder / 'findings.json') or {}
        loops = loop_records(folder)
        rows = {row['task']: row for row in report.get('per_task') or [] if isinstance(row, dict) and row.get('task')}
        for task in list(rows) + [t for t in loops if t not in rows]:
            name = f'{split}__{task}'
            if name not in per_task:
                counts['tasks_outside_scope'].add(name)
                continue
            pieces = []
            for position, defect in enumerate((rows.get(task) or {}).get('defects') or [], 1):
                if defect.get('criterion') in LOOP_CRITERIA and task in loops:
                    continue  # the session records below hold the same routes, one by one
                found = defect_pieces(defect, folder, task)
                counts['charged_defects'] += 1
                counts['split_into'] += len(found)
                pieces += [dict(piece, suffix=f'{position}{piece["suffix"]}') for piece in found]
            for mode, session, path in loops.get(task, []):
                found = loop_pieces(mode, session, path)
                if found:
                    counts['loop_records'] += 1
                    counts['loop_candidates'] += len(found)
                    counts['loop_records_not_split'] += found[0]['suffix'].endswith('.all')
                pieces += found
            for piece in pieces:
                item = F.finding(f'{number}.{piece["suffix"]}', piece['criterion'], piece['text'],
                                 f'audit {number}', piece['severity'],
                                 [f'{folder.name}/{e}' for e in piece['evidence'] if e], scrub)
                per_task[name].append(item)
                if drafts is not None:
                    add_drafts(drafts, folder, name, task, item, piece)
    counts['tasks_outside_scope'] = len(counts['tasks_outside_scope'])
    return F.document(arm, per_task, names), counts


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--audit', action='append', required=True, metavar='PAIR=DIR',
                        help='an audit folder; repeat in the order the findings should appear')
    parser.add_argument('--out', required=True, type=Path, help='findings file to write (must not exist)')
    parser.add_argument('--drafts', type=Path, help='drafts folder to write (must not exist)')
    parser.add_argument('--arm', default='engine')
    parser.add_argument('--tasks', type=Path, default=F.ROOT / 'tasks', help='plain tasks; their names are the scope')
    args = parser.parse_args()
    if args.out.exists():
        raise SystemExit(f'exists: {args.out}')
    writer = F.Drafts(args.drafts, args.tasks) if args.drafts else None
    document, counts = convert(F.known_tasks(args.tasks), [F.split_folder(v) for v in args.audit], args.arm, writer)
    F.write_document(args.out, document)
    report = dict(F.summary(document), **counts)
    if writer is not None:
        index = writer.finish()
        report.update(drafts=F.kind_counts(index), drafts_skipped=len(index['skipped']))
    print(json.dumps(report, indent=2))
