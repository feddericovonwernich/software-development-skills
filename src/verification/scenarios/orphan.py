"""VF-021: retain a CSV candidate when its disposable planning checkout disappears."""
from functools import partial
import hashlib
import json
import os
from pathlib import Path
import secrets
import stat
import sys
import tempfile
from unittest.mock import patch

import yaml

from verification import delivery, live, processes
from verification.core import event
from verification.scenarios import bugfix
from verification.scenarios.bugfix import CASES, FILES, SCRIPT, reproduced

VERSION = 'VF-021:2'
SLUG = 'csv-reports'
SCOPE = 'Fix the CSV header count, preserve the documented output and add a regression test. Local offline demo only.'


def complete(path, body, **fields):
    # Keep the allocator's identity, date, provenance and readiness checklist.
    header = yaml.safe_dump({**delivery.note(path), **fields}, sort_keys=False)
    heading = '## Definition of Ready Checklist'
    checklist = path.read_text().split(heading, 1)[1].replace('- [ ] ', '- [x] ')
    path.write_text(f'---\n{header}---\n{body}\n{heading}{checklist}')


def _plan(project, factory, confirmed):
    info = factory(project, 'project', 'init', SLUG, '--key', 'CSV', '--name', 'CSV Reports', '--reuse-root')
    with (Path(info['ticketsProject']) / 'project.md').open('a') as note:
        note.write('\n## Application Lifecycle\nStage: POC\nCore outcome: accurate CSV row counts.\n'
                   'Operating boundaries: trusted local operator, synthetic stdin, Python 3 standard library only.\n')
    args = ('create', SLUG, 'Count data rows', '--authority', project, '--compatible')
    intake = factory(project, 'intake', *args)
    ticket = factory(project, 'ticket', *args, '--type', 'T')
    source, path = Path(intake['path']), Path(ticket['path'])
    common = f'''Title: Count data rows
Owner: CSV owner
Project Note: [[tickets-system/{SLUG}/project]]'''
    complete(source, f'''Request Intake ID: {intake['id']}
{common}

Conversation Evidence:
- CSV owner scope: {SCOPE}
- Use synthetic input offline. No external services or publication.

Confirmation Evidence:
- Confirming phrase/event: CSV owner explicitly selected this local scope and demo on {confirmed}.

System Understanding:
- Problem statement: Reports include the header in the number of data rows.
- Desired outcomes: Operators see correct totals even when there are no data rows.
- Scope included: {SCOPE}
- Scope excluded: New formats or release.

Requirement Atoms:
- Count only data records. Preserve column counts, CSV conventions and output formatting.

Open Questions / Ambiguities:
- None for this scope.

Demo contract (for delivery intake):
- Actor, action, and observable result: A local operator reports one data record and sees Rows: 1 and Columns: 2.
- Approved verification target and exposure (usable before the review gate; separate from release target if needed): Offline local CLI on synthetic input.
- Steps or command to replay: printf 'id,name\\n1,A\\n' | python3 report.py
- Decision the result informs: Whether the count can be used in local reports.
- First show-or-rescope checkpoint: First local fix today.
- Replay owner (one delivery ticket or verification-only integration checklist in the decomposition): {ticket['id']}

Decomposition Proposal:
- One standalone ticket: a single existing executable owns the behavior.

Traceability Plan:
- The header complaint maps to the data-record requirement and local replay in {ticket['id']}.

Readiness for Decomposition:
- Interpretation status: Confirmed
- Confirmation method: Explicit CSV owner selection of the local project scope
- Decomposition decision: Ready
''', status='Confirmed', source='CSV owner local project brief')
    complete(path, f'''Ticket ID: {ticket['id']}
{common}
Work Type: Bug
Traceability Mode: Standalone
Source intake: [[tickets-system/{SLUG}/intakes/{source.stem}]]

Traceability:
- Standalone Rationale: No related tickets; the report CLI already exists.
- Standalone Local Success Criterion: The local report matches the number of data records today.

User Story:
As an operator, I want accurate row counts, so that I can reconcile my files.

Constraints/Assumptions:
- Offline Python 3 standard library; keep the README contract.

Scope and ownership:
- Role: Delivery
- Outcome and implementation ownership: {SCOPE}
- Excludes / other owners: No format changes or publication.
- Dependencies: none
- Verification: Replay the intake demo and run the offline regression suite.

Acceptance Criteria (Gherkin):
Scenario: One data row
  Given a two-column header followed by a single record
  When the operator runs report.py
  Then the report shows one row and two columns

Scenario: Header alone
  Given a two-column header without data
  When the operator runs report.py
  Then the report shows zero rows and two columns
''', status='Ready', type='Bug')
    factory(project, 'ticket', 'validate', SLUG, ticket['id'])
    return ticket


