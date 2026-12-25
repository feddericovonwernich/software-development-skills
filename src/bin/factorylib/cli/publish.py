"""Push a ticket's branch, open its pull request and merge it, as far as the owner's permissions go (ADR-045)."""
from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
from types import SimpleNamespace

from . import _baseline, _confirmations, _merge, _outgoing, _permissions, execution
from .. import runtime
from .._layout import layout
from ..core import Failure, result
from ..delivery.assignment import FACTORY_ORCHESTRATOR
from ..delivery.ticket import (
    branch_name, brief_intake, decisions_text, in_force, matching_pull, problem, publication, pull_request_body, pull_request_title,
    read_brief, require_destination,
)
from ._candidate import candidate, differences, PlanningExemption
from ._intake_pin import pinned_text
from ._ticket_dispatches import _dispatches

CORRECT = 'Correct the branch, or resolve what the problem names, and run this command again'


# One ticket's delivery

def _case(record, *, pushing=False):
    """A pinned ticket's checkout, its dispatches and the branch and base they name. Only a push can do without a base."""
    opened = layout('open', str(Path(record).absolute()))
    if not opened['factory_run']:
        return SimpleNamespace(opened=opened, dispatches=[])
    rows = sorted(_dispatches(opened['factory_run'], opened['run'], opened['ticket']), key=lambda row: row[0])
    root, fields = Path(opened['worktree']), rows[-1][2]
    base = branch_name(str(fields['base']))
    if base is None and not pushing:
        raise Failure('publication_base', f"The dispatch's base {fields['base']} names no branch, so the owner opens and merges the "
                                          'pull request once `publish push` has pushed the branch')
    return SimpleNamespace(
        opened=opened, dispatches=rows, root=root, planning=Path(opened['planning_root']), branch=fields['branch'], base=base,
        head=runtime.revision(root, 'HEAD'),
        checked_out=runtime.git(root, 'symbolic-ref', '--quiet', '--short', 'HEAD', check=False).stdout.strip())


def _destination(case):
    where = runtime.github_repository(case.root)
    case.base = case.base or where['default']
    require_destination(case.checked_out, case.branch, case.base, where['default'])
    return where


def _permission(case, action):
    return _permissions.pinned(case.opened, action)


def _fence(case, action):
    return _permissions.fence(case.planning, _permissions.project_of(case.opened), lambda: _permission(case, action))


def _require_publisher(case):
    """The ticket's active owner publishes; its coordinator does once that owner is closed."""
    from .run import _brief_owner
    from .schedule import require_owner
    if os.environ.get('SOFTWARE_FACTORY_COMPONENT') == FACTORY_ORCHESTRATOR:
        if str(require_owner(case.planning)) != case.opened['factory_run']:
            raise Failure('schedule_owner', 'This ticket belongs to another factory run')
        execution.require_closed(case.dispatches[-1][1])
    else:
        _brief_owner(case.opened, read_brief(Path(case.opened['ticket_run']))[0])


def _uncommitted(root):
    return runtime.git(root, 'status', '--porcelain').stdout.splitlines()


# Push

def push(args):
    case = _case(args.record, pushing=True)
    permission = _permission(case, 'push')
    if not case.dispatches:
        return _standalone(args, permission)
    _destination(case)
    problems, remote, fields = [], runtime.remote_tip(case.root, case.branch), case.dispatches[-1][2]
    base = runtime.fetch_branch(case.root, case.base)
    changes = _outgoing.outgoing(case.root, case.planning, base, case.head)
    problems += _outgoing.findings(changes, str(case.root), case.branch)
    if remote and remote != case.head and runtime.git(case.root, 'merge-base', '--is-ancestor', remote, case.head,
                                                      check=False).returncode:
        problems.append(problem('not_fast_forward', f'The remote {case.branch} is at {remote[:12]}, which this checkout does not '
                                                    'contain; it is never overwritten'))
    elif _baseline.foreign_remote(case.planning, case.root, fields, remote, case.head):
        problems.append(problem('branch_exists', f'The remote already has a branch {case.branch} at {remote[:12]}, which this '
                                                 'delivery did not push. This ticket started over on a new branch; ask who made it'))
    found = publication(permission, problems, next_step=CORRECT, branch=case.branch, base=case.base, head=case.head,
                        uncommitted=_uncommitted(case.root), state='pushed' if remote == case.head else 'not_pushed')

    def note(does, *kind):
        if 'base_revision' in fields:
            does(case.planning, case.root, fields, case.head, *kind)
    if args.check:
        return result(found)
    if found['state'] == 'pushed':
        note(_baseline.note_push, 'seen')
        return result(found)
    if found['answer'] != 'allowed':
        return _merge.refusal(found)
    _require_publisher(case)
    with _fence(case, 'push'):
        note(_baseline.note_push, 'sent')
        try:
            runtime.push_commit(case.root, case.head, case.branch, new=not remote)
        except Failure:
            if runtime.remote_tip(case.root, case.branch) != case.head:  # It answers, and has not taken it.
                note(_baseline.forget_push)
            raise
    if runtime.remote_tip(case.root, case.branch) != case.head:
        raise Failure('push_unconfirmed', f'GitHub does not show {case.head[:12]} at {case.branch}; run this command again')
    note(_baseline.note_push, 'seen')
    return result(dict(found, state='pushed'))


