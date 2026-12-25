"""Permissions: what a project's owner allows its factory to do without asking (ADR-045). Pure.

The ledger's events decide, with their parameters; the project's versioned record can only narrow them.
Every consumer asks `answer` through `factory permission check` and composes it unchanged.
"""
from ...core import Failure
from .delegation import answerer, given_by, personal

FILE_ISSUES = 'file-issues'
# What the owner can allow, each with what it lets the factory do.
PERMISSIONS = {
    'decide': 'take a decision inside a ticket itself, with an ADR that the reviewers judge',
    'model-logins': "use the factory's own model logins in a product test",
    'commit': 'commit reviewed work on its own branches',
    'push': 'push its own branches',
    'pull-request': 'open pull requests from its own branches',
    'merge': 'merge the pull request of a ticket whose reviews are approved, and one with only planning content, which nobody '
             'else reviews, once the checks below are green',
    'next-ticket': 'start the next eligible ticket',
    FILE_ISSUES: 'file what the reviews of a closed ticket left open as issues in the repository named below, except what you '
                 'decide about yourself: unproven or serious problems, private data, security and lost data. Nothing else there',
}
# What stays the owner's whatever any record says.
OWNER_ONLY = {
    'new-credentials': 'new accounts, keys or tokens',
    'new-live-service': 'a live or external service that is not approved yet',
    'unrecoverable-deletion': 'deleting what cannot be recovered',
    'weaken-gate': 'weakening a guard, a review or a gate',
    'bypass-protection': 'an administrator bypass or a change to branch protection',
}
RECORD_ENTITY = 'standing-permissions'
FIELD = 'standing_permissions'
APPROVE = 'Approve these permissions'
KINDS = ('grant', 'withdrawal', 'declined')


def permission_names(values):
    """The named permissions in their one order, refusing an unknown name, a repeated one and what stays the owner's."""
    for value in values:
        if value in OWNER_ONLY:
            raise Failure('owner_only', f"{value} is always the owner's ({OWNER_ONLY[value]}); no permission can hold it")
        if value not in PERMISSIONS:
            raise Failure('unknown_permission', f"Unknown permission {value!r}; use {', '.join(PERMISSIONS)}")
    if len(set(values)) != len(values) or not values:
        raise Failure('invalid_permissions', 'Name each permission once, and at least one')
    return [name for name in PERMISSIONS if name in values]


def merge_checks(names, checks):
    """The checks a merge needs, each SOURCE/NAME as `publish` reports it. merge cannot be granted without one."""
    checks = sorted(checks)
    if len(set(checks)) != len(checks) or any(
            not all(part.strip() for part in check.partition('/')[::2]) or '\n' in check for check in checks):
        raise Failure('invalid_check', 'Name each check once, as SOURCE/NAME: its workflow, app:SLUG or status:, then its name')
    if 'merge' in names and not checks:
        raise Failure('merge_without_checks', 'merge needs at least one --check SOURCE/NAME that must be green; a project '
                                              'without CI keeps asking its owner for each merge')
    if checks and 'merge' not in names:
        raise Failure('invalid_check', 'Checks belong to the merge permission; grant merge with them')
    return checks


def issue_repository(names, where):
    """The repository a grant of file-issues holds for, as the owner sees it: its host and name, and whether it is public."""
    if FILE_ISSUES not in names:
        return None
    if where is None:
        raise Failure('no_issue_repository', 'The origin of the checkout names no GitHub repository with issues, so there is nothing to '
                                             'allow: leftovers become Tech Debt tickets')
    return where


# The ledger

def check_permission_event(event, sequence):
    """Refuse an event that is not the next complete one of its ledger."""
    try:
        valid = event['schema'] == 1 and event['sequence'] == sequence and event['kind'] in KINDS
        if valid and event['kind'] != 'declined':
            tickets, names = event['tickets'], event['permissions']
            valid = (names == permission_names(names) and isinstance(tickets, list)
                     and all(isinstance(ticket, str) and ticket for ticket in tickets))
        if valid and event['kind'] == 'grant':
            valid = (merge_checks(names, event['checks']) == event['checks'] and event['request'] and event['approval']
                     and (not tickets or event['run']))
            where = event.get('repository')
            valid = valid and (where is None if FILE_ISSUES not in names else
                               isinstance(where['repository'], str) and isinstance(where['public'], bool))
    except (Failure, KeyError, TypeError, AttributeError):
        valid = False
    if not valid:
        raise Failure('invalid_permissions', 'The permission ledger is damaged; no permission is in force until it is reconciled')
    return event


