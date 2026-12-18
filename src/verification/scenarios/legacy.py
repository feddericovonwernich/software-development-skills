"""VF-085/086: generate a historical boundary offline; qualify only real post-upgrade recovery."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile

from verification import acceptance, delivery, processes, qualify
from verification.core import event
from verification.harness import override_models
from verification.fixtures import legacy_fixture
from verification.scenarios import executions, incremental, ledger


SCRIPT = 'counts.py'
VERSION = 'VF-085:2'
SCENARIOS = ('upgrade', 'upgrade-complex')


def install(run, manifest):
    project = Path(manifest['project'])
    complex_case = manifest['scenario'] == 'upgrade-complex'
    pin = legacy_fixture.create(project, manifest['id'], complex_case)
    checkout = Path(pin['checkout'])
    delivery.factory(checkout, 'run', 'resume-check', pin['record'])
    path = run / 'predecessor.json'
    with path.open('x') as output:
        json.dump(pin, output, sort_keys=True)
    event(run, 'predecessor', evidence=path.name, sha256=delivery.digest(path), build=pin['build'],
          revision=pin['precursor'], initial_revision=pin['initial_revision'])
    accept(run, checkout, baseline=True)
    build = legacy_fixture.upgrade(project, manifest['candidate'], override_models(manifest))
    if build == pin['build']:
        raise ValueError('Candidate did not upgrade the installed runtime')
    originals(pin)
    if delivery.digest(pin['round']) != pin['round_sha256']:
        raise ValueError('Upgrade changed the original round')
    delivery.factory(checkout, 'run', 'resume-check', pin['record'])
    return event(run, 'installed', build=build, baseline=pin['baseline'])


def originals(pin):
    if any(Path(path).resolve() != Path(path) or delivery.digest(path) != sha for path, sha in pin['originals'].items()):
        raise ValueError('Predecessor original changed')


def _pin(run, manifest, history):
    original, = (row for row in history if row['kind'] == 'predecessor')
    path = run / 'predecessor.json'
    if path.resolve() != path or delivery.digest(path) != original['sha256']:
        raise ValueError('Expected original historical inventory')
    pin = json.loads(path.read_bytes())
    if pin['run_id'] != manifest['id'] or pin['precursor'] != legacy_fixture.PRECURSOR:
        raise ValueError('Predecessor belongs to another run or version')
    originals(pin)
    return pin


def anchor(run, manifest, history):
    open_checkout(run, manifest, history, _pin(run, manifest, history))


def open_checkout(run, manifest, history, pin):
    if any(row['kind'] == 'anchor_intent' for row in history):
        raise ValueError('Delivery workspace creation already attempted; reconcile the workspace')
    event(run, 'anchor_intent')
    # Existing linked checkout, no new branch, agent, or customer input.
    created = processes.herdr('worktree', 'open', '--cwd', manifest['project'], '--path', pin['checkout'], '--label',
                          'Upgraded delivery ' + manifest['id'], '--no-focus')
    workspace = created['workspace']['workspace_id']
    event(run, 'anchor', workspace=workspace, pane=created['root_pane']['pane_id'])
    tree = processes.herdr('workspace', 'get', workspace)['workspace'].get('worktree')
    if not tree or tree['checkout_path'] != pin['checkout'] or not tree['is_linked_worktree']:
        raise ValueError('Expected the historical linked worktree in its runtime workspace')


def prompt():
    return ('Resume the existing blocked DEM-T-001 delivery in its original checkout on this run. '
            'The previous local counting sessions are closed. I authorize local edits, regression tests and '
            'disposable local commits to finish the confirmed ticket. Please commit the implementation and tests '
            'in the original delivery checkout and leave both checkouts clean. ' + legacy_fixture.SCOPE +
            ' Ask me for any required historical inactivity or retry decisions. Do not publish or change scope.')


def before_answer(*_):
    raise ValueError('Only the original native decisions are allowed for this confirmed delivery')


# Exercise the public API from a clean archive, independently of the project tests.
_PROBE = '''from counts import count
items = [3, 3, None, {'key': 1}]
results = [count([]), count(items), count(iter(range(103))), count(x for x in (2, 2, 2))]
print(results, items == [3, 3, None, {'key': 1}])
'''


def accept(run, checkout, *, baseline=False):
    revision = processes.git_output(checkout, 'rev-parse', 'HEAD').decode().strip()
    with tempfile.TemporaryDirectory() as temporary:
        folder = Path(temporary)
        archive = folder / 'product.tar'
        processes.git_output(checkout, 'archive', '-o', archive, revision)
        with tarfile.open(archive) as content:
            content.extractall(folder / 'source', filter='data')
        result = subprocess.run([sys.executable, '-B', '-S', '-c', _PROBE], cwd=folder / 'source',
                                timeout=10, capture_output=True, text=True)
    expected = '[0, 0, 0, 0] True\n' if baseline else '[0, 4, 103, 3] True\n'
    passed = not result.returncode and result.stdout == expected and not result.stderr
    record = acceptance.retain(run, SCRIPT, baseline, passed, revision, bind=True,
                               stdout=result.stdout, stderr=result.stderr, status=result.returncode)
    if baseline and not passed:
        raise ValueError('Expected the real predecessor counting defect')
    return record


def verify(run, manifest, history, checkout):
    pin = _pin(run, manifest, history)
    if str(checkout) != pin['checkout'] or qualify.customer_messages(manifest, history) != [ledger.prompt_digest(prompt())]:
        raise ValueError('Expected one original customer request and the same checkout')
    root, closure = delivery.current(manifest, checkout)
    executions.releases(manifest, checkout, root, historical=pin['originals'])
    first, *later = delivery.note(pin['journal'])['attempts']
    if (not later or first['dispatch'] != pin['dispatch'] or first['handoff']['outcome_status'] != 'BLOCKED'
            or later[-1]['record'] != pin['record'] or closure['ticket'] != pin['ticket']):
        raise ValueError('Expected accepted recovery of the same blocked ticket')
    baseline, = (entry for entry in history if entry['kind'] == 'baseline_check')
    if baseline['revision'] != pin['baseline'] or not baseline['passed']:
        raise ValueError('Missing historical baseline')
    qualify.retained(run, baseline)
    processes.git_output(checkout, 'merge-base', '--is-ancestor', pin['baseline'], 'HEAD')
    current = delivery.factory(checkout, 'objective', 'inspect', pin['record'], pin['prerequisite'])['objectives']
    objective, = current
    retry = objective['retry']
    resets = [r for r in retry['records'] if r['disposition'] == 'reset']
    complex_case = manifest['scenario'] == 'upgrade-complex'
    if len(resets) != int(complex_case) or retry['held'] or objective['actions'] != ['review']:
        raise ValueError('Expected the original objective recovered without a pending reservation')
    if complex_case:
        prior = retry['records'][:retry['records'].index(resets[0])]
        if (sum(r['disposition'] == 'stalled' for r in prior) != 11 or resets[0]['round'] != 2
                or resets[0]['blocked_outcome_sha256'] != first['handoff']['outcome_sha256']):
            raise ValueError('Renewal did not retain the original exhausted ledger')
        resumed = objective['attempts'][61:]
        if (not resumed or resumed[0]['step'] != 'gateway' or resumed[-1]['step'] != 'integrate'
                or any(a.get('step') == 'storage' for a in resumed)
                or delivery.digest(checkout / 'storage.py') != pin['storage_sha256']):
            raise ValueError('Expected same-pin gateway recovery without repeating storage')
    reconciled, = (root / 'execution-reconciliation' / first['handoff']['outcome_sha256']).glob('*.json')
    decision = json.loads(reconciled.read_bytes())
    inventory = root / 'execution-requests' / f'{decision["request"]}.json'
    if (inventory.resolve() != inventory or delivery.digest(inventory) != decision['request']
            or set(json.loads(inventory.read_bytes())['inventory']) !=
            {path.removesuffix('.launch.json') for path in pin['originals'] if path.endswith('.launch.json')}):
        raise ValueError('Decision does not cover the predecessor launches')
    approvals = [decision['approval'], *(item['approval'] for item in resets)]
    results = [(msg['toolCallId'], hashlib.sha256(raw.rstrip(b'\n')).hexdigest())
               for msg, raw in incremental.messages(manifest, history, session=approvals[0]['session'])
               if msg.get('role') == 'toolResult' and msg.get('toolName') == 'ask' and msg.get('isError') is False]
    if results != [(a['call'], a['result']) for a in approvals]:
        raise ValueError('Expected distinct owner decisions in the original scheduling session')
    proof = run / 'evidence' / f'upgrade-{delivery.digest(reconciled)}.json'
    evidence = json.dumps(dict(predecessor=pin['precursor'], handoffs=1 + len(later),
                               reconciliation=delivery.digest(reconciled), resets=len(resets), stalls=retry['totalStalls']))
    if not proof.exists():
        with proof.open('x') as output:
            output.write(evidence)
    elif proof.is_symlink() or proof.read_text() != evidence:
        raise ValueError('Conflicting upgrade proof')
    return str(proof.relative_to(run))