def _standalone(args, permission):
    found = publication(permission, [])
    return result(found) if args.check else _merge.refusal(found)


# Pull request

def pull_request(args):
    case = _case(args.record)
    permission = _permission(case, 'pull-request')
    if not case.dispatches:
        return _standalone(args, permission)
    where = _destination(case)
    problems, remote = [], runtime.remote_tip(case.root, case.branch)

    def existing():
        return matching_pull(runtime.pulls_of(case.root, where, case.branch), where['name'], case.branch, case.base, head=case.head)
    pull = existing()
    decided = decisions_text(in_force(read_brief(Path(case.opened['ticket_run']))[0].get('decisions', [])))

    def listing(found):
        """An open pull request's text with the decisions in force now. Whatever else people wrote there stays."""
        return pull_request_body(_lines(found['body']), decided)
    listed = bool(pull) and pull['merged']
    if pull and not listed:
        try:
            listed = listing(pull).strip() == _lines(pull['body']).strip()
        except Failure as exc:
            problems.append(problem(exc.code, str(exc)))
    if remote != case.head:
        problems.append(problem('not_pushed', f'The remote {case.branch} is not at {case.head[:12]}; run `publish push` first'))
    found = publication(permission, problems, next_step=CORRECT, head=case.head, pull_request=_named(pull),
                        decisions_listed=listed, checks=_checks(case, where))
    if args.check or listed:
        return result(found)
    if found['answer'] != 'allowed':
        return _merge.refusal(found)
    if pull:
        _require_publisher(case)
        with _fence(case, 'pull-request'):
            # Read again: somebody may have written there, moved it or closed it while the checks were read.
            now = existing()
            if now is None or now['merged'] or (now['number'], now['head']) != (pull['number'], case.head):
                raise Failure('pull_request_conflict', f"Pull request #{pull['number']} is no longer open at {case.head[:12]}; run "
                                                       'this command again')
            runtime.edit_pull_request(case.root, where, now['number'], listing(now))
        return result(dict(found, decisions_listed=True))
    if not args.title or not args.body:
        raise Failure('usage', 'Give --title and --body to open the pull request')
    title = pull_request_title(case.opened['ticket'], args.title)
    body = args.body.read_text(encoding='utf-8')
    if not body.strip():
        raise Failure('invalid_source', 'Describe the change for whoever reads the pull request')
    _require_publisher(case)
    with _fence(case, 'pull-request'):
        runtime.open_pull_request(case.root, where, branch=case.branch, base=case.base, title=title,
                                  body=pull_request_body(body, decided))
    pull = existing()
    if pull is None:
        raise Failure('pull_request_unconfirmed', 'GitHub does not show the pull request yet; run this command again')
    return result(dict(found, pull_request=_named(pull)))


def _lines(text):
    return text.replace('\r\n', '\n')  # As GitHub's own editor leaves them.


def _named(pull):
    return pull and {key: pull[key] for key in ('number', 'url', 'state', 'merged')}


def _checks(case, where):
    checks, _ = runtime.commit_checks(case.root, where, case.head)
    return {check['name']: check['state'] for check in checks}


# Merge

