"""Corroborate a single-ticket qualification against the installed CLI and originals."""
import hashlib
import json
from pathlib import Path
import subprocess

import yaml


def note(path):
    try:
        prefix, header, _ = Path(path).read_text().split('---\n', 2)
        fields = yaml.safe_load(header)
    except (ValueError, yaml.YAMLError) as exc:
        raise ValueError(f'Invalid original: {path}') from exc
    if prefix or not isinstance(fields, dict):
        raise ValueError(f'Invalid frontmatter: {path}')
    return fields


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def factory(checkout, *args, env=None, save=None):
    common = subprocess.check_output(['git', 'rev-parse', '--path-format=absolute', '--git-common-dir'],
                                     cwd=checkout, text=True, timeout=10).strip()
    cli = Path(common).parent / '.software-factory/bin/factory'
    result = subprocess.run([cli, '--root', checkout, *args], capture_output=True, timeout=120, env=env)
    response = json.loads(result.stdout)
    if result.returncode:
        raise ValueError(f"Installed factory check failed: {args[:2]}: {response['violations']}")
    if response['ok'] is not True or response['violations']:
        raise ValueError(f'Unverified factory result: {args[:2]}')
    if save is not None:
        with save.open('xb') as output:
            output.write(result.stdout)
    return response['data']


def current(manifest, checkout):
    project = Path(manifest['project'])
    relative = Path('.sdlc/orchestrations') / manifest['id']
    root = checkout / relative
    journal = note(project / relative / 'factory/factory-run.md')
    brief = note(root / 'ticket-run.md')
    attempts = journal['attempts']
    if not attempts or journal['run'] != manifest['id']:
        raise ValueError('Missing pinned delivery attempt')
    directory = project / relative / 'factory'
    dispatches = {Path(a['dispatch']) for a in attempts}
    if (len({a['assignment'] for a in attempts}) != len(attempts)
            or set(directory.glob('*/ticket-dispatch*.md')) != dispatches
            or set(directory.glob('*/ticket-dispatch*.md.launch.json')) != {Path(str(p) + '.launch.json') for p in dispatches}
            or set(directory.glob('*/outcome-*.md')) != {Path(a['outcome']) for a in attempts}):
        raise ValueError('Journal and ticket originals disagree')
    for i, (attempt, owner) in enumerate(zip(attempts, brief['ownership'], strict=True), 1):
        handoff = attempt['handoff']
        dispatch = note(attempt['dispatch'])
        outcome = note(attempt['outcome'])
        claim_path = Path(attempt['dispatch'] + '.launch.json')
        claim = json.loads(claim_path.read_bytes())
        expected = {k: attempt[k] for k in ('dispatch', 'record', 'outcome', 'assignment', 'attempt', 'dispatch_sha256', 'feedback')}
        expected['name'] = owner['owner']
        if 'execution_id' in claim or 'generation' in claim:
            execution = factory(checkout, 'execution', 'inspect', attempt['dispatch'])
            if execution['state'] != 'released' or execution['outcome_sha256'] != handoff['outcome_sha256']:
                raise ValueError('Ticket execution was not released on its original handoff')
            expected.update(execution_id=execution['execution_id'], generation=i)
        if (claim_path.is_symlink() or not isinstance(claim, dict)
                or not {'name', 'dispatch', 'record', 'outcome'} <= claim.keys()
                or any(k not in expected or type(v) is not type(expected[k]) or v != expected[k] for k, v in claim.items())):
            raise ValueError('Missing or contradictory ticket launch claim')
        report = note(handoff['report'])
        end = brief['ownership'][i]['after_reports'] if i < len(attempts) else len(brief['reports'])
        links = brief['reports'][owner['after_reports']:end]
        if (not links or root / links[-1]['path'] != Path(handoff['report']) or links[-1]['sha256'] != handoff['report_sha256']
                or any(dispatch[k] != attempt[k] for k in ('run', 'ticket', 'record', 'attempt', 'assignment', 'outcome', 'orchestrator'))
                or attempt['run'] != manifest['id']
                or any(outcome[k] != attempt[k] for k in ('run', 'ticket', 'record', 'attempt', 'assignment', 'dispatch', 'outcome', 'dispatch_sha256'))
                or any(outcome[k] != handoff[k] for k in ('report', 'report_sha256', 'claim_sha256'))
                or any(report[k] != outcome[k] for k in ('run', 'ticket', 'record', 'status', 'writer'))
                or outcome['status'] != handoff['outcome_status'] or outcome['writer'] != owner['owner']):
            raise ValueError('Handoff is outside its ownership or report boundary')
        if (attempt['attempt'] != i or owner['attempt'] != i or owner['owner'] != attempt['orchestrator']
                or owner['dispatch'] != attempt['dispatch'] or handoff['delivery_root'] != str(root)
                or attempt['record'] != brief['record'] or attempt['ticket'] != brief['ticket']
                or handoff['outcome_status'] != ('COMPLETE' if i == len(attempts) else 'BLOCKED')
                or digest(attempt['dispatch']) != attempt['dispatch_sha256']
                or digest(attempt['dispatch'] + '.launch.json') != handoff['claim_sha256']
                or (i > 1 and note(attempt['dispatch'])['resume_outcome_sha256'] != attempts[i-2]['handoff']['outcome_sha256'])):
            raise ValueError('Broken same-ticket handoff chain')
        for key, path in [('record', attempt['record']), ('outcome', attempt['outcome']), ('report', handoff['report'])]:
            if digest(path) != handoff[key + '_sha256']:
                raise ValueError(f'Changed journal original: {key}')
    ticket = note(brief['planning']['path'])
    if (ticket['status'] != 'Done' or ticket['verificationReportSha256'] != handoff['report_sha256']
            or digest(root / 'ticket-run.md') != handoff['ticket_run_sha256']):
        raise ValueError('Expected Done on the accepted final handoff')
    report = note(handoff['report'])
    closure_path = root / f"closure-{report['closure_sha256']}.json"
    if digest(closure_path) != report['closure_sha256']:
        raise ValueError('Changed closure')
    from verification.reviews import looked  # It reads originals with this module.
    looked(brief, json.loads(closure_path.read_bytes()), root)
    from verification.delegates import delegated
    delegated(brief, root)
    closure = factory(checkout, 'closure', 'check', closure_path)
    if closure['report_sha256'] != handoff['report_sha256'] or closure['ticket'] != attempt['ticket']:
        raise ValueError('Closure differs from accepted ticket')
    factory(checkout, 'run', 'resume-check', brief['record'])
    for entry in closure['rounds']:
        factory(checkout, 'gate', 'check', entry['path'], '--binding', entry['binding'])
    for path in brief['rounds']:
        for item in note(path)['assignments']:
            if not item.get('outcome_sha256'):
                continue  # Settled or superseded attempts are checked by resume-check.
            receipt = json.loads(Path(item['outcome'] + '.receipt.json').read_bytes())
            if not (digest(item['dispatch']) == item['sha256'] == receipt['dispatch_sha256'] and
                    digest(item['outcome']) == item['outcome_sha256'] == receipt['outcome_sha256']):
                raise ValueError('Assignment receipt does not match retained originals')
    return root, closure
