"""Checks that a delivered run qualifies: unassisted customer messages, retained originals, reviewed commits."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

from verification import delivery, live, processes


def clean_head(checkout):
    if (processes.git_output(checkout, 'rev-parse', '--show-toplevel').decode().rstrip('\n') != str(checkout)
            or processes.git_output(checkout, 'status', '--porcelain', '--untracked-files=all')):
        raise ValueError('Acceptance requires a clean committed checkout')
    return processes.git_output(checkout, 'rev-parse', '--verify', 'HEAD^{commit}').decode().strip()


def retained(run, entry):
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


def baseline(run, history):
    predecessor, = (row for row in history if row['kind'] == 'baseline_check')
    installed, = (row for row in history if row['kind'] == 'installed')
    if (predecessor['revision'] != installed['baseline'] or history.index(predecessor) >= history.index(installed)
            or any(row['kind'] == 'launch' for row in history[:history.index(installed)])):
        raise ValueError('Missing original pre-launch baseline')
    retained(run, predecessor)
    return installed['baseline']


def customer_messages(manifest, history):
    pin = live.recorded_launch(history, manifest)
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


def reviewed_commit(checkout, revision, reviewed, inputs, tests, other_snapshots=(), *, root=None):
    """Closure checks the working tree; also bind the exported Git blobs to snapshot review."""
    if 'snapshot' not in inputs:
        if reviewed != revision:
            raise ValueError('Delivery commit differs from review')
        return
    if reviewed not in (revision, inputs['revision']):
        raise ValueError('Closure differs from review')
    artifacts = {item['path']: item['sha256'] for item in inputs['artifact']}
    changed = processes.git_output(checkout, 'diff', '--no-renames', '--name-only', '-z', inputs['baseline_revision'], revision)
    extra = set(changed.decode().split('\0')[:-1]) - inputs['snapshot'].keys()
    for other in other_snapshots:
        extra.difference_update(other['snapshot'])
        check_snapshot(checkout, revision, other['snapshot'],
                        {item['path']: item['sha256'] for item in other['artifact']})
    for name in extra:
        tree = processes.git_output(checkout, '--literal-pathspecs', 'ls-tree', revision, '--', name)
        if not tree.startswith(b'100644 blob '):
            raise ValueError('Unreviewed changes in delivery commit')
        # Closure records follow approval. Immutable tests can be bound separately from product paths.
        if name == 'DEVELOPMENT-LOG.md':
            continue
        if re.fullmatch(r'(?:tests/)?test_[\w.-]+\.py', name):
            digest = hashlib.sha256(processes.git_output(checkout, 'cat-file', 'blob', tree.split()[2].decode())).hexdigest()
            if any(item['sha256'] == digest == artifacts.get(item['path'])
                   and Path(item['path']).name == Path(name).name for item in tests['artifact']):
                continue
            if root and _approved_patch(root, name, digest, inputs, tests):
                continue
        raise ValueError(f'Unreviewed changes in delivery commit: {name}')
    check_snapshot(checkout, revision, inputs['snapshot'], artifacts)


def check_snapshot(checkout, revision, snapshot, artifacts):
    for name, entry in snapshot.items():
        tree = processes.git_output(checkout, '--literal-pathspecs', 'ls-tree', '-z', revision, '--', name)
        if not tree and entry is None:
            continue
        if tree and entry:
            mode, kind, oid = tree.split(b'\t', 1)[0].split()
            if (kind == b'blob' and mode.decode() == entry['mode']
                    and hashlib.sha256(processes.git_output(checkout, 'cat-file', 'blob', oid.decode())).hexdigest()
                    == artifacts[entry['artifact']]):
                continue
        raise ValueError(f'Delivery commit differs from approved snapshot: {name}')
