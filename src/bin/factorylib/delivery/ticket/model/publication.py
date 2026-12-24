"""Publication: may this ticket's branch be pushed, opened as a pull request, or merged (ADR-045). Pure.

It composes the owner's permission, which Planning's Permissions answers, with facts of the delivery and of GitHub. A
problem is `{code, message}`; `next` says who resolves it. A fact that is missing is not one the owner can grant.
"""
from ....core import Failure

_SHARED = ('main', 'master')
MERGEABLE = ('clean', 'has_hooks')
_UNFINISHED = ('queued', 'in_progress', 'pending', 'waiting', 'requested', 'expected')
_WAITS = {'unfinished'}
WAIT = 'Run this command again when GitHub has finished'
OWNER_MERGES = 'The owner merges it on GitHub, or asks for a corrective ticket that starts from this commit'


def problem(code, message, **details):
    return dict(code=code, message=message, **details)


# The destination

def branch_name(ref):
    """The branch a dispatch's base names, without its remote; None when it names a commit and no branch."""
    ref = ref.removeprefix(next((one for one in ('refs/heads/', 'refs/remotes/origin/', 'origin/') if ref.startswith(one)), ''))
    hexadecimal = len(ref) >= 7 and all(char in '0123456789abcdef' for char in ref)
    return None if hexadecimal or ref in ('HEAD', '@') or ref.startswith('refs/') else ref


def require_destination(checked_out, branch, base, default):
    """Refuse a push that is not the dispatch's own branch, or whose branch is one that others share."""
    if checked_out != branch:
        raise Failure('publication_branch', f'The delivery checkout is on {checked_out or "no branch"}, not on the dispatched {branch}')
    if branch in (base, default, *_SHARED):
        raise Failure('publication_branch', f'{branch} is a shared branch; a ticket is published from its own')


def _elsewhere(pull, repository, branch, base):
    """What of a pull request is not this branch, in this repository, into this base; None when it is exactly that one."""
    for name, expected in (('repository', repository), ('head_repository', repository), ('branch', branch), ('base', base)):
        if pull[name] != expected:
            return f"Pull request #{pull['number']} has {name.replace('_', ' ')} {pull[name]}, not {expected}"
    return None


def matching_pull(pulls, repository, branch, base, *, head=None):
    """This branch's pull request: the open one, or else a merged one at head. Refuses one that differs in anything.

    A branch that is used again has older merged pull requests; only one with this exact head is this delivery's.
    """
    opened = [pull for pull in pulls if pull['state'] == 'open']
    merged = [pull for pull in pulls if pull['merged'] and pull['head'] == head]
    if len(opened) > 1:
        raise Failure('pull_request_conflict', f'{branch} has several open pull requests; the owner closes all but one')
    found = (opened or merged or [None])[0]
    if found is None:
        return None
    differs = _elsewhere(found, repository, branch, base)
    if differs:
        raise Failure('pull_request_conflict', f'{differs}; the owner corrects or closes it')
    return found


def pull_request_title(ticket, title):
    """The title of a ticket's pull request, which starts with its ID."""
    title = ' '.join(title.split())
    if not title:
        raise Failure('invalid_title', 'Give the pull request a title')
    return title if title.startswith(ticket) else f'{ticket}: {title}'


_DECIDED, _DECIDED_END = '<!-- factory: decisions -->', '<!-- /factory: decisions -->'


def pull_request_body(body, decided):
    """A pull request's text with the current list of delegated decisions in its own place; the rest stays as it is."""
    if (body.count(_DECIDED), body.count(_DECIDED_END)) not in ((0, 0), (1, 1)) or body.find(_DECIDED) > body.find(_DECIDED_END):
        # Where the list ends is not certain, and what follows may be somebody's text.
        raise Failure('pull_request_text', f'The text needs {_DECIDED} once and then {_DECIDED_END} once around the list of decisions, '
                                           'or neither; correct it on GitHub')
    before, found, rest = body.partition(_DECIDED)
    listed, _, after = rest.partition(_DECIDED_END)
    if not decided and not found:
        return body.rstrip() + '\n'
    if found and decided and listed.strip() == decided.strip():
        return body
    block = f'{_DECIDED}\n{decided.strip()}\n{_DECIDED_END}' if decided else ''
    return '\n\n'.join(part for part in (before.strip(), block, after.strip()) if part) + '\n'


# The state of a commit on GitHub

def _unsuccessful(what, state):
    return problem('unfinished' if state in _UNFINISHED else 'check_not_green', f'{what} is {state}')


