"""Git observations of a ticket's publication candidate: the content its accepted closure's reviews approved (ADR-045).

It is derived from the decisions closure verified, with closure's own functions, and never from the checkout.
"""
import hashlib
from pathlib import Path

from . import _durable
from .. import runtime
from ._final_commit import approved_state
from ..core import Failure
from ..delivery.gate import read_round
from ..delivery.ticket import (
    approved_test_decisions, approved_tests, content_problems, final_decisions, note_authorized, parse_closure_manifest,
    problem, publication_overlay, read_brief,
)
from ..planning import confirmed_intake, permission_record_project, project_versions_settled, read_note
from .artifact import current_report
from .gate import verify
from .ticket import planning_requirements


def _closure(opened):
    """The accepted closure's manifest and the current decisions it binds."""
    delivery = Path(opened['delivery_root'])
    brief, _ = read_brief(Path(opened['ticket_run']))
    digest = (current_report(opened, brief) or {}).get('closure_sha256')
    path = delivery / f'closure-{digest}.json'
    if not digest or path.is_symlink() or not path.is_file():
        raise Failure('candidate_unknown', 'The accepted closure manifest is not retained')
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != digest:
        raise Failure('candidate_unknown', 'The retained closure manifest changed')
    data = parse_closure_manifest(raw)
    final, last = final_decisions(data['mode'], data['staged'], data.get('docs_required', False))
    for entry in data['rounds']:
        fields, _ = read_round(Path(entry['path']))
        if (fields.get('gate'), fields.get('scope')) == last:
            review_mode = data.get('review_mode') if data['mode'] == 'checklist' else data['mode']
            return data, final, last, verify(opened, data['mode'], review_mode, last, entry['path'], entry.get('binding'))
    raise Failure('candidate_unknown', 'The accepted closure names no final decision')


def candidate(opened):
    """The reviewed content: a commit, the states laid over it, and the commit the change starts from."""
    data, final, last, current = _closure(opened)
    root, delivery = Path(opened['worktree']), opened['delivery_root']
    baseline = data.get('baseline_revision')
    if not baseline:
        raise Failure('candidate_unknown', 'The accepted closure names no baseline, so the reviewed change has no start')
    inputs = current[final]['inspection']['inputs']
    decisions = []
    if 'snapshot' in inputs:
        # A snapshot holds only the reviewed paths; the approved tests lie beside it (ADR-022, ADR-026).
        tests = [approved_state(root, delivery, found) for _, found in approved_test_decisions(current)]
        decisions = [('tests', approved_tests(tests)), ('code', approved_state(root, delivery, inputs))]
    documentation = current[last]['inspection']['inputs']
    if last != final and 'snapshot' in documentation:
        decisions.append(('documentation', approved_state(root, delivery, documentation)))
    return dict(commit=baseline if 'snapshot' in inputs else data['revision'], baseline=baseline,
                overlay=publication_overlay(decisions))


class Content:
    """The files of a repository's commits, as states `(mode, sha256)` and as bytes."""
    def __init__(self, root):
        self.root, self.trees, self.digests = root, {}, {}

    def entry(self, revision, path):
        if revision not in self.trees:
            self.trees[revision] = runtime.tree(self.root, revision)
        return self.trees[revision].get(path)

    def state(self, revision, path):
        entry = self.entry(revision, path)
        if entry is None:
            return None
        mode, oid = entry
        if oid not in self.digests:
            self.digests[oid] = oid if mode == '160000' else hashlib.sha256(runtime.blob(self.root, oid)).hexdigest()
        return mode, self.digests[oid]

    def raw(self, revision, path):
        entry = self.entry(revision, path)
        return None if entry is None or entry[0] == '160000' else runtime.blob(self.root, entry[1])


def differences(root, reviewed, head, tip, *, exempt=lambda content, path, start: False):
    """How the pull request's head differs from the reviewed candidate, beyond what its base already holds.

    tip is the base's commit. Returns the problems and the paths the head changes on the base.
    """
    content = Content(root)
    start = runtime.git(root, 'merge-base', tip, head).stdout.strip()
    commit, overlay = reviewed['commit'], reviewed['overlay']
    touched = {*runtime.changed(root, reviewed['baseline'], commit), *overlay}
    paths = {*runtime.changed(root, start, head), *runtime.changed(root, commit, head), *touched}
    expected = {path: overlay[path] if path in overlay else content.state(commit, path) for path in paths}
    actual = {path: content.state(head, path) for path in paths}
    base = {path: (content.state(start, path), content.state(tip, path)) for path in paths}
    before = {path: content.state(reviewed['baseline'], path) for path in touched}
    problems = content_problems(expected=expected, reviewed=touched, actual=actual, base=base, before=before,
                                exempt=lambda path: exempt(content, path, start))
    changes = sorted(path for path in paths if actual[path] not in base[path])
    return problems + owner_content(content, changes, start, tip, head), changes


def owner_content(content, paths, start, tip, head):
    """The changes that stay the owner's whatever was reviewed: a permission record and a confirmed intake."""
    found = []
    for path in paths:
        if permission_record_project(path):
            found.append(problem('owner_content', f'It changes the permission record {path}', path=path))
        elif any(confirmed_intake(content.raw(revision, path)) for revision in (start, tip, head)):
            found.append(problem('owner_content', f'{path} is a Confirmed intake', path=path))
    return found


def planning_exemption(opened, head):
    """What a ticket's own branch may change beyond the reviewed content: its note as authorized, and the counters."""
    planning = Path(opened['planning_root'])
    note = Path((planning_requirements(opened) or {}).get('path', planning / 'none'))
    if runtime.repository(Path(opened['worktree'])) != runtime.repository(planning):
        return lambda content, path, start: False
    own = note.relative_to(planning).as_posix()
    project = (note.parent.parent / 'project.md').relative_to(planning).as_posix()

    def retained(status):
        raw = _durable.transitioned_ticket(planning, opened['run'], opened['ticket'], note, status)
        return None if raw is None else read_note(note, raw=raw)

    def exempt(content, path, start):
        raw = content.raw(head, path)
        if raw is None or content.entry(head, path)[0] != '100644':
            return False
        if path == own:
            try:
                return note_authorized(read_note(note, raw=raw), retained('In Progress'), retained('Done'))
            except Failure:
                return False
        return path == project and project_versions_settled(content.raw(start, path), raw)
    return exempt