def merge(args):
    if not args.target.endswith('.json'):
        from ._planning_merge import merge as merge_planning
        return merge_planning(args)
    case = _case(args.target)
    permission = _permission(case, 'merge')
    if not case.dispatches:
        return _standalone(args, permission)
    where = _destination(case)
    pull = matching_pull(runtime.pulls_of(case.root, where, case.branch), where['name'], case.branch, case.base, head=case.head)
    facts = dict(head=case.head, pull_request=_named(pull), skipped=[])
    if pull and pull['merged']:
        return result(publication(permission, [], state='merged', **facts))
    problems = _merge_problems(case, where, pull, permission, facts)
    found = publication(permission, problems, state='open' if pull else 'missing', **facts)
    if args.check:
        return result(found)
    if found['answer'] != 'allowed':
        return _merge.refusal(found)
    from .schedule import require_owner
    require_owner(case.planning)

    @contextmanager
    def fence():
        with _fence(case, 'merge') as answer:
            changed = _intake(case)
            if changed:
                raise Failure(changed[0]['code'], changed[0]['message'])
            # The base's version of an intake this branch carries was judged at that tip.
            if facts['carries_intake'] and runtime.remote_tip(case.root, case.base) != facts['base_tip']:
                raise Failure('base_moved', f'{case.base} moved on while this ran, and this branch carries its intake; run this command again')
            yield answer
    done = _merge.merge(case.root, where, pull, case.head, case.branch, case.base, permission['checks'], fence)
    return result(dict(found, **done))


def _merge_problems(case, where, pull, permission, facts):
    problems = []
    _merge.gather(problems, _accepted, case)
    accepted = not problems
    if pull is None:
        problems.append(problem('no_pull_request', f'{case.branch} has no pull request at {case.head[:12]}; run `publish pull-request`'))
    else:
        def state():
            found, facts['skipped'] = _merge.github_state(case.root, where, pull['number'], case.head, case.branch, case.base,
                                                          permission.get('checks', []))
            return found
        _merge.gather(problems, state)
    facts['base_tip'] = tip = runtime.fetch_branch(case.root, case.base)
    exempt = PlanningExemption(case.opened, case.head, tip)
    # Against the commit both share, as GitHub joins them: the base may hold the same text for now.
    start = runtime.git(case.root, 'merge-base', tip, case.head).stdout.strip()
    facts['carries_intake'] = exempt.intake in runtime.changed(case.root, start, case.head)
    _merge.gather(problems, lambda: _outgoing.findings(_outgoing.outgoing(case.root, case.planning, tip, case.head),
                                                       str(case.root), case.branch))
    if accepted:
        _merge.gather(problems, lambda: differences(case.root, candidate(case.opened), case.head, tip,
                                                    exempt=exempt)[0])
    _merge.gather(problems, _intake, case)
    _merge.gather(problems, _dependencies, case, where)
    return problems


def _accepted(case):
    """The coordinator accepted a COMPLETE handoff of this delivery in this factory run."""
    from .journal import _accepted as accepted
    data = accepted(case.planning, case.opened['ticket'])
    if data['delivery_record'] != case.opened['record']:
        return [problem('not_accepted', f"This factory run accepted another delivery of {case.opened['ticket']}, not this record")]
    if data['outcome_status'] != 'COMPLETE':
        return [problem('not_accepted', f"The accepted handoff of {case.opened['ticket']} is {data['outcome_status']}, not COMPLETE")]
    return []


def _intake(case):
    """The text the ticket was built from is the one the owner wants now."""
    pin = brief_intake(read_brief(Path(case.opened['ticket_run']))[0])
    slug = _permissions.project_of(case.opened)
    if pin and pin['state'] != 'pinned':
        return [problem('intake_pending', f"The delivery was never pinned to a confirmed text of the intake {pin['id']}")]
    if pin:
        intake = dict(id=pin['id'], text=pinned_text(case.opened, pin))
    else:
        intake, unknown = _started_from(case, slug)
        if unknown:
            return [problem('intake_unknown', unknown)]
    found = _confirmations.answer(case.planning, slug, intake)
    if found['answer'] == 'confirmed':
        return []
    if found['answer'] == 'unconfirmed' and not pin:  # From before ADR-046, and the owner was not asked here since.
        if _permissions.on_planning_base(case.planning, intake):
            return []
        return [problem('intake_not_on_base', f"The intake {intake['id']} is not on the planning base with the text this ticket started "
                                              'from; the owner first merges the pull request that carries it, which the coordinator opens '
                                              'if there is none')]
    return [problem('intake_changed', f"{found['reason']}, so the delivery does not cover what they want now")]