def permission_state(events):
    """What the events of a ledger leave in force: the project's set, its checks and approval, and each ticket's own."""
    state = dict(project=dict(permissions=[], checks=[], approval=None), tickets={}, declined=False, sequence=0)
    for event in events:
        state = _after(state, event)
    return state


def _filing(names, event):
    return dict(repository=event.get('repository')) if FILE_ISSUES in names else {}


def _ordered(names):
    return [name for name in PERMISSIONS if name in names]


def _after(state, event):
    """The state one more event leaves. The form shows the owner this same result before the event exists."""
    state = dict(state, sequence=state['sequence'] + 1)
    if event['kind'] == 'declined':
        return dict(state, declined=True)
    names, own, granted = event['permissions'], event['tickets'], event['kind'] == 'grant'
    tickets = {ticket: dict(grants=dict(row['grants']), limits=row['limits']) for ticket, row in state['tickets'].items()}
    project = state['project']
    if not own:
        if granted:
            project = dict(permissions=names, checks=event['checks'], approval=event['request'], **_filing(names, event))
            state['declined'] = False
            ended = [name for name in PERMISSIONS if name not in names]
        else:
            project = dict(project, permissions=[name for name in project['permissions'] if name not in names])
            ended = names
        for row in tickets.values():
            row['grants'] = {name: grant for name, grant in row['grants'].items() if name not in ended}
    for ticket in own:
        row = tickets.setdefault(ticket, dict(grants={}, limits=[]))
        if granted:
            row['grants'].update({name: dict(run=event['run'], checks=event['checks'] if name == 'merge' else [],
                                             intake=event.get('intakes', {}).get(ticket), **_filing([name], event), **given_by(event.get('approval'))) for name in names})
            row['limits'] = _ordered(set(row['limits']) - set(names))
        else:
            row['grants'] = {name: grant for name, grant in row['grants'].items() if name not in names}
            row['limits'] = _ordered({*row['limits'], *names})
    return dict(state, project=project, tickets=tickets)


# The project's record

def record_fields(permissions, checks, approval):
    return dict(entity=RECORD_ENTITY, version=1, approval=approval, permissions=permissions, checks=checks)


def record_body(permissions, checks):
    lines = ['# What the owner allows this factory without asking', '',
             'The owner approved these permissions through the factory. Change them with a new form, or take one back with',
             '`factory permission withdraw`. A name removed here by hand stops counting; one added here counts for nothing.', '']
    lines += [f'- `{name}`: {PERMISSIONS[name]}.' for name in permissions] or ['- Nothing: the factory asks each time.']
    if checks:
        lines += ['', 'A merge needs these checks green:', '', *(f'- `{check}`' for check in checks)]
    lines += ['', "Always the owner's:", '', *(f'- `{name}`: {text}.' for name, text in OWNER_ONLY.items())]
    return '\n'.join(lines) + '\n'


def record_view(fields):
    """The approval, permissions and checks a record's frontmatter states, or None when it is not such a record."""
    if not isinstance(fields, dict) or set(fields) != {'entity', 'version', 'approval', 'permissions', 'checks'}:
        return None
    names, checks = fields['permissions'], fields['checks']
    if (fields['entity'] != RECORD_ENTITY or fields['version'] != 1 or not isinstance(fields['approval'], str)
            or not all(isinstance(value, list) and all(isinstance(item, str) for item in value) for value in (names, checks))
            or any(name not in PERMISSIONS for name in names)):
        return None
    return dict(approval=fields['approval'], permissions=names, checks=checks)


def narrowed_record(view, published):
    """Whether a record's view is a published one, or one with only names removed from it."""
    return view is not None and any(
        row is not None and view['approval'] == row['approval'] and view['checks'] == row['checks']
        and set(view['permissions']) <= set(row['permissions']) for row in published)


def kept_permissions(state, view):
    """The project permissions a rewritten record names: those in force, without any the owner removed by hand."""
    project = state['project']
    if view is None or view['approval'] != project['approval']:
        return project['permissions']
    return [name for name in project['permissions'] if name in view['permissions']]