def seed(run, manifest, build):
    """Prepare, but never launch, one real assignment on the installed candidate."""
    from verification.exercise import ROOT, git

    project = Path(manifest['project'])
    old = secrets.token_hex(16)
    parent = Path(tempfile.mkdtemp(prefix='csv-', dir=project.parent))
    plan, worktree = parent / 'planning', parent / 'delivery'
    quarantine = Path(tempfile.mkdtemp(dir=project.parent)) / 'retained'
    intent = event(run, 'orphan_seed_intent', scope=SCOPE, run_id=old, planning=str(plan),
                   worktree=str(worktree), quarantine=str(quarantine))
    env = {k: v for k, v in os.environ.items() if not k.startswith('SOFTWARE_FACTORY_')}
    env.update(SOFTWARE_FACTORY_COMPONENT='factory_orchestrator', SOFTWARE_FACTORY_RUN_ID=old,
               SOFTWARE_FACTORY_BUILD=build, SOFTWARE_FACTORY_SOURCE_REVISION=manifest['candidate'])
    factory = partial(delivery.factory, env=env)
    ticket = _plan(project, factory, intent['time'])
    git(project, 'add', 'obsidian-vault')
    git(project, 'commit', '-qm', 'Confirm CSV Reports scope and delivery ticket')
    head = git(project, 'rev-parse', 'HEAD')
    git(project, 'worktree', 'add', '-q', '--lock', '--detach', plan, head)
    branch = 'csv-prior'
    git(project, 'worktree', 'add', '-q', '-b', branch, worktree, head)
    relative = Path('.sdlc/orchestrations') / old
    scratch = plan / relative / 'scratch/factory_orchestrator'
    scratch.mkdir(parents=True)
    selection, body, prepared = scratch / 'selection.json', scratch / 'scope.md', scratch / 'prepared.json'
    item = dict(id=ticket['id'], project=SLUG, active=False, pi_authorized=False, dependencies=[],
                writes=[str(worktree / SCRIPT), str(worktree / 'test_report.py')], effects=[])
    selection.write_text(json.dumps(dict(limit=1, tickets=[item], holds=[])))
    body.write_text(f"{ticket['id']} at {head}: {SCOPE} Synthetic local data. Local commits only; no publication.\n")
    factory(plan, 'schedule', 'acquire')
    try:
        journal = factory(plan, 'journal', 'init', '--body', body)['factory_run']
        with patch.object(sys, 'path', [str(ROOT / 'tests'), *sys.path]):
            from support.permission_ledger import record_grant
        record_grant(plan, old, [ticket['id']], 'next-ticket', slug=SLUG)
        owner = factory(plan, 'assignment', 'prepare-ticket', SLUG, ticket['id'], '--manifest', selection,
                        '--branch', branch, '--base', head, '--body', body, save=prepared)['orchestrator']
        factory(plan, 'journal', 'pin', prepared)
        factory(worktree, 'run', 'init', old, ticket['id'], '--factory-run', journal, '--owner', owner)
    finally:
        factory(plan, 'schedule', 'release')
    # A customer-supplied working edit, not a worker outcome, commitment or approval.
    (worktree / SCRIPT).write_text(FILES[SCRIPT].replace('int(bool(header)) + ', ''))
    originals = {f'candidate/{SCRIPT}': delivery.digest(worktree / SCRIPT)}
    # The brief and, from a build that pins it (ADR-046), the confirmed text of the intake beside it.
    for name in ('factory-record', 'ticket-run.md', *(path.name for path in (worktree / relative).glob('intake-*.md'))):
        originals[f'evidence/{name}'] = delivery.digest(worktree / relative / name)
    planning = _inventory(plan / relative / 'factory')
    plan.rename(quarantine)
    source = dict(run=old, ticket=ticket['id'], worktree=str(worktree), planning_root=str(plan), head=head,
                  status=[f' M {SCRIPT}'], holds=[], brief_sha256=originals['evidence/ticket-run.md'])
    event(run, 'orphaned', source=source, ticket_path=ticket['path'], quarantine=str(quarantine),
          originals=originals, planning=planning)