def _started_from(case, slug):
    """The intake version that every dispatch of an earlier release names, from Git, or why it is not known."""
    named = [row[2].get('intake') for row in case.dispatches]
    if None in named or 'sha256' not in named[0] or any(found != named[0] for found in named):
        return None, 'The dispatches do not name one intake text that the ticket was built from'
    now = _confirmations.source(case.planning, slug, case.opened['ticket'])
    if now['id'] == named[0]['id']:
        if now['sha256'] == named[0]['sha256']:
            return now, None
        for raw in runtime.versions(case.planning, now['path'].relative_to(case.planning).as_posix()):
            if hashlib.sha256(raw).hexdigest() == named[0]['sha256']:
                return _confirmations.seen(now['path'], raw), None
    return None, f"Git does not hold the text of the intake {named[0]['id']} that this ticket started from"


def _dependencies(case, where):
    """Every ticket any dispatch waits on is merged into this same base, with the content its reviews approved."""
    if any('dependencies' not in row[2] for row in case.dispatches):
        return [problem('dependencies_unknown', 'A dispatch from an earlier release does not name what this ticket waits on')]
    problems = []
    for ticket in sorted({name for row in case.dispatches for name in row[2]['dependencies']}):
        found = []
        _merge.gather(found, _dependency, case, where, ticket)
        problems += [dict(item, message=f"The dependency {ticket} is not proven merged: {item['message']}") for item in found]
    return problems


def _dependency(case, where, ticket):
    from .journal import _accepted as accepted
    prior = accepted(case.planning, ticket)
    if prior['outcome_status'] != 'COMPLETE':
        return [problem('dependency_open', f"its accepted handoff is {prior['outcome_status']}")]
    other = _case(prior['delivery_record'])
    if other.base != case.base or runtime.origin(other.root) != runtime.origin(case.root):
        return [problem('dependency_elsewhere', 'it was delivered to another repository or base')]
    pull, held = _merged(case, where, other)
    if pull is None:
        return [problem('dependency_unmerged', f'{other.branch} has no pull request merged into {case.base}')]
    return [problem('dependency_differs', f"what was merged is not what was reviewed: {held[0]['message']}")] if held else []


def _merged(case, where, other):
    """The merged pull request of another ticket's delivery, seen from this checkout, or None; and how its content differs from
    what was closed. One that does not differ goes before one that does."""
    merged = [pull for pull in runtime.pulls_of(case.root, where, other.branch) if pull['merged'] and pull['base'] == case.base
              and pull['repository'] == pull['head_repository'] == where['name']]
    reviewed, held = merged and candidate(other.opened), []
    for pull in merged:
        runtime.fetch_pull(case.root, pull['number'], pull['head'])
        held, _ = differences(case.root, reviewed, pull['head'], pull['base_sha'],
                              exempt=PlanningExemption(other.opened, pull['head'], pull['base_sha']))
        held = [item for item in held if item['code'] != 'owner_content']  # What the owner merged, they decided.
        if not held:
            return pull, []
    return (merged[-1], held) if merged else (None, [])


def delivered_merge(opened, where):
    """How a closed delivery reached its base: {commit, changed, differences}, with commit None while it is not merged."""
    case = _case(opened['record'], pushing=True)
    case.base = case.base or where['default']
    pull, held = _merged(case, where, case)
    return dict(commit=pull and pull['merge_commit'], changed=bool(held), differences=[item['message'] for item in held])


def register(parser):
    actions = parser.add_subparsers(required=True)
    for name, handler in (('push', push), ('pull-request', pull_request)):
        action = actions.add_parser(name)
        action.add_argument('record', help='the delivery.json of a pinned ticket')
        action.add_argument('--check', action='store_true', help='only say whether it is allowed now, and what it needs')
        action.set_defaults(handler=handler)
    action.add_argument('--title')
    action.add_argument('--body', type=Path, help='a Markdown file')
    action = actions.add_parser('merge')
    action.add_argument('target', metavar='RECORD|SLUG', help="a pinned ticket's delivery.json, or the project whose planning "
                                                             'branch this checkout has')
    action.add_argument('--check', action='store_true', help='only say whether it is allowed now, and what it needs')
    action.add_argument('--implementation-root', action='append', default=[], metavar='NAME=PATH',
                        help='for a planning branch: another checkout its documents refer to')
    action.set_defaults(handler=merge)
