"""Merge the pull request of a project's planning branch, which nobody reviews: vault validation and CI judge it (ADR-045)."""
from contextlib import contextmanager
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace

from . import _confirmations, _merge, _outgoing, _permissions, docs, ticket
from .. import runtime
from .._layout import RUNS
from ..core import Failure, component, result
from ..delivery.ticket import matching_pull, problem, publication, read_ticket_dispatch, ticket_dispatch_attempt
from ..planning import (
    confirmed_intake, field, filename_id, filing_location, how_to_confirm, permission_record_project, planning_kind, planning_problems,
    project_versions_settled, read_note, ticket_type,
)
from .intake import resolve
from .project import project_dir

LABELS = {'ticket': 'Ticket ID', 'epic': 'Epic ID', 'intake': 'Request Intake ID'}
DELIVERABLE = {'Ready': False, 'In Progress': True, 'Blocked': True}  # Whether delivery already started it.


def merge(args):
    from .recovery import planning_branch
    from .schedule import require_owner
    root, slug = Path(args.root), component(args.target)
    project_dir(root, slug)
    require_owner(root)
    branch = planning_branch(root)
    _require_planning(root, branch)
    where = runtime.github_repository(root)
    base, head = where['default'], runtime.revision(root, 'HEAD')

    def permission():
        return _permissions.answer(root, slug, 'merge', run=os.environ.get('SOFTWARE_FACTORY_RUN_ID') or None)
    pulls = runtime.pulls_of(root, where, branch)
    pull = matching_pull(pulls, where['name'], branch, base, head=head)
    asked = permission()
    facts = dict(branch=branch, base=base, head=head, skipped=[],
                 pull_request=pull and {key: pull[key] for key in ('number', 'url', 'state', 'merged')},
                 uncommitted=runtime.git(root, 'status', '--porcelain').stdout.splitlines())
    if pull and pull['merged']:
        return result(publication(asked, [], state='merged', **facts))
    problems, carried = [], set()

    def before():
        carried.update(_carried(root, where, pulls, base))
        return []
    _merge.gather(problems, before)
    if pull is None:
        problems.append(problem('no_pull_request', f'{branch} has no pull request at {head[:12]}; push it and open one'))
    else:
        def state():
            found, facts['skipped'] = _merge.github_state(root, where, pull['number'], head, branch, base, asked.get('checks', []))
            return found
        _merge.gather(problems, state)
    tip = runtime.fetch_branch(root, base)
    if runtime.git(root, 'merge-base', '--is-ancestor', tip, head, check=False).returncode:
        problems.append(problem('base_moved', f'{base} moved on; merge it into {branch} and push again'))
    else:
        _merge.gather(problems, lambda: _content(root, slug, tip, head, carried))
        _merge.gather(problems, lambda: _validated(root, slug, tip, head, args.implementation_root))
    found = publication(asked, problems, next_step=_next(slug, problems), state='open' if pull else 'missing', **facts)
    if args.check:
        return result(found)
    if found['answer'] != 'allowed':
        return _merge.refusal(found)

    @contextmanager
    def fence():
        with _permissions.fence(root, slug, permission) as answer:
            # The validation judged the head as what the base will hold, which is so only while the base has not moved.
            if runtime.remote_tip(root, base) != tip:
                raise Failure('base_moved', f'{base} moved on while this ran; merge it into {branch} and push again')
            changed = [item for item in _content(root, slug, tip, head, carried) if 'intake' in item]
            if changed:  # The owner took it back, or confirmed another text, while this ran.
                raise Failure('intake_unconfirmed', f"{changed[0]['message']}. {how_to_confirm(slug, [changed[0]['intake']])}")
            yield answer
    return result(dict(found, **_merge.merge(root, where, pull, head, branch, base, asked['checks'], fence)))


def _require_planning(root, branch):
    """Refuse a branch that any ticket dispatch names: it is a delivery's, and only its reviews can answer for it."""
    for path in (root / RUNS).glob('*/factory/*/ticket-dispatch*.md'):
        if ticket_dispatch_attempt(path.name) is not None and read_ticket_dispatch(path)[0].get('branch') == branch:
            raise Failure('delivery_branch', f'{branch} is the branch of a ticket; merge it with `publish merge RECORD`')


def _carried(root, where, pulls, base):
    """The commits that merged pull requests of this branch already carried into this same base."""
    return {commit for pull in pulls if pull['merged'] and pull['base'] == base
            and pull['repository'] == pull['head_repository'] == where['name']
            for commit in runtime.pull_commits(root, where, pull['number'])}


