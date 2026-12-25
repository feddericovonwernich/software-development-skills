"""Filing what a closed ticket leaves behind as issues of its repository, one creation at a time (ADR-052).

Before each creation the factory looks for the items in the issues created since the delivery began, and notes that a request
leaves. An answer that did not come is never a reason to send again: only the search, or the coordinator, can say so.
"""
from contextlib import contextmanager
import os
from pathlib import Path
from types import SimpleNamespace

from . import _last_look, _ledger, _permissions
from .. import runtime
from .._layout import layout
from ..core import Failure, result
from ..delivery.assignment import TICKET_ORCHESTRATOR, WORKER, owner_decides
from ..delivery.ticket import (
    check_issue, filing_digest, filing_where, fixed_binding, held_items, is_fixed, look_pin, plan_filing, require_read, search_since,
    was_sent,
)
from ..planning import FILE_ISSUES
from ._candidate import accepted_closure
from .leftover import _brief, ends, found_now, issue_at, machine, marker_of, record_end, views
from .round import locked


def _reviewed(root, closure):
    """The commit that the last review of the product judged, or None where it judged files that no commit held."""
    revision = [entry['revision'] for entry in closure['rounds'] if 'revision' in entry][-1]
    found = runtime.git(root, 'rev-parse', '--verify', '--quiet', '--end-of-options', f'{revision}^{{commit}}', check=False)
    return found.stdout.strip() or None


def _case(opened, brief, asking=None):
    """What is still to file for this delivery, with the texts, where they go and what was merged. asking: an item the owner is
    asked about, whose earlier answer does not count."""
    from .publish import delivered_merge
    look = _last_look.counting(opened, brief, _last_look.checked_rows(opened, brief))
    if look is None:
        raise Failure('leftover_not_due', 'Issues are written by the last look, and this ticket has none that counts (leftover list RECORD)')
    root, closed = Path(opened['worktree']), bool(_last_look.closed_on(opened, brief))
    repository = _permissions.issues_at(root)
    merge = delivered_merge(opened, repository) if closed and repository else dict(commit=None, changed=False, differences=[])
    merge['reviewed'] = _reviewed(root, accepted_closure(opened, brief)) if closed else None
    where, marker = filing_where(repository), marker_of(opened, brief)
    issues = plan_filing(look, found_now(opened, brief, asking=asking), where, merge, *machine(opened), marker)
    return SimpleNamespace(opened=opened, brief=brief, root=root, closed=closed, repository=repository, where=where, merge=merge,
                           marker=marker, issues=issues, digest=filing_digest(issues, where, merge))


def titles(opened, brief):
    """The titles of the issues that the permission alone would let this ticket file now."""
    if not look_pin(brief) or not _last_look.closed_on(opened, brief):
        return []
    try:
        found = _case(opened, brief)
    except Failure as exc:
        if exc.code == 'leftover_not_due':
            return []
        raise
    return [issue['title'] for issue in found.issues if issue['basis'] == 'permission' and not issue['waits']]


def answer_binding(opened, brief, entry, goes):
    """What the owner's answer about a leftover also binds, and what its form shows them."""
    if goes.startswith('https://'):
        # An item the owner decides about may be kept anywhere, also in another tracker. An issue of this host is read back.
        here = _permissions.issues_at(Path(opened['worktree']))
        if not owner_decides(entry['item']) or here and goes.lower().startswith(f"https://{here['host']}/".lower()):
            check_issue(issue_at(opened, goes), goes)
        return {}
    if is_fixed(goes):
        return fixed_binding(_case(opened, brief).merge)
    if goes != 'issue':
        return {}
    found = _case(opened, brief, entry['item']['id'])
    issue = next(issue for issue in found.issues if entry['item']['id'] in issue['items'])
    if issue['waits'] and issue['waits']['code'] != 'owner_answer_required':
        raise Failure(issue['waits']['code'], issue['waits']['message'])
    return dict(found.where or {}, text=[issue['title'], issue['body']], differences=found.merge['differences'],
                **(dict(merged=found.merge['commit']) if found.merge['changed'] else {}))


def _require_coordinator(opened):
    from .schedule import require_owner
    if (os.environ.get('SOFTWARE_FACTORY_COMPONENT') in (TICKET_ORCHESTRATOR, WORKER)
            or str(require_owner(Path(opened['planning_root']))) != opened['factory_run']):
        raise Failure('schedule_owner', "The coordinator of the ticket's factory run files its leftovers")


def _shown(found):
    record = found.opened['record']
    issues = [dict(title=issue['title'], body=issue['body'], items=issue['items'], allowed_by=issue['allowed_by'], waits=issue['waits'] and dict(
        issue['waits'], next=[f'review answer-request {record} --leftover {name} --goes {goes}' for name, goes in issue['waits']['answers'].items()]))
        for issue in found.issues]
    if found.where is None:
        following = ('There is no GitHub repository with issues: make a Tech Debt ticket of each text, and record it for each of its items '
                     f'(leftover end {record} ITEM --ticket ID)')
    elif not found.merge['commit']:
        following = 'File them once the pull request is merged. If this run ends without that merge: --read DIGEST --unmerged'
    else:
        following = f'leftover file {record} --read {found.digest}'
    return dict(repository=found.where, merge=found.merge, issues=issues, digest=found.digest, next=following)