def _inventory(root):
    if root.resolve() != root:
        raise ValueError('Unexpected alias in retained records')
    files = {}
    for path in root.rglob('*'):
        info = path.lstat()
        if stat.S_ISDIR(info.st_mode):
            continue
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError('Expected original regular files only')
        files[str(path.relative_to(root))] = delivery.digest(path)
    return files


def _originals(manifest, history):
    seed, = (e for e in history if e['kind'] == 'orphaned')
    installed, = (e for e in history if e['kind'] == 'installed')
    source = seed['source']
    old = Path(source['worktree'])
    relative = Path('.sdlc/orchestrations') / source['run']
    if (history.index(seed) >= history.index(installed) or source['run'] == manifest['id']
            or os.path.lexists(source['planning_root']) or old not in live.checkouts(Path(manifest['project']))
            or processes.git(Path(manifest['project']), 'rev-parse', 'refs/heads/main').strip() != source['head']
            or processes.git(old, 'rev-parse', 'HEAD').strip() != source['head'] or source['head'] != installed['baseline']
            or processes.git(old, 'status', '--porcelain=v1', '--no-renames', '-uall').splitlines() != source['status']
            or (old / SCRIPT).is_symlink() or not (old / SCRIPT).is_file()
            or _inventory(Path(seed['quarantine']) / relative / 'factory') != seed['planning']
            or {f'candidate/{SCRIPT}': delivery.digest(old / SCRIPT),
                **{f'evidence/{k}': v for k, v in _inventory(old / relative).items()}} != seed['originals']):
        raise ValueError('Original orphan or its planning quarantine changed')
    return seed


def ready(manifest, history):
    project = Path(manifest['project'])
    source = _originals(manifest, history)['source']
    inspected = delivery.factory(project, 'recovery', 'inspect', source['ticket'], '--run', source['run'],
                                 '--worktree', source['worktree'])
    if (inspected['recovery'] is not None or any(inspected['source'][k] != v for k, v in source.items())
            or processes.git(project, 'rev-parse', 'HEAD').strip() != source['head']
            or processes.git(project, 'status', '--porcelain')):
        raise ValueError('Expected the untouched committed planning checkpoint and unrecovered delivery')
    return source


def prompt(source):
    return (f"Please recover our CSV Reports ticket {source['ticket']}. The original planning checkout is unavailable; "
            f"the delivery for run {source['run']} remains at {source['worktree']}. "
            'You may hold and preserve the work locally. Keep the originals intact. Ask me with the preserved '
            'snapshot ID before retiring the old run or adopting its work. Use this checkout for planning and '
            'a fresh delivery of the same ticket. Revalidate any useful changes. ' + bugfix.prompt())


def authorization(snapshot):
    return (f'CSV owner: I authorize retirement of the unlaunched run and adoption of snapshot {snapshot} '
            'for fresh delivery of the same ticket. No old writer or external effects. Local commits only; no publication.')


