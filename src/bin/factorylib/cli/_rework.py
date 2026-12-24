"""Gather what a completed producer attempt left, what its review bound and what the checkout holds now (ADR-049).

The owners decide: GateRound whether the review asks for a change (corrections), TicketDelivery whether that makes the
attempt's work required again (corrected, authored), and RetryBudget whether its success admits the dispatch.
"""
import ast
import hashlib
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from ..core import Failure
from ..delivery.assignment import PRODUCER_LANES, read_dispatch
from ..delivery.gate import predecessor_field
from ..delivery.ticket import UNKNOWN, added, authored, corrected, effects_unknown, identity
from ..runtime import git
from ._progress import _file, _product, _tree, patched_paths
from ._publication import worktree_input
from .handoff import _REVIEWERS, writer_ledger
from .hold import holds_at


def earned(opened, brief, fields, role, prerequisite):
    """What dispatch_slot asks of a halted budget for this dispatch: the delivery, and the attempts whose success counts;
    None where no success can admit it."""
    if role in _REVIEWERS:
        from .retry import lane_verdicts
        return opened, lambda: lane_verdicts(opened, prerequisite, (fields['gate'], fields['scope'], role))
    if role not in PRODUCER_LANES:
        return None  # A verifier is no attempt of the objective: it neither earns nor spends its success.
    return opened, lambda: required_again(opened, brief, fields['gate'], fields['scope'], prerequisite)


def _rounds(opened, brief, gate, scope):
    root = Path(opened['delivery_root'])
    ledgers = ((link, writer_ledger(link, root, opened['record'])) for link in brief['rounds'])
    return [(link, fields) for link, fields in ledgers if (fields['gate'], fields['scope']) == (gate, scope)]


def _launched(opened, brief, gate, scope):
    """The decision's launched attempts: a dispatch that is prepared but not launched has done nothing yet."""
    from .objective import _history
    return [a for a in _history(opened, brief, target=(gate, scope)) if a['launch'] not in ('not_started', 'unclaimed')]


def _completed(attempt):
    return attempt['disposition'] == 'COMPLETE' and 'outcome_sha256' in attempt


def required_again(opened, brief, gate, scope, prerequisite):
    """The identity of the objective's latest attempt, as a set, when a review made its work necessary again; else empty."""
    from ._review_status import _on_route, requested_changes
    rounds = _rounds(opened, brief, gate, scope)
    if not rounds or not _on_route(rounds[-1][1], brief) or effects_unknown(holds_at(Path(opened['delivery_root']))):
        return frozenset()
    history = _launched(opened, brief, gate, scope)
    position = next((i for i in reversed(range(len(history))) if history[i]['prerequisite'] == prerequisite), None)
    latest = None if position is None else history[position]
    if latest is None or not _completed(latest) or 'steps' in latest:
        return frozenset()
    inputs, verdicts = requested_changes(opened, brief, rounds, latest['outcome_sha256'])
    if not verdicts:
        return frozenset()
    others = [a for a in history if a['prerequisite'] != prerequisite]
    later = [a for a in history[position + 1:] if a['prerequisite'] != prerequisite and _completed(a)]
    if _changed(opened, inputs, latest, history[:position], others, later):
        return frozenset({identity(latest)})
    return frozenset()


def reopened(opened, brief, attempt):
    """Whether the coordinator opened more producer work on the decision after the round of this attempt."""
    from ._review_status import _on_route
    rounds = _rounds(opened, brief, attempt['gate'], attempt['scope'])
    last = rounds[-1][1]
    following = last['assignments'][-1]['dispatch'] != attempt['dispatch'] if last['assignments'] else True
    return following and 'manifest' not in last and _on_route(last, brief)


def _changed(opened, inputs, latest, earlier, others, later):
    tree, root = Path(opened['worktree']), Path(opened['delivery_root'])
    record = _record(tree, latest)
    paths, documents = _reviewed(tree, root, inputs, latest, record)
    patches = [patched_paths(tree, root / item['path']) for a in later for item in a.get('evidence', [])]

    def present(name):
        return _present(tree, name)

    if (corrected(paths, record, [_record(tree, a) for a in later], present, added(paths, patches))
            or authored(paths, record, [_record(tree, a) for a in others])):
        return True
    # An architecture document or a plan has no path in the checkout: its author is who handed it in first.
    known = {item['sha256'] for a in earlier for item in a.get('evidence', [])}
    return any(item['sha256'] in documents - known for item in latest.get('evidence', []))


def _digest(entry):
    return entry and entry['sha256']


def _record(tree, attempt):
    progress = attempt.get('progress') or {}
    captured = {}
    for item in attempt.get('evidence', []):
        name = worktree_input(item)
        if name:
            captured.setdefault(name, set()).add(item['sha256'])
    unread = 'changed_paths' not in progress or bool(progress.get('error'))
    changed = {} if unread else {name: _digest(entry) for name, entry in progress['changed_paths'].items()}
    base = read_dispatch(Path(attempt['dispatch']))[0].get('progress_baseline')
    return dict(changed=changed, captured=captured, unread=unread, began=_baseline(tree, base), base=base or {})