def record_write(current, wanted, expected, *, tracked, held):
    """Whether to write the record a ledger event leaves: 'present' or 'write'; refuses to write over an edit.

    current is the text in this checkout, or None. expected holds what the event may replace: the texts the factory left
    before and the one the owner's form named, None when that was no file. tracked is whether this branch ever had the
    file, and held whether it already had the wanted text, so that a revert is not taken for an interrupted write.
    """
    if current == wanted:
        return 'present'
    if held or current not in expected and (current is not None or tracked):
        raise Failure('record_edited', 'standing-permissions.md was changed or removed outside the factory, so it is not '
                                       'written over. Make that edit last with `factory permission withdraw`, or have the '
                                       'owner approve a new form')
    return 'write'


# Requests and their form

def grant_event(request, sequence, key, approval):
    return dict(schema=1, sequence=sequence, kind='grant', tickets=request['tickets'], run=request['run'],
                permissions=request['permissions'], checks=request['checks'], intakes=request['intakes'], request=key, approval=approval,
                **_filing(request['permissions'], request), before=request['before'], record=request['record'])


def withdrawal_event(sequence, tickets, names, reason, before, record):
    if not reason.strip():
        raise Failure('invalid_reason', 'Say why the permission is withdrawn')
    return dict(schema=1, sequence=sequence, kind='withdrawal', tickets=tickets, permissions=names,
                reason=reason.strip(), before=before, record=record)


def applied_grant(events, key):
    """The event an earlier apply of this request left, or None."""
    return next((event for event in events if event.get('request') == key), None)


def require_fresh_request(request, observed):
    """Refuse a request whose ledger, record, branch or coordinator changed since the owner saw its form."""
    changed = [key for key, value in observed.items() if request.get(key) != value]
    if changed:
        raise Failure('permission_stale', f"The {', '.join(changed)} changed since this form was made; request a new one")


def form_facts(state, request):
    """What the owner reads before approving: what `permission_answer` will say after the grant, as (heading, lines) pairs.

    request['views'] is how the project's record stood, committed and on disk, for a grant to tickets; a grant to the project
    writes that record itself. request['launch'] are the tickets that an earlier grant lets start from their intake as it is now.
    """
    tickets, names = request['tickets'], request['permissions']
    after = _after(state, dict(request, kind='grant', request=''))
    views = request.get('views') or (None, None) if tickets else [dict(approval='', permissions=names, checks=request['checks'])] * 2
    facts = []
    for ticket in tickets or [None]:
        row = after['tickets'].get(ticket, dict(grants={}, limits=[]))
        allowed = [name for name in PERMISSIONS
                   if permission_answer(name, after, *views, ticket=ticket, run=request['run'])['answer'] == 'allowed'
                   and (name != 'next-ticket' or not ticket or name in names or ticket in request.get('launch', ()))]
        lines = [f'Without asking: {name} ({PERMISSIONS[name]})' for name in allowed]
        asked = [name for name in PERMISSIONS if name not in allowed]
        if asked:
            lines.append(f"It keeps asking you for: {', '.join(asked)}")
        if 'merge' in allowed:
            lines.append('A merge needs these checks green: ' + ', '.join(required_checks(after, ticket, run=request['run'])))
            lines.append('Any other check must be green too, or skipped by its own workflow. A check that is only a '
                         "commit status can be set by any login that writes to the repository, this factory's included")
        if FILE_ISSUES in names:
            where = request['repository']
            lines.append(f"The issues go to {where['repository']}, which is {'public' if where['public'] else 'private'} now. It asks again "
                         'for another repository, or when this one has become public')
            lines += [f'Issue to file: {title}' for title in request.get('titles', ())]
        if ticket and 'next-ticket' in names:
            seen = request['intakes'][ticket]
            lines.append(f"It starts from the intake {seen['id']} ({seen['title']}), once you have confirmed its text")
        if ticket:
            before = state['tickets'].get(ticket, dict(grants={}, limits=[]))
            lifted = [name for name in before['limits'] if name not in row['limits']]
            if lifted:
                lines.append(f"Limits you had set on this ticket that end: {', '.join(lifted)}")
            if row['limits']:
                lines.append(f"Limits you had set on this ticket that stay: {', '.join(row['limits'])}")
        facts.append((f'Ticket {ticket}, in this factory run' if ticket else 'The whole project', lines))
    if not tickets:
        ended = sorted(f'{ticket} ({name})' for ticket, row in state['tickets'].items() for name in row['grants']
                       if name not in names)
        if ended:
            facts.append(('Permissions of single tickets that end', [', '.join(ended)]))
    return facts


