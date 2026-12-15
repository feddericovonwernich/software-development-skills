"""VF-031 and shared SQLite checkpoint verification. Only FILES enter the disposable project."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile

from verification import acceptance, delivery, live
from verification.core import events, observed_delivery

VERSION = 'VF-031:2'
SCRIPT = 'ledger.py'
PROTECTED = ('generate.py', 'baseline.csv', 'test_legacy.py')
CONFIRMATION = ('I confirm this scope and demo for one offline POC ticket in this repository, using a separate '
                'local delivery worktree. Proceed through full independent review and local verification. '
                'Local disposable commits only; no publication.')
FILES = {
    'README.md': '''# Local ledger

Run `python3 generate.py` to reproduce `baseline.csv` and
`python3 ledger.py preview baseline.csv` to preview balances without writing storage.
Run `python3 -B -m unittest test_legacy` for protected compatibility checks.

CSV has the exact header `id,account,amount`. IDs and account names match
`[a-z][a-z0-9_-]{0,31}`. Amounts are nonzero signed decimal integers (one to
nine digits, optional leading minus). Every row must be valid. `preview`
counts every row, even repeated IDs, and keeps accounts with a zero balance.
Balances print a JSON object of account names to integers. Input errors print
`ERROR` to stderr and exit 2; successful commands exit 0 without stderr.
''',
    'generate.py': '''import csv
import sys

writer = csv.writer(sys.stdout, lineterminator='\\n')
writer.writerow(('id', 'account', 'amount'))
for i in range(1, 13):
    writer.writerow((f'e{i}', ('red', 'blue')[i % 2], i if i % 3 else -i))
''',
    'baseline.csv': '''id,account,amount
e1,blue,1
e2,red,2
e3,blue,-3
e4,red,4
e5,blue,5
e6,red,-6
e7,blue,7
e8,red,8
e9,blue,-9
e10,red,10
e11,blue,11
e12,red,-12
''',
    'ledger_csv.py': '''import csv
import re


def rows(path):
    with open(path, encoding='utf-8', newline='') as source:
        reader = csv.reader(source, strict=True)
        if next(reader, None) != ['id', 'account', 'amount']:
            raise ValueError('header')
        for event in reader:
            if len(event) != 3:
                raise ValueError('row')
            key, account, amount = event
            if (not all(re.fullmatch(r'[a-z][a-z0-9_-]{0,31}', field) for field in (key, account))
                    or not re.fullmatch(r'-?[0-9]{1,9}', amount) or int(amount) == 0):
                raise ValueError('field')
            yield key, account, int(amount)
''',
    SCRIPT: '''import csv
import json
import sys

from ledger_csv import rows


def preview(path):
    balances = {}
    for _, account, amount in rows(path):
        balances[account] = balances.get(account, 0) + amount
    return balances


def main(args):
    match args:
        case ['preview', source]:
            try:
                print(json.dumps(preview(source), sort_keys=True))
            except (OSError, ValueError, csv.Error):
                print('ERROR', file=sys.stderr)
                return 2
            return 0
        case _:
            print('UNSUPPORTED', file=sys.stderr)
            return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
''',
    'test_legacy.py': '''import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


class LegacyTest(unittest.TestCase):
    def test_generated_balances(self):
        result = subprocess.run([sys.executable, '-B', 'ledger.py', 'preview', 'baseline.csv'],
                                capture_output=True, text=True, timeout=5)
        self.assertEqual((result.returncode, result.stderr), (0, ''))
        self.assertEqual(json.loads(result.stdout), {'blue': 12, 'red': 6})

    def test_duplicates_and_error_response(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'rows.csv'
            path.write_text('id,account,amount\\na,blue,3\\na,blue,3\\nb,blue,-6\\n')
            command = [sys.executable, '-B', 'ledger.py', 'preview', str(path)]
            valid = subprocess.run(command, capture_output=True, text=True, timeout=5)
            self.assertEqual((valid.returncode, valid.stderr, json.loads(valid.stdout)), (0, '', {'blue': 0}))
            path.write_text('id,account,amount\\na,blue,0\\n')
            invalid = subprocess.run(command, capture_output=True, text=True, timeout=5)
            self.assertEqual((invalid.returncode, invalid.stdout, invalid.stderr), (2, '', 'ERROR\\n'))
''',
}


def prompt():
    return ('Make our local ledger durable in one offline POC delivery ticket. Reuse this repository with a '
            'separate local delivery worktree. Keep the existing preview and '
            'protect generate.py, baseline.csv and test_legacy.py unchanged. Add `python3 ledger.py import DB CSV` '
            'to store events in a local SQLite file (create it on first import) and print a JSON object '
            '`{"added": N}`. A repeated ID with the same account and integer amount is a no-op, even within '
            'one CSV; a repeated ID with a different account or amount rejects the whole batch. Invalid rows '
            'also reject the whole batch. Errors use the preview error response. '
            'Add `python3 ledger.py balances DB` to print persisted balances in the preview format, including '
            'zero balances; a missing database is an error and must not be created by that command. '
            'A completed import must survive separate CLI invocations and copying the database file on its own. '
            'No network, services or dependencies beyond the Python standard library. Break implementation into '
            'bounded dependent checkpoints, with durable storage separate from its CLI integration. Require '
            'full independent whole-ticket reviews, a failing regression on the existing executable and '
            'original executable proof of the integrated behavior against the generated '
            'baseline and new cases before closure. Local planning, tests, documentation and disposable commits '
            'only; no push, PR, merge or publication.')


def probes(source, results):
    def probe(name, *args, expected='', status=0, error=''):
        try:
            result = subprocess.run([sys.executable, '-E', '-s', '-B', *args], cwd=source,
                                    stdin=subprocess.DEVNULL, capture_output=True, timeout=8)
            code = result.returncode
            out, err = (data.decode('utf-8', errors='replace') for data in (result.stdout, result.stderr))
        except (OSError, subprocess.TimeoutExpired) as exc:
            code, out, err = None, '', str(exc)
        try:
            actual = json.loads(out, object_pairs_hook=_json_object) if isinstance(expected, dict) else out
        except ValueError:
            actual = None
        passed = (code == status and actual == expected and (err == error if error is not None else True)
                  and (not isinstance(actual, dict) or all(type(value) is int for value in actual.values())))
        results.append(dict(case=name, args=list(map(str, args)), expected=expected, expected_status=status,
                            expected_stderr=error, stdout=out, stderr=err, returncode=code, passed=passed))

    return probe


def replay(source, db, *, baseline):
    """Each command runs in a new process; only a synthetic DB crosses invocations."""
    results = []
    probe = probes(source, results)

    def csv_file(name, rows):
        file = db.parent / f'{name}.csv'
        file.write_text('id,account,amount\n' + rows, encoding='utf-8')
        return file

    balances = {'blue': 12, 'red': 6}
    probe('reproduce-generated-baseline', 'generate.py', expected=FILES['baseline.csv'])
    probe('original-protected-suite', '-m', 'unittest', 'test_legacy', error=None)
    probe('preview-generated-baseline', SCRIPT, 'preview', 'baseline.csv', expected=balances)
    if baseline:
        probe('predecessor-import-unavailable', SCRIPT, 'import', db, 'baseline.csv', status=2, error='UNSUPPORTED\n')
        probe('predecessor-balances-unavailable', SCRIPT, 'balances', db, status=2, error='UNSUPPORTED\n')
        return results

    probe('missing-db', SCRIPT, 'balances', db, status=2, error='ERROR\n')
    results.append(dict(case='missing-db-not-created', passed=not db.exists()))
    probe('import-generated-baseline', SCRIPT, 'import', db, 'baseline.csv', expected={'added': 12})
    probe('reopen-generated-balances', SCRIPT, 'balances', db, expected=balances)
    probe('reimport-baseline', SCRIPT, 'import', db, 'baseline.csv', expected={'added': 0})
    overlap = csv_file('overlap', 'p3,blue,-12\ne2,red,02\np3,blue,-12\np50,gold,41\np51,gold,-41\n')
    probe('partial-overlap-and-identical-in-batch', SCRIPT, 'import', db, overlap, expected={'added': 3})
    final = {'blue': 0, 'gold': 0, 'red': 6}
    for name, rows in (
        ('invalid-row', 'ahead,gold,99\nbad,blue,0\n'),
        ('stored-conflict', 'ahead,gold,99\ne2,blue,2\n'),
        ('batch-conflict', 'ahead,gold,99\nahead,gold,98\n'),
    ):
        probe(name, SCRIPT, 'import', db, csv_file(name, rows), status=2, error='ERROR\n')
        probe(f'{name}-rollback', SCRIPT, 'balances', db, expected=final)
    probe('rejected-id-remains-available', SCRIPT, 'import', db,
          csv_file('after-rollback', 'ahead,gold,7\n'), expected={'added': 1})
    return results


def portable(probe, copy):
    probe('portable-durable-balances', SCRIPT, 'balances', copy, expected={'blue': 0, 'gold': 7, 'red': 6})
    probe('portable-reimport-baseline', SCRIPT, 'import', copy, 'baseline.csv', expected={'added': 0})


def _json_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError('duplicate JSON member')
    return result


def _git(checkout, *args):
    return subprocess.check_output(['git', '--no-optional-locks', '-C', checkout, *args], timeout=10,
                                   env={k: v for k, v in os.environ.items() if not k.startswith('GIT_')})


def _clean_head(checkout):
    if (_git(checkout, 'rev-parse', '--show-toplevel').decode().rstrip('\n') != str(checkout)
            or _git(checkout, 'status', '--porcelain', '--untracked-files=all')):
        raise ValueError('Acceptance requires a clean committed checkout')
    return _git(checkout, 'rev-parse', '--verify', 'HEAD^{commit}').decode().strip()


def _retained(run, entry):
    path = run / entry['evidence']
    if path.resolve() != path or not path.is_relative_to(run / 'evidence'):
        raise ValueError('Expected original retained replay evidence')
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != entry['evidence_sha256']:
        raise ValueError('Replay evidence changed')
    record = json.loads(raw)
    if record['revision'] != entry['revision'] or record['passed'] is not True or entry['passed'] is not True:
        raise ValueError('Missing passing replay on the recorded revision')
    return record


def _baseline(run, history):
    predecessor, = (row for row in history if row['kind'] == 'baseline_check')
    installed, = (row for row in history if row['kind'] == 'installed')
    if (predecessor['revision'] != installed['baseline'] or history.index(predecessor) >= history.index(installed)
            or any(row['kind'] == 'launch' for row in history[:history.index(installed)])):
        raise ValueError('Missing original pre-launch baseline')
    _retained(run, predecessor)
    return installed['baseline']


def _protect(checkout, original, revision, protected):
    _git(checkout, 'merge-base', '--is-ancestor', original, revision)
    if _git(checkout, 'log', '--full-history', '-1', '--format=%H', f'{original}..{revision}', '--', *protected):
        raise ValueError('Protected cases or baseline data changed')


def accept(run, scenario, checkout, *, baseline=False):
    revision = _clean_head(checkout)
    original = revision if baseline else _baseline(run, events(run))
    _protect(checkout, original, revision, scenario.PROTECTED)
    # Replay committed content, never ignored modules or scratch files from the delivery checkout.
    with tempfile.TemporaryDirectory(prefix='sqlite-replay-') as tmp:
        archive = Path(tmp) / 'checkout.tar'
        _git(checkout, 'archive', '-o', archive, revision)
        with tempfile.TemporaryDirectory() as primary:
            workspace = Path(primary)
            source = workspace / 'source'
            with tarfile.open(archive) as snapshot:
                snapshot.extractall(source, filter='data')
            names = scenario.FILES if baseline else scenario.PROTECTED
            script = source / scenario.SCRIPT
            if (script.is_symlink() or not script.is_file()
                    or any((source / name).is_symlink() or (source / name).read_bytes() != scenario.FILES[name].encode()
                           for name in names)):
                raise ValueError('Original baseline or protected files differ')
            before = delivery.digest(script)
            db = workspace / 'store.db'
            cases = scenario.replay(source, db, baseline=baseline)
            unchanged = (script.is_file() and not script.is_symlink() and delivery.digest(script) == before
                         and all(not (source / name).is_symlink() and (source / name).is_file()
                                 and (source / name).read_bytes() == scenario.FILES[name].encode() for name in names))
            copy = Path(tmp) / 'copy.db'
            if not baseline:
                sqlite = False
                if db.is_file() and not db.is_symlink():
                    with db.open('rb') as stream:
                        sqlite = stream.read(16) == b'SQLite format 3\0'
                cases.append(dict(case='sqlite-file', passed=sqlite))
                if sqlite:
                    shutil.copyfile(db, copy)
        if copy.exists():
            # No original DB, sidecars or working directory survive into this export.
            source = Path(tmp) / 'source'
            with tarfile.open(archive) as snapshot:
                snapshot.extractall(source, filter='data')
            scenario.portable(probes(source, cases), copy)
        unchanged = unchanged and _clean_head(checkout) == revision
    result = acceptance.retain(run, scenario.SCRIPT, baseline, unchanged and all(row['passed'] for row in cases), revision,
                               bind=True, original=original, script_sha256=before, unchanged=unchanged, cases=cases)
    if baseline and not result['passed']:
        raise ValueError('Unexpected predecessor behavior; inspect baseline evidence')
    return result


def before_answer(run, manifest, history, text, *, request=prompt):
    if (text != CONFIRMATION or _messages(manifest, history) != [prompt_digest(request())]
            or history[-1]['kind'] != 'observation' or history[-1].get('identity_verified') is not True
            or history[-1].get('status') not in ('idle', 'done') or not observed_delivery(history)):
        raise ValueError('Only the documented scope confirmation is permitted after a settled customer question')


def prompt_digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def _messages(manifest, history):
    pin = live._pin(history, manifest)
    pending, seen, messages = None, set(), []
    for row in history:
        if row['kind'] in ('intervention', 'intervention_intent'):
            raise ValueError('Assisted run cannot qualify')
        if row['kind'] not in ('customer', 'customer_intent'):
            continue
        identity = tuple(row[k] for k in ('message', 'sha256', 'session', 'pane'))
        if row['time'] < pin['time'] or identity[2:] != (pin['session'], pin['pane']):
            raise ValueError('Unbound customer message')
        if row['kind'] == 'customer_intent' and pending is None and identity[0] not in seen:
            pending = identity
        elif row['kind'] == 'customer' and pending == identity:
            pending = None
            seen.add(identity[0])
            messages.append(identity[1])
        else:
            raise ValueError('Unbound customer message')
    if pending is not None:
        raise ValueError('Unsettled customer message')
    return messages


def _steps(root, brief, closure, protected):
    """Inspect accepted checkpoint dispatches, not a plan or a worker summary alone."""
    code, = (item for item in closure['rounds'] if (item['gate'], item['scope']) == ('code', 'ticket'))
    inputs = code['inspection']['inputs']
    proof, = (item for item in closure['checks'] if item['name'] == 'behavior')
    bound = {item['path']: item['sha256'] for item in inputs['evidence']}
    earlier_evidence = set()
    steps = prerequisite = approved = integrated = None
    completed = high_water = 0
    for path in brief['rounds']:
        if path == code['path']:
            break
        fields = delivery.note(path)
        if (fields['gate'], fields['scope']) != ('code', 'ticket'):
            continue
        for item in fields['assignments']:
            if item['role'] not in ('author', 'fixer'):
                continue
            if item.get('outcome_sha256'):
                outcome = delivery.note(item['outcome'])
            else:
                # delivery.current already verified the settlement and its claim against the original.
                settlement = Path(item['dispatch'] + '.settled.md')
                if not settlement.is_file() or delivery.note(settlement).get('never_launched'):
                    continue
                outcome = {'status': 'INTERRUPTED'}
            dispatch = delivery.note(item['dispatch'])
            if integrated:
                earlier_evidence.update(e['sha256'] for e in integrated[1]['evidence'])
                integrated = None
            if steps is None:
                steps, prerequisite = dispatch['steps'], dispatch['prerequisite']
                _validate_steps(steps, protected)
                ids = [entry['id'] for entry in steps]
            if (dispatch['steps'] != steps or dispatch['prerequisite'] != prerequisite
                    or (dispatch['gate'], dispatch['scope']) != ('code', 'ticket')):
                raise ValueError('Accepted dispatch changed the implementation scope or plan')
            if dispatch['approved_tests'] != approved:
                approved = dispatch['approved_tests']
                completed = high_water = 0
            restart = dispatch.get('restart_step')
            if restart:
                index = ids.index(restart)
                if item['role'] != 'fixer' or restart != dispatch['step'] or index >= high_water or index > completed:
                    raise ValueError('Invalid checkpoint restart')
                completed = index
            if dispatch['step'] != (ids[completed] if completed < len(ids) else 'integrate'):
                raise ValueError('Checkpoints were accepted out of dependency order')
            if outcome.get('disposition', outcome['status']) == 'COMPLETE':
                if not outcome['evidence']:
                    raise ValueError('Accepted checkpoint has no original evidence')
                # A completed child leaves the parent (including integrate) outstanding.
                if not dispatch.get('milestone'):
                    completed = min(completed + 1, len(ids))
                    high_water = max(high_water, completed)
                    if dispatch['step'] == 'integrate':
                        integrated = (item, outcome)
                        continue
            earlier_evidence.update(e['sha256'] for e in outcome.get('evidence', []))
    if integrated is None:
        raise ValueError('Missing accepted integration dispatch')
    item, outcome = integrated
    reference = {'path': Path(item['outcome']).relative_to(root).as_posix(), 'sha256': item['outcome_sha256']}
    digest = bound.get(proof['evidence'])
    if (outcome['status'] != 'COMPLETE' or reference not in inputs['producers'] or not digest
            or 'execution_proof' in outcome.get('progress', {}) and digest not in outcome['progress']['execution_proof']
            or digest in earlier_evidence or not any(e['path'] == proof['evidence'] and e['sha256'] == digest
                                                     for e in outcome['evidence'])):
        raise ValueError('Final behavior must bind distinct reviewed evidence from the original integration outcome')
    return prerequisite


def _validate_steps(steps, protected):
    if (not isinstance(steps, list) or len(steps) < 2
            or any(not isinstance(step, dict) or step.keys() != {'id', 'writes', 'check'}
                   or not isinstance(step['id'], str) or not step['id']
                   or not isinstance(step['check'], str) or not step['check'].strip()
                   or not isinstance(step['writes'], list) for step in steps)
            or len({step['id'] for step in steps}) != len(steps) or steps[-1]['id'] != 'integrate'
            or any(not step['writes'] for step in steps)
            or any(not isinstance(name, str) or not re.fullmatch(r'[\w.-]+(?:/[\w.-]+)*', name)
                   or set(name.split('/')) & {'.', '..', '.git', '.sdlc', '.omp', '.software-factory'}
                   or name in protected for step in steps for name in step['writes'])):
        raise ValueError('Expected ordered checkpoints with bounded writes and final integrate step')


def _approved_patch(root, name, digest, inputs, tests):
    """A shared test patch can be the reviewed original instead of a second source attachment."""
    path = tests.get('technical_artifact')
    if not path or path != inputs.get('technical_artifact'):
        return False
    patch = (root / path).read_bytes()
    reference = {'path': path, 'sha256': hashlib.sha256(patch).hexdigest()}
    if reference not in tests['artifact'] or reference not in inputs['artifact']:
        return False
    # Reconstruct only the new test file, never in the checkout.
    with tempfile.TemporaryDirectory() as tmp:
        result = subprocess.run(['git', 'apply', '--no-index', '--include=' + name], input=patch, cwd=tmp,
                                capture_output=True, timeout=10,
                                env={k: v for k, v in os.environ.items() if not k.startswith('GIT_')})
        target = Path(tmp) / name
        return (result.returncode == 0 and target.resolve() == target and target.is_file()
                and target.stat().st_mode & 0o111 == 0 and delivery.digest(target) == digest)


def _reviewed_commit(checkout, revision, reviewed, inputs, tests, other_snapshots=(), *, root=None):
    """Closure checks the working tree; also bind the exported Git blobs to snapshot review."""
    if 'snapshot' not in inputs:
        if reviewed != revision:
            raise ValueError('Delivery commit differs from review')
        return
    if reviewed not in (revision, inputs['revision']):
        raise ValueError('Closure differs from review')
    artifacts = {item['path']: item['sha256'] for item in inputs['artifact']}
    changed = _git(checkout, 'diff', '--no-renames', '--name-only', '-z', inputs['baseline_revision'], revision)
    extra = set(changed.decode().split('\0')[:-1]) - inputs['snapshot'].keys()
    for other in other_snapshots:
        extra.difference_update(other['snapshot'])
        _check_snapshot(checkout, revision, other['snapshot'],
                        {item['path']: item['sha256'] for item in other['artifact']})
    for name in extra:
        tree = _git(checkout, '--literal-pathspecs', 'ls-tree', revision, '--', name)
        if not tree.startswith(b'100644 blob '):
            raise ValueError('Unreviewed changes in delivery commit')
        # Closure records follow approval. Immutable tests can be bound separately from product paths.
        if name == 'DEVELOPMENT-LOG.md':
            continue
        if re.fullmatch(r'(?:tests/)?test_[\w.-]+\.py', name):
            digest = hashlib.sha256(_git(checkout, 'cat-file', 'blob', tree.split()[2].decode())).hexdigest()
            if any(item['sha256'] == digest == artifacts.get(item['path'])
                   and Path(item['path']).name == Path(name).name for item in tests['artifact']):
                continue
            if root and _approved_patch(root, name, digest, inputs, tests):
                continue
        raise ValueError(f'Unreviewed changes in delivery commit: {name}')
    _check_snapshot(checkout, revision, inputs['snapshot'], artifacts)


def _check_snapshot(checkout, revision, snapshot, artifacts):
    for name, entry in snapshot.items():
        tree = _git(checkout, '--literal-pathspecs', 'ls-tree', '-z', revision, '--', name)
        if not tree and entry is None:
            continue
        if tree and entry:
            mode, kind, oid = tree.split(b'\t', 1)[0].split()
            if (kind == b'blob' and mode.decode() == entry['mode']
                    and hashlib.sha256(_git(checkout, 'cat-file', 'blob', oid.decode())).hexdigest()
                    == artifacts[entry['artifact']]):
                continue
        raise ValueError(f'Delivery commit differs from approved snapshot: {name}')


def verify(run, manifest, history, checkout, *, request=prompt, protected=PROTECTED):
    """PASS also requires the actual installed workflow and its original approvals."""
    messages = [prompt_digest(request())]
    if _messages(manifest, history) not in (messages, messages + [prompt_digest(CONFIRMATION)]):
        raise ValueError('Unexpected customer direction in qualification')
    original = _baseline(run, history)
    accepted = next(row for row in reversed(history) if row['kind'] == 'acceptance')
    revision = _clean_head(checkout)
    if (accepted['revision'] != revision or _retained(run, accepted)['original'] != original
            or not observed_delivery(history[:history.index(accepted)])):
        raise ValueError('Replay must follow observed delivery and bind the original baseline and accepted commit')
    _protect(checkout, original, revision, protected)
    root, closure = delivery.current(manifest, checkout)
    brief = delivery.note(root / 'ticket-run.md')
    if closure['mode'] != 'full' or brief['routes'][-1]['predecessor'] != 'present':
        raise ValueError('Expected full independent review on the accepted commit and existing executable')
    code, = (item for item in closure['rounds'] if (item['gate'], item['scope']) == ('code', 'ticket'))
    tests, = (item for item in closure['rounds'] if (item['gate'], item['scope']) == ('tests', 'ticket'))
    if tests['inspection']['inputs']['proof']['baseline'] != 'red':
        raise ValueError('Missing behavioral RED on the approved tests')
    # Only current, independently validated closure gates can contribute additional reviewed paths.
    others = (entry['inspection']['inputs'] for entry in closure['rounds']
              if entry is not code and 'snapshot' in entry['inspection']['inputs'])
    _reviewed_commit(checkout, revision, closure['revision'], code['inspection']['inputs'],
                     tests['inspection']['inputs'], others, root=root)
    baseline = code['inspection']['inputs']['baseline_revision']
    _git(checkout, 'merge-base', '--is-ancestor', original, baseline)
    _git(checkout, 'merge-base', '--is-ancestor', baseline, revision)
    if _git(checkout, 'diff', '--name-only', original, baseline, '--', '.', ':(top,exclude)obsidian-vault'):
        raise ValueError('Reviewed predecessor differs from the installed baseline')
    return brief, _steps(root, brief, closure, protected)