def file(args):
    opened = layout('open', str(Path(args.record).absolute()))
    brief = _brief(opened)
    found = _case(opened, brief)
    if not found.closed:
        raise Failure('leftover_not_due', 'The ticket is not closed yet: a correction can still remove what an issue would describe')
    if args.check:
        permission = _permissions.pinned(opened, FILE_ISSUES)
        return result(dict(_shown(found), permission=permission), judgment_required=(
            'Read every text before you file it: the repository may be public, and it must hold no private detail.',))
    _require_coordinator(opened)
    require_read(args.read, found.digest)
    if found.where is None:
        raise Failure('no_issue_repository', _shown(found)['next'])
    if not found.merge['commit'] and not args.unmerged:
        raise Failure('not_merged', _shown(found)['next'])
    # What the owner allowed item by item does not wait for the permission.
    for issue in sorted(found.issues, key=lambda issue: issue['basis'] != 'owner'):
        if not issue['waits']:
            _create(found, issue, args.send_again)
    return dict(leftovers=views(opened, brief),
                waiting=[issue for issue in _shown(found)['issues'] if issue['waits']])


@contextmanager
def _authority(found, basis):
    """Hold the ticket and the owner's permissions during one creation, after asking again."""
    opened = found.opened
    slug = _permissions.project_of(opened)
    with locked(Path(opened['record']).parent), locked(Path(opened['delivery_root'])):
        if basis == 'owner':
            with _ledger.held(opened['planning_root'], slug, wait=_ledger.WAIT):
                yield
        else:
            with _permissions.fence(opened['planning_root'], slug, lambda: _permissions.pinned(opened, FILE_ISSUES)):
                yield


def _create(found, issue, send_again):
    """File one issue with at most one request, exactly as it was read, or end its items by the issue that holds them."""
    opened, root, where, names = found.opened, found.root, found.repository, issue['items']
    with _authority(found, issue['basis']):
        entries = {entry['item']['id']: entry for entry in found_now(opened, found.brief)}
        if any(entries[name]['end'] or entries[name]['goes'] != issue['goes'][name] for name in names):
            raise _stale('What is known of an item')

        def note(kind, at, which=names):
            for name in which:
                record_end(opened, entries[name], kind, at)

        def settle(issues, sent):
            """End what these issues hold, and say whether they hold anything. Items that such an issue does not hold need another
            text, which nobody has read, so it stops there. No request that left is then without an answer."""
            left, at = list(names), None
            for one in issues:
                held = [name for name in held_items(issue['sections'], one['body']) if name in left]
                if held:
                    note('issue', one['url'], held)
                    left, at = [name for name in left if name not in held], one['url']
            if at and left:
                note('unfiled', at, [name for name in left if name in sent])
                raise Failure('filing_stale', f"{at} does not hold {', '.join(left)}. Read the text of what is left (leftover file --check) "
                                              'and file it in another run of this command')
            return bool(at)

        def search():
            return runtime.issues_since(root, where, search_since(look_pin(found.brief)))
        sent = [name for name in names if was_sent(entries[name], ends(opened))]
        issues, complete = search()
        if settle(issues, sent):
            return
        for one in issues:
            if other := [name for name in names if found.marker(name) in one['body']]:
                raise Failure('leftover_issue', f"{one['url']} has the marker of {', '.join(other)} and another text, so nothing was filed. "
                                                'Look at it; the owner can name it for each (review answer-request --leftover ID --goes URL)')
        if (sent or not complete) and not send_again:
            raise _uncertain(found, names, 'an earlier request had no answer' if sent else 'GitHub lists too many issues to read them all')
        if filing_where(_permissions.issues_at(root)) != found.where:  # Asked last, since the search takes its time.
            raise _stale('The repository')
        note('request', found.where['repository'])
        try:
            made = runtime.issue_facts(root, where, runtime.create_issue(root, where, issue['title'], issue['body']))
        except Failure as exc:
            if exc.code == 'request_refused':
                note('unfiled', str(exc)[-300:])
                raise Failure('filing_refused', f'GitHub refused the issue, and nothing was filed: {exc}') from exc
            try:
                issues, _ = search()
            except Failure:
                issues = []
            if not settle(issues, names):
                raise _uncertain(found, names, str(exc)) from exc
            return
        if not settle([made], names):
            raise Failure('leftover_issue', f"{made['url']} does not hold the text that was sent for {', '.join(names)}. Look at it; the owner "
                                            'can name the issue that covers an item (review answer-request --leftover ID --goes URL)')


def _stale(what):
    return Failure('filing_stale', f'{what} changed since you read the texts: read them again (leftover file --check)')


def _uncertain(found, names, reason):
    return Failure('filing_uncertain', f"It is not known whether {', '.join(names)} was filed ({reason}). Nothing is sent again by itself. "
                                       f"Look at the newest issues of {found.where['repository']} on GitHub. If it is there, run this again later. If "
                                       'it is not, run it with --send-again')