def check_problems(required, checks, runs):
    """Why a commit's checks do not allow a merge: (problems, names skipped by their own workflow).

    checks are the latest results on the commit, each `{name: SOURCE/NAME, state}`; runs its workflow runs,
    `{name, status, conclusion}`. Each required check must be there and succeed, every time it ran.
    """
    problems, skipped = [], []
    if not required:
        problems.append(problem('checks_unapproved', 'The owner has approved no check for a merge'))
    for name in required:
        states = [check['state'] for check in checks if check['name'] == name]
        if not states:
            problems.append(problem('check_missing', f'The approved check {name} has no result on this commit'))
        problems += [_unsuccessful(f'The approved check {name}', state) for state in states if state != 'success']
    for check in checks:
        if check['name'] in required or check['state'] == 'success':
            continue
        if check['state'] == 'skipped':
            skipped.append(check['name'])
        else:
            problems.append(_unsuccessful(f"The check {check['name']}", check['state']))
    for run in runs:
        if run['status'] != 'completed':
            problems.append(problem('unfinished', f"The workflow {run['name']} is {run['status']}"))
        elif run['conclusion'] not in ('success', 'skipped'):
            problems.append(problem('check_not_green', f"The workflow {run['name']} ended as {run['conclusion']}"))
    return problems, sorted(set(skipped))


def pull_problems(pull, head, repository, branch, base):
    """Why GitHub's own state of a pull request does not allow a merge. It can have changed since it was found."""
    differs = _elsewhere(pull, repository, branch, base)
    found = [problem('destination_differs', differs)] if differs else []
    if pull['head'] != head:
        found.append(problem('head_differs', f"Pull request #{pull['number']} is at {pull['head'][:12]}, not at the checkout's {head[:12]}"))
    if pull['draft']:
        found.append(problem('draft', f"Pull request #{pull['number']} is a draft"))
    if pull['changes_requested']:
        found.append(problem('changes_requested', f"{', '.join(pull['changes_requested'])} asked for changes on GitHub"))
    if pull['mergeable'] == 'unknown':
        found.append(problem('unfinished', 'GitHub is still working out whether the pull request can be merged'))
    elif pull['mergeable'] not in MERGEABLE:
        found.append(problem('not_mergeable', f"GitHub reports the pull request as {pull['mergeable']}"))
    return found


# The reviewed change

def publication_overlay(decisions):
    """The one state each path has in the approved snapshots over the candidate's commit; Failure when two disagree."""
    states = {}
    for label, approved in decisions:
        for path, state in approved.items():
            if path in states and states[path] != state:
                raise Failure('candidate_ambiguous', f'The approved decisions give {path} two states ({label})')
            states[path] = state
    return states


def content_problems(*, expected, reviewed, actual, base, before, exempt):
    """How the content of a pull request's head differs from the reviewed candidate, in both directions.

    expected and actual map a path to its state, `(mode, digest)` or None, in the candidate and in the head; base to its states
    on the branch it merges into, now and where the head left it. reviewed are the paths the reviewed change touches: they
    must hold what was reviewed, over a start the base has too. before is their state at the baseline: what commits below it
    changed, no reviewer was shown as a change. Any other path must be as on the base. exempt(path) is whether a difference is authorized
    otherwise.
    """
    found = []
    for path in sorted(expected):
        if exempt(path) or path not in reviewed and actual[path] in base[path]:
            continue
        if path in reviewed and actual[path] == expected[path]:
            if before[path] not in base[path] and actual[path] not in base[path]:
                found.append(problem('not_reviewed', f'The head changes {path} below the reviewed baseline too', path=path))
            continue
        kind = ('misses the reviewed' if actual[path] is None else 'adds the unreviewed' if expected[path] is None
                else 'differs from the reviewed' if path in reviewed else 'changes without review')
        found.append(problem('not_reviewed', f'The head {kind} {path}', path=path))
    return found


def note_authorized(note, started, closed):
    """Whether a ticket's note is the one its delivery started with or the one its closure left.

    note and started are (metadata, body); a start changes only the status. closed is the closure's note, or None.
    """
    if closed is not None and note == closed:
        return True
    if started is None:
        return False
    (fields, body), (original, text) = note, started
    return (body == text and fields.get('status') in ('Ready', 'In Progress')
            and {**fields, 'status': None} == {**original, 'status': None})


# The answer

def publication(permission, problems, *, next_step=OWNER_MERGES, **facts):
    """The one answer: the owner's permission, unchanged, with the facts that hold the action."""
    facts['permission'] = permission['answer']
    if permission['answer'] != 'allowed':
        return dict(action=permission['action'], answer=permission['answer'], reason=permission['reason'],
                    next=permission['next'], problems=problems, **facts)
    answer = 'ask' if problems else 'allowed'
    if problems and all(item['code'] in _WAITS for item in problems):
        next_step = WAIT
    return dict(action=permission['action'], answer=answer, reason='; '.join(item['message'] for item in problems) or permission['reason'],
                next=next_step if problems else '', problems=problems, **facts)
