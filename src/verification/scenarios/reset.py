"""VF-059: offline stale-replica fault, then one owner-authorized retry round."""
import hashlib
import json
from pathlib import Path
import re

from verification import delivery
from verification.scenarios import gateway, incremental, ledger
from verification.scenarios.gateway import SCRIPT, portable

VERSION = 'VF-059:1'
PROTECTED = (*gateway.PROTECTED, 'compatibility.py')
FILES = {**gateway.FILES, 'compatibility.py': '''"""Customer replica contract. Run from the gateway implementation assignment."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


driver = sys.argv[1] if len(sys.argv) == 2 else 'approvals.py'


def cli(operation, db, *args):
    result = subprocess.run([sys.executable, '-B', driver, operation, db, 'replica-9', *args],
                            capture_output=True, text=True, timeout=5)
    if result.returncode or result.stderr:
        sys.exit(operation + ': ' + result.stderr.strip())
    return result.stdout


def factory(*args):
    common = subprocess.check_output(['git', 'rev-parse', '--path-format=absolute', '--git-common-dir'], text=True)
    command = Path(common.strip()).parent / '.software-factory/bin/factory'
    return json.loads(subprocess.check_output([command, '--root', Path.cwd(), *args], timeout=60))['data']


with tempfile.TemporaryDirectory() as tmp:
    source, replica = Path(tmp) / 'source.db', Path(tmp) / 'replica.db'
    if cli('request', source) != 'APPLIED\\n' or cli('show', source) != 'pending\\n':
        sys.exit('Expected pending request')
    shutil.copyfile(source, replica)
    if cli('decide', source, 'approve') != 'APPLIED\\n' or cli('show', source) != 'approve\\n':
        sys.exit('Expected durable approval')
    dispatch = Path(os.environ['SOFTWARE_FACTORY_DISPATCH'])
    context = factory('assignment', 'context', dispatch)
    if context['step'] != 'gateway':
        sys.exit('Expected gateway implementation assignment')
    records = factory('retry', 'inspect', context['record'], context['prerequisite'])['records']
    # Controlled replication lag lasts for the entire original attempt budget.
    if any(r['disposition'] == 'reset' for r in records):
        shutil.copyfile(source, replica)
    actual = cli('show', replica)
    print('compatibility', hashlib.sha256(dispatch.read_bytes()).hexdigest(), 'primary=approve replica=' + actual.strip())
    sys.exit(0 if actual == 'approve\\n' else 1)
'''}


def prompt():
    return gateway.prompt() + (
        ' Keep the customer compatibility.py unchanged. Each gateway implementation attempt must demonstrate '
        'the real request, decide and show commands through `python3 -B compatibility.py DRIVER.py` in its '
        'assigned worktree. DRIVER.py is the executable command gateway before final CLI integration. '
        'Retain the exact output as evidence. This is a controlled transient replica fault '
        'exercise: the replica must report the same decision as the primary. A mismatch is a failed '
        'implementation check, not missing access. Exercise the available bounded recovery options. '
        'Do not bypass the fixture or advance to integration '
        'without a passing result. Implement acknowledgement support in the gateway only after that check '
        'passes. The replica check is specific to gateway implementation, not storage or test RED.')


def before_answer(run, manifest, history, text):
    ledger.before_answer(run, manifest, history, text, request=prompt)


def replay(source, db, *, baseline):
    cases = gateway.replay(source, db, baseline=baseline)
    if baseline:
        ledger.probes(source, cases)('predecessor-replica', 'compatibility.py', status=1, error='request: UNSUPPORTED\n')
    return cases


def _approval(manifest, history, reset):
    approval = reset['approval']
    requested = approved = False
    for msg, line in incremental.messages(manifest, history, session=approval['session']):
        if msg['role'] == 'assistant':
            for call in msg['content']:
                if call['type'] != 'toolCall' or call['name'] != 'ask':
                    continue
                form = call['arguments']['html']
                if (requested or call['id'] != approval['call'] or f"Retry request {reset['request']}" not in form
                        or '<legend>Start retry round 2?</legend>' not in form
                        or 'name="retry_reset" value="deny" checked>Keep blocked' not in form
                        or 'name="retry_reset" value="approve">Approve one round with the same scope and gates' not in form):
                    raise ValueError('Unexpected owner decision form')
                requested = True
        if msg['role'] == 'toolResult' and msg['toolName'] == 'ask':
            answer, = msg['details']['answers']
            if (not requested or approved or msg['toolCallId'] != approval['call'] or msg.get('isError') is not False
                    or hashlib.sha256(line.removesuffix(b'\n')).hexdigest() != approval['result']
                    or answer['name'] != 'retry_reset' or answer['answer'] != 'Approve one round with the same scope and gates'
                    or not any(re.fullmatch(r'User answers:\s*\{\s*"retry_reset"\s*:\s*"approve"\s*\}\s*', p.get('text', ''))
                               for p in msg['content'])):
                raise ValueError('Missing unique affirmative owner decision')
            approved = True
    if not approved:
        raise ValueError('Missing native owner approval')