def _final(root, tip, head):
    """The whole difference with the base, in the shape of one commit's changes."""
    before, after = runtime.tree(root, tip), runtime.tree(root, head)
    for path in runtime.changed(root, tip, head):
        mode, oid = after.get(path, (None, None))
        yield dict(commit=head, path=path, mode=mode, oid=oid, removed=oid is None,
                   parents=[before[path][1]] if path in before else [])


def _filing(root, slug, revision):
    shown = runtime.git(root, 'show', f'{revision}:obsidian-vault/tickets-system/{slug}/project.md').stdout
    return filing_location('intake', False, read_note(Path('project.md'), raw=shown.encode())[0], slug)


def _intake(root, slug, path, raw):
    """What the owner said of an intake as this commit has it: None for any other note and for one that is not Confirmed."""
    if not confirmed_intake(raw):
        return None
    try:
        return _confirmations.answer(root, slug, _confirmations.seen(Path(path), raw))
    except Failure as exc:
        if exc.code == 'invalid_confirmations':
            raise
        return 'unreadable'


def _content(root, slug, tip, head, carried):
    """What in the difference or in an outgoing commit is the owner's to merge."""
    commits = _outgoing.outgoing(root, root, tip, head, carried=carried)
    intakes = _filing(root, slug, tip)

    def judged(change, final):
        def raw(oid):
            return runtime.blob(root, oid) if oid else None
        kind = planning_kind(change['path'], '100644' if change['removed'] else change['mode'], slug, intakes)
        settled = kind == 'project' and not change['removed'] and any(
            project_versions_settled(raw(before), raw(change['oid'])) for before in change['parents'])
        # An intake counts as one wherever it is filed: a ticket's link finds it in any folder of the project.
        intake = _intake(root, slug, change['path'], raw(change['oid'])) if kind and final and not change['removed'] else None
        return dict(path=change['path'], kind=kind, final=final, removed=change['removed'], settled=settled, intake=intake)
    judgments = [judged(change, True) for change in _final(root, tip, head)] + [judged(change, False) for change in commits]
    scanned = [item for item in _outgoing.findings(commits, str(root), 'the planning branch')
               if not permission_record_project(item.get('path', ''))]
    return [*planning_problems(judgments), *scanned]


def _next(slug, problems):
    """Who does what: one form for the intakes that wait for their confirmation, and otherwise the owner's own merge."""
    waiting = dict.fromkeys(item['intake'] for item in problems if 'intake' in item)
    return ' '.join([*([how_to_confirm(slug, waiting) + '.'] if waiting else []),
                     'The owner merges it on GitHub, or the coordinator corrects what the problems name and proposes the rest apart'])


# The vault's own validation, on the commit and not on the checkout

def _validated(root, slug, tip, head, implementation_roots):
    intakes = _filing(root, slug, tip)
    with tempfile.TemporaryDirectory() as folder:
        exported = Path(folder).resolve() / 'tree'
        runtime.export_commit(root, head, exported)
        problems = []
        changed = [(path, planning_kind(path, '100644', slug, intakes)) for path in runtime.changed(root, tip, head)
                   if (exported / path).is_file()]
        for path, kind in changed:
            if kind in LABELS:
                _merge.gather(problems, _note, exported, slug, path, kind)
        documents = {path for path, kind in changed if kind == 'document'}
        if documents:
            _merge.gather(problems, _documents, exported, slug, documents, implementation_roots)
        return problems


def _note(root, slug, path, kind):
    """A changed note has an ID no other note has; one that delivery can use is also ready for it."""
    note = root / path
    metadata, body = read_note(note)
    identifier = filename_id(note.stem) or field(body, LABELS[kind])
    if not identifier:
        return [problem('invalid_note', f'{path} has no ID', path=path)]
    resolve(project_dir(root, slug), identifier, LABELS[kind])
    if kind != 'ticket' or metadata.get('status') not in DELIVERABLE:
        return []
    checked = ticket.validate(SimpleNamespace(root=root, slug=slug, id=identifier, resume=DELIVERABLE[metadata['status']],
                                              allow_pi=ticket_type(identifier) == 'PI'))
    return [problem(item['code'], f"{path}: {item['message']}", path=path) for item in checked['violations']]


def _documents(root, slug, documents, implementation_roots):
    checked = docs.inspect(SimpleNamespace(root=root, slug=slug, implementation_root=implementation_roots))
    return [problem(item['code'], item['message'], path=item['path']) for item in checked['violations'] if item['path'] in documents]
