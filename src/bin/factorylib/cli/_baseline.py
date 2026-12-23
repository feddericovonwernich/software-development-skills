"""Where a first delivery starts: on a branch without somebody else's commits, from a commit chosen once (ADR-047)."""
import os

from .. import runtime
from ..core import Failure
from ..delivery.ticket import base_problem, branch_name, names_restart, read_ticket_dispatch


def _commit(repository, name):
    return runtime.git(repository, 'rev-parse', '--verify', '--quiet', '--end-of-options', f'{name}^{{commit}}',
                       check=False).stdout.strip() or None


def _named(repository, branch):
    """The local branch and the remote-tracking ones of this name."""
    listed = runtime.git(repository, 'for-each-ref', '--format=%(refname)', f'refs/heads/{branch}', f'refs/remotes/*/{branch}').stdout
    return listed.split()


def _shared(repository, base):
    """The base branch as its remote had it when last seen, or None."""
    name = branch_name(str(base))
    found = [ref for ref in _named(repository, name) if ref.startswith('refs/remotes/') and ref.split('/', 3)[3] == name] if name else []
    return f'refs/remotes/origin/{name}' if f'refs/remotes/origin/{name}' in found else found[0] if len(found) == 1 else None


def _only(repository, tip, shared):
    """The commits that a tip has and the shared base lacks; None when either is not here."""
    if not shared or not _commit(repository, tip):
        return None
    return set(runtime.git(repository, 'rev-list', tip, f'^{shared}').stdout.split())


def require_new_branch(repository, branch):
    """Refuse a branch that exists here or did in the remote when last seen: a restarted ticket brings no earlier commits."""
    found = _named(repository, branch)
    if found:
        raise Failure('branch_exists', f"A ticket that starts over needs a new branch, and {', '.join(found)} exists; choose another name")


def require_unused_branch(repository, branch, base):
    """Refuse a first attempt on an existing branch that holds commits its base does not."""
    if not _commit(repository, f'refs/heads/{branch}') or not _commit(repository, base):
        return
    extra = runtime.git(repository, 'rev-list', '--count', f'refs/heads/{branch}', f'^{_commit(repository, base)}').stdout.strip()
    if extra != '0':
        raise Failure('branch_exists', f'The branch {branch} holds {extra} commits that its base {base} does not; choose another name')


def chosen_base(repository, base, revision):
    """The full commit a restarted ticket starts from: the one given, which must belong to its base, or that of the base now."""
    tips = [tip for tip in (_commit(repository, base), _commit(repository, _shared(repository, base) or '')) if tip]
    if not tips:
        raise Failure('dispatch_identity', f'The base {base} is not here; fetch it first')
    if revision is None:
        return tips[0]
    chosen = _commit(repository, revision)
    if chosen != revision or not any(
            runtime.git(repository, 'merge-base', '--is-ancestor', chosen, tip, check=False).returncode == 0 for tip in tips):
        raise Failure('dispatch_identity', f'--base-revision must be the full ID of a commit of {base}')
    return chosen


def judge_base(repository, base, revision, old):
    """Refuse to start from the earlier delivery's last commit; return what a person has to judge about the rest."""
    shared = _shared(repository, base)
    refusal, doubts = base_problem([(name, tip, _only(repository, tip, shared)) for name, tip in old],
                                   _only(repository, revision, shared))
    if refusal:
        raise Failure('abandoned_base', f'The base {revision[:12]} cannot start this ticket over: {refusal}. Choose a commit without it, '
                                          f'or push {base} first if it rightly holds that work')
    return [f'{doubt}. Confirm that the new delivery may start from {revision[:12]}' for doubt in doubts]


def first_attempt(args, fields, dispatch, recovery, restarted):
    """What a first dispatch adds about its start, and what a person has to judge about it.

    A ticket that starts over, or is recovered, gets a new branch and a chosen commit; any other only a branch without
    commits of somebody else.
    """
    restart = names_restart(restarted, fields['run'], str(args.root))
    published = os.path.lexists(dispatch)
    if not recovery and not restart:
        if args.base_revision:
            raise Failure('dispatch_identity', '--base-revision is for a ticket that starts over; name a branch in --base')
        if not published:
            require_unused_branch(fields['repository'], args.branch, args.base)
        return {}, []
    recorded = read_ticket_dispatch(dispatch)[0].get('base_revision') if published else None
    if published and not restart and not recorded:
        return {}, []  # An earlier release prepared it.
    revision = chosen_base(fields['repository'], args.base, args.base_revision or recorded)
    old = [tuple(item) for item in restarted['old']] if restarted else []
    if recovery and recovery['source']['branch']:
        old.append((recovery['source']['branch'].removeprefix('refs/heads/'), recovery['source']['head']))
    require_new_branch(fields['repository'], args.branch)
    doubts = judge_base(fields['repository'], args.base, revision, old)
    return dict(base_revision=revision, **({'restart': restart} if restart else {})), doubts


def foreign_remote(root, remote, head, base, revision):
    """Whether the remote branch of a delivery that started over holds no commit of this delivery: somebody else made it."""
    if not revision or not remote or remote == head:
        return False
    return remote not in runtime.git(root, 'rev-list', head, f'^{revision}', f'^{base}').stdout.split()