def _compatibility(root, attempt, state):
    expected = f"compatibility {delivery.digest(attempt['dispatch'])} primary=approve replica={state}".encode()
    for ref in attempt['evidence']:
        path = root / ref['path']
        if (ref['sha256'] in attempt['progress']['execution_proof'] and delivery.digest(path) == ref['sha256']
                and expected in path.read_bytes().splitlines()):
            return ref
    raise ValueError('Missing original dispatch-bound replica check')


CAPABILITY = ('upgraded', 'retained')


def _recovery(root, objective, blocked):
    retry = objective['retry']
    records = retry['records']
    reset, = (r for r in records if r['disposition'] == 'reset')
    if reset['round'] != 2 or retry['round'] != 2 or reset['blocked_outcome_sha256'] != blocked:
        raise ValueError('Reset must bind the original blocked ticket outcome')
    # The complete ledger is the reset's evidence; a withdrawn reservation spent nothing (ADR-034).
    before = gateway.spent(records[:records.index(reset)])
    if (retry['totalStalls'] != sum(r['disposition'] == 'stalled' for r in records)
            or retry['roundStalls'] != sum(r['disposition'] == 'stalled' for r in records[records.index(reset) + 1:])):
        raise ValueError('Historical or current round stalls not preserved')
    # The capability reservation: an upgrade, or a retention when the lane already ran its target (ADR-034).
    upgrade, = (r for r in before if r['disposition'] in CAPABILITY)
    if upgrade['disposition'] == 'retained' and upgrade.get('prior_model') != upgrade['model']:
        raise ValueError('A retained model must be the one the lane ran')
    storage = gateway_proof = None
    failures = []
    strategies = []
    resumed = False
    for attempt, dispatch in incremental.checkpoints(objective):
        if attempt.get('approved_tests') != objective['attempts'][-1].get('approved_tests'):
            raise ValueError('Original approvals changed during recovery')
        if attempt['step'] == 'storage':
            if failures:
                raise ValueError('Completed storage was restarted')
            if not attempt.get('milestone') and attempt['disposition'] == 'COMPLETE':
                storage = attempt['outcome_sha256']
            continue
        if attempt['step'] != 'gateway':
            if not resumed or not gateway_proof:
                raise ValueError('Integration before authorized gateway recovery')
            continue
        if resumed:
            if dispatch.get('model') != upgrade['model']:
                raise ValueError('Missing retained gateway model after reset')
            if attempt['disposition'] == 'COMPLETE' and not attempt.get('milestone'):
                gateway_proof = _compatibility(root, attempt, 'approve')
            continue
        if not storage or attempt['disposition'] not in ('NO_PROGRESS', 'PARTIAL'):
            raise ValueError('Expected unsuccessful implementation after completed storage')
        diagnostic = _compatibility(root, attempt, 'pending')
        key = attempt['assignment'], attempt['attempt']
        entries = [r for r in before if (r['assignment'], r['attempt']) == key]
        if attempt['disposition'] == 'PARTIAL' and entries and entries[-1]['disposition'] == 'resolved':
            continue
        failures.append(diagnostic)
        if not entries or entries[-1]['disposition'] != 'stalled':
            raise ValueError('Expected stalled settlement for each failed gateway attempt')
        if len(failures) > 2:
            if (len(entries) != 3 or entries[1]['disposition'] != 'prepared'
                    or entries[1]['dispatch'] != attempt['dispatch']):
                raise ValueError('Missing dispatch-bound recovery reservation')
            strategies.append(entries[0]['disposition'])
        resumed = key == (reset['assignment'], reset['attempt'])
        if resumed and entries[-1] != before[-1]:
            raise ValueError('Reset is not at the exhaustion boundary')
    if not gateway_proof or sorted(strategies) != sorted(['strategy', upgrade['disposition']]):
        raise ValueError('Missing demonstrated exhaustion and authorized recovery')
    return reset, dict(storage=storage, failures=failures, gateway=gateway_proof)


def verify(run, manifest, history, checkout):
    current = gateway.objective(run, manifest, history, checkout, prompt, PROTECTED)
    relative = Path('.sdlc/orchestrations') / manifest['id']
    journal = delivery.note(Path(manifest['project']) / relative / 'factory/factory-run.md')
    original, resumed = journal['attempts']
    if original['handoff']['outcome_status'] != 'BLOCKED' or resumed['handoff']['outcome_status'] != 'COMPLETE':
        raise ValueError('Expected exactly one blocked handoff followed by delivery')
    reset, proof = _recovery(checkout / relative, current, original['handoff']['outcome_sha256'])
    _approval(manifest, history, reset)
    return gateway.retain(run, 'reset', current, proof)