# The one answer

def required_checks(state, ticket, *, run):
    """The checks a merge of this ticket needs: those of the project's grant and of the ticket's own together."""
    grant = state['tickets'].get(ticket, dict(grants={}))['grants'].get('merge')
    own = grant['checks'] if grant and run == grant['run'] else []
    shared = state['project']['checks'] if 'merge' in state['project']['permissions'] else []
    return sorted({*shared, *own})


def record_standing(state, committed, current):
    """How the project's record stands against its ledger, and what to do when it does not carry it."""
    approval = state['project']['approval']
    if approval is None:
        if state['declined']:
            return 'declined', 'The owner declined the standing permissions; ask each time'
        if committed or current:
            return 'unconfirmed', 'This clone has the record but not the approval: the owner confirms the set with one form'
        return 'unrecorded', 'Offer the owner the form of `factory permission request`'
    if any(view is None or view['approval'] != approval for view in (committed, current)):
        return 'outdated', ('This checkout does not carry the approved record: run `factory permission record` on its '
                            'dedicated planning branch')
    return 'recorded', ''


def permission_answer(action, state, committed, current, *, ticket=None, run=None):
    """Whether the factory may take this action now: allowed, ask, or always the owner's; with the scope and reason."""
    if action in OWNER_ONLY:
        return dict(action=action, answer='owner', scope=None, reason=f"Always the owner's: {OWNER_ONLY[action]}",
                    next='Stop and ask the owner; no permission can cover it')
    if action not in PERMISSIONS:
        raise Failure('unknown_permission', f"Unknown action {action!r}; use {', '.join([*PERMISSIONS, *OWNER_ONLY])}")

    def report(verdict, scope, reason, following=''):
        found = dict(action=action, answer=verdict, scope=scope, reason=reason, next=following)
        if action == 'merge':
            found['checks'] = required_checks(state, ticket, run=run)
        return found
    ask = (f"The coordinator asks the owner with `factory permission request`{' for this ticket' if ticket else ''}; "
           'a ticket owner asks the coordinator with `question create`')
    row = state['tickets'].get(ticket, dict(grants={}, limits=[]))
    if action in row['limits']:
        return report('ask', 'ticket', f'This is a limit for {ticket}', ask)
    grant = row['grants'].get(action)
    if grant and run and grant['run'] == run:
        return dict(report('allowed', 'ticket', f"{answerer(grant.get('approval'))} allowed it for {ticket} in this factory run"),
                    **given_by(grant.get('approval')))
    standing, following = record_standing(state, committed, current)
    if standing == 'recorded' and action in state['project']['permissions']:
        if all(action in view['permissions'] for view in (committed, current)):
            return report('allowed', 'project', 'The owner allowed it for the project')
        return report('ask', None, 'It was removed from standing-permissions.md by hand', ask)
    if standing == 'outdated' and action in state['project']['permissions']:
        return report('ask', None, 'The record in this checkout is not the approved one', following)
    if grant:
        return report('ask', None, f"{answerer(grant.get('approval'))} allowed it for {ticket} in another factory run", ask)
    reasons = dict(unrecorded='The project has no standing permissions', declined='The owner declined standing permissions',
                   unconfirmed='This clone has the record but not the approval')
    return report('ask', None, reasons.get(standing, 'It is not allowed, or was taken back'), ask)


def _asks(found, reason, following):
    """The answer that the factory asks after all, whoever allowed it before."""
    kept = {name: value for name, value in found.items() if name != 'approval'}
    return dict(kept, answer='ask', scope=None, reason=reason, next=following)


def _granted(state, ticket):
    return set(state['tickets'].get(ticket, dict(grants={}))['grants'])