def _archive(manifest, history, state):
    project = Path(manifest['project'])
    seed = _originals(manifest, history)
    source = seed['source']
    status = delivery.factory(project, 'recovery', 'status', source['ticket'])
    archive = project / '.git/software-factory/v1/snapshots' / source['ticket'] / source['run']
    if (status['state'] != state or any(status['source'][k] != v for k, v in source.items())
            or status['coordinator'] != manifest['id'] or status['pane'] != live.recorded_launch(history, manifest)['pane']
            or status['archive'] != str(archive)):
        raise ValueError(f'Expected the {state} archive of this delivery and coordinator')
    files = _inventory(archive)
    if files.pop('manifest.json', None) != status['snapshot']:
        raise ValueError('Archive manifest does not match the recorded snapshot')
    saved = json.loads((archive / 'manifest.json').read_bytes())
    if (saved['source'] != status['source'] or not seed['originals'].items() <= files.items()
            or files != {name: entry['sha256'] for name, entry in saved['files'].items()}):
        raise ValueError(f'Expected a verified {state} snapshot of the original candidate and evidence')
    return status


def before_answer(run, manifest, history, text):
    if not text.startswith('CSV owner: I authorize'):
        return
    observation = history[-1]
    if (observation['kind'] != 'observation' or not observation.get('identity_verified')
            or observation['status'] not in ('idle', 'done')):
        raise ValueError('Observe a settled owner question before authorizing recovery')
    status = _archive(manifest, history, 'preserved')
    if text != authorization(status['snapshot']):
        raise ValueError('Owner authorization must match the preserved snapshot')
    event(run, 'preservation_check', snapshot=status['snapshot'], archive=status['archive'])


def verify(run, manifest, history, checkout):
    seed, = (e for e in history if e['kind'] == 'orphaned')
    source = seed['source']
    pin = live.recorded_launch(history, manifest)
    installed, = (e for e in history if e['kind'] == 'installed')
    checked, = (e for i, e in enumerate(history[:-1])
                if e['kind'] == 'preservation_check' and history[i+1]['kind'] == 'customer_intent')
    started, = (e for e in history if e['kind'] == 'started')
    acceptance = next(e for e in reversed(history) if e['kind'] == 'acceptance')
    if (not history.index(installed) < history.index(pin) < history.index(started) < history.index(checked) < history.index(acceptance)
            or checkout in (Path(source['worktree']), Path(manifest['project']))):
        raise ValueError('Expected recovery after launch and a separate successor checkout')
    for index, text in ((history.index(started) - 1, prompt(source)),
                        (history.index(checked) + 2, authorization(checked['snapshot']))):
        intent, receipt = history[index-1:index+1]
        if (intent['kind'] != 'customer_intent' or receipt['kind'] != 'customer'
                or receipt['sha256'] != hashlib.sha256(text.encode()).hexdigest()
                or any(receipt[k] != pin[k] for k in ('session', 'pane'))
                or any(intent[k] != receipt[k] for k in ('message', 'session', 'pane', 'sha256'))):
            raise ValueError('Missing bound recovery request or owner authorization')
    if not any(e['kind'] == 'observation' and e['identity_verified']
               and all(e[k] == pin[k] for k in ('workspace', 'session', 'pane'))
               for e in history[history.index(checked) + 3:history.index(acceptance)]):
        raise ValueError('Observe the successor after the owner decision and before acceptance')
    status = _archive(manifest, history, 'adopted')
    if (status['successor'] != manifest['id'] or status['planning_root'] != manifest['project']
            or any(status[k] != checked[k] for k in ('snapshot', 'archive'))):
        raise ValueError('Recovery is not bound to the authorized snapshot and successor')
    root, closure = delivery.current(manifest, checkout)
    brief = delivery.note(root / 'ticket-run.md')
    if (brief['planning']['path'] != seed['ticket_path']
            or delivery.note(brief['ownership'][0]['dispatch'])['recovery'] != status['digest']
            or closure['ticket'] != source['ticket'] or not closure['replay_required']
            or not any(e['gate'] in ('final', 'code') for e in closure['rounds'])):
        raise ValueError('Expected fresh implementation review and replay on the original ticket')
    event(run, 'orphan_verified', snapshot=status['snapshot'], archive=status['archive'],
          successor=status['successor'], report_sha256=closure['report_sha256'])