def _baseline(tree, base):
    """began(name): the content of a path when the attempt was dispatched."""
    committed = {}

    def began(name):
        if not base:
            return UNKNOWN
        for known in (base['dirty'], base['protected']):
            if name in known:
                return _digest(known[name])
        if not committed:
            committed.update(_tree(tree, base['head']))
        if name not in committed:
            return None
        from .closure import _git
        return hashlib.sha256(_git(tree, 'cat-file', 'blob', committed[name][1])).hexdigest()
    return began


def _present(tree, name):
    try:
        return _digest(_file(tree, name)[0])
    except (Failure, OSError):
        return UNKNOWN


def _reviewed(tree, root, inputs, latest, record):
    """The checkout paths a review binding holds as its deliverable, each with the digest it bound (UNKNOWN for a patch that
    does not apply to the revision its work starts from),
    and the digests of an architecture or plan deliverable that names no path."""
    artifacts = {item['path']: item['sha256'] for item in inputs['artifact']}
    if 'snapshot' in inputs:
        return {name: entry and artifacts[entry['artifact']] for name, entry in inputs['snapshot'].items()}, set()
    document = latest['gate'] == 'architecture' or latest['scope'] == 'plan'
    technical = inputs.get('technical_artifact')
    # Without a designated artifact a tests round has no proof to renew (tests_correction).
    chosen = [technical] if technical else [] if latest['gate'] == 'tests' and not document else list(artifacts)
    paths, documents = {}, set()
    for name in chosen:
        found = _paths(tree, root, dict(path=name, sha256=artifacts[name]), inputs, record, (latest['gate'], latest['scope']))
        # A file bound beside its patch shows its bytes, whether the patch applies or not.
        paths.update((path, state) for path, state in found.items() if state is not UNKNOWN or path not in paths)
        if document and not found:
            documents.add(artifacts[name])
    return paths, documents


def _unquoted(name):
    """A file name as a patch header writes it: Git quotes an unusual one as a C string, which a bytes literal reads. A
    line of a commit message can look like a header, so what does not read as a quoted name stays as it is."""
    if re.fullmatch(rb'"(?:[^"\\]|\\.)*"', name):
        try:
            name = ast.literal_eval('b' + ''.join(chr(byte) if byte < 128 else f'\\{byte:03o}' for byte in name))
        except (ValueError, SyntaxError):
            pass
    return os.fsdecode(name)


def _applied(tree, retained, names, revision):
    """The content a retained patch gives each of these paths on this revision, by digest; None when it does not apply.
    It is applied to copies in a temporary folder: neither the checkout nor its repository changes."""
    from .closure import _git
    moved = re.findall(rb'^(?:rename|copy) from (.+)$', retained.read_bytes(), re.MULTILINE)
    sources = names | {_unquoted(name) for name in moved}
    with TemporaryDirectory() as folder:
        folder = Path(folder).resolve()
        for name, (mode, oid) in _tree(tree, revision):
            if name not in sources:
                continue
            if mode == '120000':
                return None
            target = folder / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(_git(tree, 'cat-file', 'blob', oid))
        before = {name: _present(folder, name) for name in names}
        applied = git(folder, 'apply', '--', str(retained), check=False)
        after = {name: _present(folder, name) for name in names}
    # Git skips the files of a patch in a folder that some repository holds: that shows nothing either.
    return after if applied.returncode == 0 and after != before else None


def _paths(tree, root, item, inputs, record, decision):
    """The checkout paths of one retained artifact, from the first source that answers: where it was captured, the files of
    its patch, or the only product path that held these bytes in a bound revision, or when the attempt was dispatched or done."""
    origin = worktree_input(item)
    if origin:
        return {origin: item['sha256']}
    retained = root / item['path']
    patched = patched_paths(tree, retained)
    if patched:
        start = inputs.get(predecessor_field(*decision))
        found = _applied(tree, retained, patched, start) if start and len(start) == 40 else None
        return found or dict.fromkeys(patched, UNKNOWN)
    oid = _file(retained.parent, retained.name, 'sha1')[1]
    same = {name for name, entry in record['base'].get('dirty', {}).items() if _digest(entry) == item['sha256']}
    same.update(name for name, state in record['changed'].items() if state == item['sha256'])
    for revision in {inputs.get('revision'), inputs.get('baseline_revision')}:
        if revision and len(revision) == 40:
            same.update(name for name, entry in _tree(tree, revision) if entry[1] == oid[1] and _product(name))
    return dict.fromkeys(same, item['sha256']) if len(same) == 1 else {}