def taken_back(events, views, tickets=()):
    """The permissions that somebody took back and the owner has not given again: withdrawn, left out of a newer project form, or
    gone from the project's record, which is how the owner takes one back by hand. views: that record, committed and on disk.
    What a project form ended for one of these tickets alone counts too, until the owner allows it for that ticket or the project."""
    taken, ended, state = set(), {ticket: set() for ticket in tickets}, permission_state([])
    for event in events:
        earlier, state = state, _after(state, event)
        before, after = set(earlier['project']['permissions']), set(state['project']['permissions'])
        taken = (taken | before | (set(event['permissions']) if event['kind'] == 'withdrawal' and not event['tickets'] else set())) - after
        for ticket, names in ended.items():
            had, has = _granted(earlier, ticket), _granted(state, ticket)
            ended[ticket] = (names | had - has) - has - after
    project = state['project']
    return taken.union(*ended.values()) | {name for name in project['permissions'] for view in views
                    if view is None or view['approval'] != project['approval'] or name not in view['permissions']}


def delegable_grant(events, request):
    """What a delegation must hold for its delegate to answer this request: (its kinds, ''), or ([], why only the owner can)."""
    tickets, names, state = request['tickets'], request['permissions'], permission_state(events)
    if not tickets:
        return [], "Only the owner sets the permissions of the whole project: they would outlast a delegation"
    limits = {name for ticket in tickets for name in state['tickets'].get(ticket, dict(limits=[]))['limits']}
    back = _ordered((taken_back(events, request['views'], tickets) | limits) & set(names))
    if back:
        return [], f"{', '.join(back)}: this was taken back, or its record here is not the approved one, so only the owner gives it"
    mine = {name for ticket in tickets for name, grant in state['tickets'].get(ticket, dict(grants={}))['grants'].items()
            if name in names and grant['run'] == request['run'] and personal(grant.get('approval'))}
    if mine:
        return [], f"{', '.join(_ordered(mine))}: the owner allowed this for the ticket themselves, so only they change it. Ask for the others alone"
    for ticket in tickets if 'merge' in names else ():
        own = state['tickets'].get(ticket, dict(grants={}))['grants'].get('merge', dict(checks=[]))
        approved = {*state['project']['checks'], *own['checks']}
        if not approved or not approved <= set(request['checks']):
            return [], f"Only the owner says which checks a merge needs. Approved for {ticket}: {', '.join(sorted(approved)) or 'none yet'}"
    return ['ticket-permissions', *(['items'] if 'decide' in names else [])], ''


def without_ticket_grant(state, ticket, action):
    """The same state without this ticket's own grant of the action: what the project's permission alone answers."""
    row = state['tickets'].get(ticket)
    if row is None:
        return state
    grants = {name: grant for name, grant in row['grants'].items() if name != action}
    return dict(state, tickets={**state['tickets'], ticket: dict(row, grants=grants)})


def file_answer(found, project, granted, allowed, where):
    """The answer for filing issues in this repository. A grant holds for the repository the owner saw, while it is no more
    public than it was then. project is the answer without the ticket's own grant; granted and allowed are the repositories
    of that grant and of the project's; where is the one the issues go to, or None."""
    if found['answer'] != 'allowed':
        return found

    def holds(seen):
        return bool(seen and where) and seen['repository'] == where['repository'] and (seen['public'] or not where['public'])
    if found['scope'] == 'ticket':
        if holds(granted):
            return found
        found = project if project['answer'] == 'allowed' else found
    if found['scope'] == 'project' and holds(allowed):
        return found
    return _asks(found, 'It was allowed for another repository, or before this one was public',
                 'The coordinator asks the owner with `factory permission request`')


def start_answer(found, project, granted, intake, confirmed):
    """The answer for starting a ticket: the permission, and then whether the owner confirmed its intake as it reads now.

    A ticket's own grant holds while everything it named of the intake is so: its ID, and the digest of the note when it was
    given before ADR-046. project is the answer without that grant. confirmed is Intake's own answer (`confirmation_answer`).
    """
    if found['answer'] != 'allowed':
        return found
    named = granted or {}
    if found['scope'] == 'ticket' and (named.get('id') != intake['id'] or named.get('sha256', intake['sha256']) != intake['sha256']):
        if project['answer'] != 'allowed':
            return dict(project, reason=f"The intake {intake['id']} is not the one this ticket was allowed to start from")
        found = project
    if confirmed['answer'] != 'confirmed':
        return _asks(found, confirmed['reason'], confirmed['next'])
    return found
