"""Where a first delivery starts: on a branch without somebody else's commits, from a commit chosen once (ADR-047)."""
import hashlib
import json
import os

from . import _durable
from .. import runtime
from ..core import Failure
from ..delivery.ticket import base_problem, branch_name, names_restart, read_ticket_dispatch


def _commit(repository, name):
    return runtime.git(repository, 'rev-parse', '--verify', '--quiet', '--end-of-options', f'{name}^{{commit}}',
                       check=False).stdout.strip() or None


def _branch(repository, reference):
    """The commit of a branch by its full name, or None. Unlike a revision, a name such as `refs/heads/main~1` is no branch."""
    return runtime.git(repository, 'show-ref', '--verify', '--hash', reference, check=False).stdout.strip() or None


def _named(repository, branch):
    """The local branch and the remote-tracking ones of this name."""
    listed = runtime.git(repository, 'for-each-ref', '--format=%(refname)', f'refs/heads/{branch}', f'refs/remotes/*/{branch}').stdout
    return listed.split()


def _shared(repository, base):
    """The base branch as origin, where the delivery is published, had it when last seen, or None."""
    name = branch_name(str(base))
    return f'refs/remotes/origin/{name}' if name and _branch(repository, f'refs/remotes/origin/{name}') else None


def _only(repository, tip, shared):
    """The commits that a tip has and the shared base lacks; None when either is not here."""
    if not shared or not _commit(repository, tip):
        return None
    return set(runtime.git(repository, 'rev-list', tip, f'^{shared}').stdout.split())


def _contains(repository, commit, earlier):
    return runtime.git(repository, 'merge-base', '--is-ancestor', earlier, commit, check=False).returncode == 0


def require_new_branch(repository, branch):
    """Refuse a branch that exists here or did in the remote when last seen: a restarted ticket brings no earlier commits."""
    found = _named(repository, branch)
    if found:
        raise Failure('branch_exists', f"A ticket that starts over needs a new branch, and {', '.join(found)} exists; choose another name")


def require_unused_branch(repository, branch, base):
    """Refuse a first attempt on an existing branch that holds commits its base does not."""
    if not _branch(repository, f'refs/heads/{branch}'):
        return
    starts = _tips(repository, base)
    if not starts and branch_name(str(base)) in (None, str(base)):  # Otherwise it says which branch it means, and that one is not here.
        starts = [start for start in [_commit(repository, base)] if start]
    if not starts:
        raise Failure('dispatch_identity', f'The branch {branch} exists, and its base {base} is not here to compare them; fetch it first')
    extra = runtime.git(repository, 'rev-list', '--count', f'refs/heads/{branch}', f'^{starts[0]}').stdout.strip()
    if extra != '0':
        raise Failure('branch_exists', f'The branch {branch} holds {extra} commits that its base {base} does not; choose another name')


def _tips(repository, base):
    """The commits of the branch that a base names: the one here and origin's when last seen, or only the one it says.

    They are read by their full names, because Git takes a tag of the same name before a branch.
    """
    name = branch_name(str(base))
    if not name:
        return []
    names = [f'refs/heads/{name}', _shared(repository, base)]
    if name != str(base):
        names = names[:1] if str(base).startswith('refs/heads/') else names[1:]
    return [tip for tip in (_branch(repository, one) for one in names if one) if tip]


def chosen_base(repository, base, revision):
    """The full commit a restarted ticket starts from: the one given, which must belong to its base, or that of the base now."""
    tips = _tips(repository, base)
    if not tips:
        raise Failure('dispatch_identity', f'--base must name the branch that this ticket goes into, and {base} is none that is here')
    if revision is None:
        return tips[0]
    chosen = _commit(repository, revision)
    if chosen != revision or not any(_contains(repository, tip, chosen) for tip in tips):
        raise Failure('dispatch_identity', f'--base-revision must be the full ID of a commit of {base}')
    return chosen


def judge_base(repository, base, revision, old):
    """Refuse to start from the earlier delivery's last commit; return what a person has to judge about the rest.

    The base cannot vouch for itself: one that is a branch of the old delivery, or a copy of it, is compared with the
    remote's default branch. If origin has it with that commit, only a person knows whether it is a branch that others share.
    """
    shared, default = _shared(repository, base), _commit(repository, 'refs/remotes/origin/HEAD')
    seen = runtime.git(repository, 'for-each-ref', '--count=1', 'refs/remotes/origin').stdout.strip()
    refusal, doubts = base_problem([(name, tip, _only(repository, tip, shared)) for name, tip in old],
                                   _only(repository, revision, shared))
    for name, tip in old:
        if refusal or not _commit(repository, tip) or not _contains(repository, revision, tip) or default and not _only(repository, tip, default):
            continue
        if seen and not shared and name == branch_name(str(base)):
            refusal = f'{base} is a branch of the earlier delivery, and origin has no such branch'
        elif shared:
            doubts.append(f'{base} holds {tip[:12]}, the last commit of the earlier delivery on {name}, and '
                          + ("origin's default branch lacks it" if default else "origin's default branch is not known here"))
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
    old = [tuple(item) for item in restarted['old']] if restarted else []
    if recovery and recovery['source']['branch']:
        old.append((recovery['source']['branch'].removeprefix('refs/heads/'), recovery['source']['head']))
    revision = chosen_base(fields['repository'], args.base, args.base_revision or recorded)
    require_new_branch(fields['repository'], args.branch)
    doubts = judge_base(fields['repository'], args.base, revision, old)
    return dict(base_revision=revision, **({'restart': restart} if restart else {})), doubts


# Whose a remote branch is

def _pushes(planning, root, fields):
    """Where the pushes of one delivery are noted. A later one can have the same folder and branch, and is another delivery."""
    delivery = [str(root), *(str(fields.get(name)) for name in ('ticket', 'branch', 'base_revision', 'restart', 'recovery'))]
    return _durable.store(planning) / 'pushes', hashlib.sha256('\0'.join(delivery).encode()).hexdigest()[:32]


def foreign_remote(planning, root, fields, remote, head):
    """Whether the remote branch of a delivery that started over is somebody else's.

    It is this delivery's when it is exactly where the delivery is, or where a push of it whose answer was lost would have put
    it, or when it has a commit that the remote was seen to have from this delivery. That the commits are ours says nothing.
    """
    if 'base_revision' not in fields or not remote or remote == head:
        return False
    folder, key = _pushes(planning, root, fields)
    if os.path.lexists(folder / f'{key}-{remote}.sent'):
        return False
    seen = [path.name[len(key) + 1:-len('.seen')] for path in sorted(folder.glob(f'{key}-*.seen'))]
    return not any(_contains(root, remote, commit) for commit in seen)


def note_push(planning, root, fields, commit, kind):
    """Note a push before it is made (`sent`), and once the remote shows it (`seen`)."""
    folder, key = _pushes(planning, root, fields)
    path = folder / f'{key}-{commit}.{kind}'
    _durable._private(folder, True)
    if not os.path.lexists(path):
        _durable._publish(path, (json.dumps(dict(checkout=str(root), ticket=fields['ticket'], branch=fields['branch'], commit=commit)) + '\n').encode())


def forget_push(planning, root, fields, commit):
    """Take back the note of a push that the remote is known not to have taken."""
    folder, key = _pushes(planning, root, fields)
    (folder / f'{key}-{commit}.sent').unlink(missing_ok=True)
