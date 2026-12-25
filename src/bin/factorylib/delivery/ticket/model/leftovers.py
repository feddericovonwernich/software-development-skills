"""What a ticket's checked reviews leave open, and what each must have before the ticket and its factory run end (ADR-051).

A gap, a problem for later and an unproven claim do not block a decision, so nothing else would hold them. Each needs an
end that names the item and the ruling that left it: an issue read back from GitHub (a Tech Debt ticket where there is no
GitHub repository), the place where the owner keeps it, or a question that is open with the owner. Only a later ruling
says that a problem was fixed or was never true. Pure.
"""
import hashlib
import ipaddress
import re

from ....core import Failure
from ...assignment import OPEN_STATES, credentials, owner_decides
from .closure import closure_failure

# What only a ruling can end: closure waits for it.
UNSETTLED = ('BLOCK', 'OWNER')
ENDS = ('issue', 'ticket', 'owner')
# What the ledger keeps of a creation on GitHub besides: a request left, and it is certain that it filed these items nowhere.
SENDS = ('request', 'unfiled')
_WHY_NOT_NOW = {
    'GAP': 'It did not hold the change: the review found no test that would show this mistake, not the mistake itself.',
    'LATER': 'The review judged it real, but unlikely in practice or of little harm, so it did not hold the change.',
    'UNPROVEN': 'Nobody has shown that this happens. The review found neither proof nor a contradiction.',
}
_END = r'[^\s`"\'()<>\[\],;]*'
# What means nothing to a reader of the issue, and may say something private: the run's own files, any user's home and
# temporary folders, and services of this machine or its network.
_RUN = re.compile(r'[^\s`"\'(<]*\.sdlc/[^\s`"\')>:]*')
_MACHINE = (r'/(?:home|var/home|Users|mnt/[a-z]/Users|root|tmp|var/tmp|var/folders|private/tmp|private/var|run/user|dev/shm)/'
            r'|(?<!/)~(?:[A-Za-z_][\w-]*)?/|[A-Za-z]:[\\/]+Users[\\/]+')
_OPTION = r'(?<![\w.~/-])-{1,2}[A-Za-z][\w-]*'  # An option its path is attached to, as in -I/tmp/x.
_FILE = r'\.[A-Za-z]\w{0,7}(?::\d+(?:-\d+)?)*[.:!?]?$'
_URL = re.compile(r'\b([a-z][a-z0-9+.-]*)://(?:[^\s/@]*@)?(\[[0-9a-f:.]+\]|[^\s/:?#`"\'()<>\[\],;]*)' + _END, re.I)
_ADDRESS = re.compile(r'(?<![\w./-])(localhost(?=[:/])|\d{1,3}(?:\.\d{1,3}){3})(?![\w-]|\.\d)(?::\d+)?(?:/' + _END + ')?', re.I)
_HOST = re.compile(r'(?<![\w./\\-])(?://|\\\\)?(?:[\w.+-]+@)?((?:[\w-]+\.)+(?:svc|local|internal|intranet|lan|home\.arpa))(?![\w(-]|\.\w)'
                   r'(?:\.(?=[:/]))?(?::\d+)?(?:[/\\]' + _END + ')?', re.I)
_LOCAL, _UNCLEAR = '(a local path)', '(a local path whose end is not clear)'
_PRIVATE_NAMES = ('svc', 'localhost', 'local', 'internal', 'intranet', 'lan', 'home', 'corp', 'private', 'home.arpa')


def require_ruled(items, unruled):
    """Refuse a closure while a finding has no ruling, something blocks, or a question to the owner stands in a ruling."""
    if unruled:
        names = ', '.join(f"{item['title']} ({item['gate']}/{item['scope']})" for item in unruled[:5])
        raise closure_failure(f'{len(unruled)} finding(s) of a checked review have no ruling: {names}. A later ruling of the '
                              'decision must give each a state')
    held = [entry for entry in items if entry['item']['state'] in UNSETTLED]
    if held:
        names = ', '.join(f"{entry['item']['id']} [{entry['item']['state']}]" for entry in held)
        raise closure_failure(f'{names}: only a later ruling settles these')


def _last(rows, entry, ruling):
    return next((row for row in reversed(rows) if row['item'] == entry['item']['id'] and (row['ruling'] == entry['ruling']) is ruling),
                None)


def leftovers(items, events, answers):
    """Every open item a closed ticket leaves behind, with its end or None. items: GateRound's open items, each with the
    ruling that left it. events: the ledger of ends. answers: the owner's. An end holds for its own ruling only."""
    placed = [row for row in answers if row['kind'] == 'leftover']
    ends = [row for row in events if row['kind'] in ENDS]
    filed = [row for row in ends if row['kind'] != 'owner']
    found = []
    for entry in items:
        if entry['item']['state'] not in OPEN_STATES or entry['item']['state'] in UNSETTLED:
            continue
        event, answer, earlier = _last(ends, entry, True), _last(placed, entry, True), _last(filed, entry, False)
        end = None
        if event:
            end = dict(kind=event['kind'], at=event['at'])
        if answer and answer['goes'] not in _words(entry) and (end is None or end['kind'] == 'owner'):
            fixed = entry.get('look') and is_fixed(answer['goes'])
            end = dict(kind='fixed' if fixed else 'issue' if entry.get('look') and _is_issue(answer['goes']) else 'kept',
                       at=f"{answer['goes']} ({answer['merged']})" if fixed else answer['goes'])
        found.append(dict(entry, end=end, goes=answer and answer['goes'], answer=answer, filed_before=earlier and earlier['at']))
    return found


def _words(entry):
    """The owner's answers that are no end yet: file it, and after a last look also: fix it now."""
    return ('issue', 'fix') if entry.get('look') else ('issue',)


def _is_issue(text):
    return bool(re.fullmatch(r'https://\S+/issues/\d+', text))


def is_fixed(goes):
    """Whether the owner says that the merge fixed the item: 'fixed: ' and how, in their words."""
    return goes == 'fixed' or goes.startswith('fixed:')


def owner_answers(item, *, issue=True, repository=True, changed=False):
    """The answers that an item of a last look accepts, as the next step prints them. issue: its text may be published;
    repository: there is one with issues; changed: something else was merged than what was closed."""
    offered = dict(issue=issue, fix=True, PLACE=owner_decides(item), URL=repository, **{'"fixed: HOW"': changed})
    return '|'.join(name for name, holds in offered.items() if holds)


def require_looked(look):
    if look is None:
        raise closure_failure('The reviews left something open: the checker looks at it once more in the finished product '
                              '(leftover look RECORD)')


def require_answered(found):
    """Refuse a closure while the owner has not said what happens to a serious problem, or wants something fixed first. Once the
    closure is made, a corrective ticket is that end."""
    fix = [entry['item']['id'] for entry in found if entry['goes'] == 'fix' and entry['end'] is None]
    if fix:
        raise closure_failure(f"{', '.join(fix)} is to be fixed now, as answered: correct it in the decision that owns the work. If the ticket "
                              'was closed before that answer, record its corrective ticket (leftover end RECORD ID --ticket ID)')
    asked = [entry['item']['id'] for entry in found if entry['item'].get('serious') and entry['goes'] is None]
    if asked:
        raise closure_failure(f"{', '.join(asked)}: serious on the finished product, so the owner decides first "
                              '(review answer-request RECORD --leftover ID --goes fix|issue|PLACE|URL)')


def unfinished(found):
    """The items whose ticket is Done and whose own end is still missing."""
    return [entry for entry in found if entry['end'] is None or entry['end']['kind'] == 'owner']


def require_ends(found):
    """Refuse a closure while a leftover has no end."""
    missing = [entry['item'] for entry in found if entry['end'] is None]
    if missing:
        names = ', '.join(f"{item['id']} [{item['state']}]" for item in missing)
        raise closure_failure(f"{names}: each needs an end. File it as an issue with the owner's word, or leave it with the "
                              'owner (leftover list RECORD names the commands)')


def with_owner(found):
    return [entry for entry in found if entry['end'] and entry['end']['kind'] == 'owner']


def require_finished(waiting):
    """Refuse the end of a factory run while a leftover has no end. waiting: {ticket: [item id]}."""
    waiting = {ticket: names for ticket, names in waiting.items() if names}
    if waiting:
        names = '; '.join(f"{ticket}: {', '.join(ids)}" for ticket, ids in sorted(waiting.items()))
        raise Failure('leftovers_open', f'These leftovers have no end yet: {names}. File them, or ask the owner about them '
                                        '(leftover list RECORD names the command for each). To stop now and go on later in this run, use schedule release '
                                        '--unfinished', {'leftovers': waiting})


def find_leftover(found, identity):
    entry = next((entry for entry in found if entry['item']['id'] == identity), None)
    if entry is None:
        raise Failure('unknown_leftover', f'{identity} is no open leftover of this ticket (leftover list RECORD)')
    return entry


def require_by_hand(entry, kind, closed, following):
    """Refuse a second way to file for a delivery whose closure asks for a last look: leftover file writes and files its issues.
    Only a ticket is recorded by hand, once the closure is made. following: the item's next step."""
    if kind != 'ticket' or not closed:
        raise Failure('leftover_filed', f"{entry['item']['id']}: the last look writes the issues of this ticket, and leftover file files "
                                        f'them. A ticket is recorded only once the closure is made. Next: {following}')


def _require_open(entry):
    """Refuse another end, or a word of the owner that comes after it and would change nothing."""
    end = entry.get('end')
    if end and end['kind'] != 'owner':
        raise Failure('leftover_ended', f"{entry['item']['id']} already has its end, and it stays: {end['kind']}, {end['at']}. To have the "
                                        'problem fixed, plan that as a ticket of its own')


def require_end(entry, kind):
    """Refuse an end that needs the owner's decision first, or that replaces one."""
    _require_open(entry)
    if kind != 'owner' and not (kind == 'ticket' and entry['goes'] == 'fix' and entry.get('look')):
        require_issue_chosen(entry)


def require_issue_chosen(entry):
    """Refuse the public text or the issue of an item whose place the owner decides, until they chose an issue."""
    item = entry['item']
    if owner_decides(item) and entry['goes'] != 'issue':
        why = ('concerns private data, security or lost data' if item['data_risk'] else
               'is serious on the finished product' if item.get('serious') else 'is not proven')
        raise Failure('owner_answer_required', f"{item['id']} {why}: the owner decides where it goes (review answer-request --leftover)")


def leftover_goes(entry, goes):
    """What the owner's answer to where a leftover goes binds. entry: the item with its recorded end, whatever they said before."""
    _require_open(entry)
    item, looked = entry['item'], entry.get('look')
    goes = ' '.join((goes or '').split())
    if looked and is_fixed(goes):
        if not goes[len('fixed:'):].strip():
            raise Failure('invalid_answer', "Say how the merge fixed it, in the owner's words: 'fixed: HOW'")
    elif not owner_decides(item) and not (looked and (goes in _words(entry) or _is_issue(goes))):
        raise Failure('answer_not_due', f"{item['id']} is a real problem: it becomes an issue, or waits with the owner until it is "
                                        'one. No other place ends it')
    if not goes or len(goes) > 300 or not goes.isprintable():
        raise Failure('invalid_answer', "Say where it goes: 'issue', or the place where the owner keeps it")
    return dict(kind='leftover', ruling=entry['ruling'], item=item['id'], state=item['state'], title=item['title'],
                question=item['why'], goes=goes)


def leftover_marker(ticket, identity, run=None):
    """The line that finds an item's issue again. It says nothing about the run. With run it is this delivery's own, so a
    ticket that starts over never takes an issue of its earlier delivery for its own."""
    named = ' '.join(part for part in (ticket, identity, run) if part)
    return f"<!-- factory-leftover:{hashlib.sha256(named.encode()).hexdigest()[:24]} -->"


def _private_host(host):
    host = host.strip('[]').rstrip('.').lower()
    try:
        return not ipaddress.ip_address(host).is_global
    except ValueError:
        # A name without a dot is one of this network, as a container's is.
        return '.' not in host or any(host.endswith(f'.{name}') for name in _PRIVATE_NAMES)


def _attached(line):
    """Whether what follows a path or an address on its line belongs to it: punctuation it can hold, and no space."""
    if line[:1] in tuple(',;'):
        return bool(line[1:].strip()) and not line[1].isspace()
    more = line.lstrip('`"\')>]')
    return bool(more) and (more[0] in '/\\([<' or more[0].isalnum()) and not more[0].isspace()


def _rest(match):
    return match.string[match.end():].partition('\n')[0]


def _path(match):
    """What stands for a path outside quotes. A folder can have a space in its name, so the path ends for certain only with
    its line, at punctuation, before another option or command, or after a file name that no further path follows."""
    path, line = match[0], _rest(match)
    if match.string[:match.start()].endswith(('"', "'", '`')) or _attached(line):
        return _UNCLEAR  # A closed quotation was replaced as a whole before.
    if line[:1].isspace() and line.strip():
        after = line.split()[0]
        ends = path[-1] in '/:' or re.match(r'--?[A-Za-z]|[|&>]', after) or not re.search(r'[/\\]', after) and (
            re.search(_FILE, path) or path[-1] in '.!?' and after[0].isupper())
        if not ends:
            return _UNCLEAR
    return _LOCAL


def _address(match, host):
    if not _private_host(host):
        return match[0]
    named = re.sub(r'^[\w+.-]+://', '', match[0])
    return _UNCLEAR if '/' in named and _attached(_rest(match)) else '(a local address)'


def public_text(text, roots, home):
    """Text for a public issue: paths of the repository stay, paths and addresses of a machine and of the run go, nobody is
    notified."""
    for root in sorted((root for root in roots if '.sdlc' not in root), key=len, reverse=True):
        text = re.sub(rf'(?:(?<![\w.~/-])|(?P<option>{_OPTION}))' + re.escape(root) + r'(?:/|(?![\w.-]))',
                      lambda match: (match['option'] or '') + ('' if match[0].endswith('/') else '.'), text)
    machine = rf'(?:{_MACHINE}|{re.escape(home.rstrip("/") or "/home")}(?:/|(?![\w-]|\.\w)))'
    quoted = rf'(?<!\w)(?P<quote>["\'`])(?P<option>{_OPTION}=?)?(?:file://|{machine})(?:(?!(?P=quote)(?!\w)).)*(?P=quote)'
    text = re.sub(quoted, lambda match: f"{match['quote']}{match['option'] or ''}{_LOCAL}{match['quote']}", text)
    text = _RUN.sub('(a file of the review)', text)
    text = _URL.sub(lambda match: _path(match) if match[1].lower() == 'file' else _address(match, match[2]), text)
    text = re.sub(rf'(?:(?<![\w.~-])|(?P<option>{_OPTION})){machine}(?:\\ |{_END[:-1]})*',
                  lambda match: (match['option'] or '') + _path(match), text)
    text = _HOST.sub(lambda match: _address(match, match[1]), text)
    text = _ADDRESS.sub(lambda match: _address(match, match[1]), text)
    return re.sub(r'(?<![\w`])@(?=\w)', '@\N{ZERO WIDTH SPACE}', text)


def _seen(entry, inputs):
    """Which review left the item, and on what. A review before the change exists has no commit of it to name."""
    if inputs.get('revision'):
        at = f"at `{inputs['revision']}`"
    elif inputs.get('baseline_revision'):
        at = f"before the change, on `{inputs['baseline_revision']}`"
    else:
        at = 'before anything was built'
    return f"The {entry['gate']} review of {entry['scope']}, {at}"


def leftover_text(entry, marker, inputs, sources, roots, home):
    """The issue the factory writes for a leftover: (title, body). inputs: what its round bound; sources: the findings behind
    the item; roots: the folders whose paths become the repository's; home: the user's."""
    item = entry['item']
    unproven = item['state'] == 'UNPROVEN'
    parts = [('What was claimed, and is not proven' if unproven else 'What happens', item['why'])]
    parts += [(title, item.get(name)) for title, name in (
        ('Rule', 'rule'), ('Steps', 'steps'), ('Expected', 'expected'), ('Actual', 'actual'), ('Impact', 'impact'))]
    parts += [('Where', item['places'] or '; '.join(source['places'] for source in sources if source['places'])),
              ('The smallest check that would settle it' if unproven else 'Resolved when', item['fix']),
              ('What the reviewers wrote', '\n\n'.join(f"{source['title']}: {source['why']}" for source in sources)),
              ('Why not now', _WHY_NOT_NOW[item['state']]),
              ('Seen at', _seen(entry, inputs))]
    body = '\n\n'.join(f'## {title}\n\n{public_text(text, roots, home)}' for title, text in parts if text)
    title = ('Check: ' if unproven else '') + public_text(' '.join(item['title'].split()), roots, home)
    return short_title(title), f'{body}\n\n{marker}\n'


def short_title(title):
    """A title GitHub takes, whole while a part of it still has to be refused."""
    return title if _UNCLEAR in title else title[:200]


def require_publishable(title, body):
    if _UNCLEAR in title + body:
        raise Failure('path_unclear', 'The text names a path of a machine, and it is not clear where the path ends, so a part of it could '
                                      'stay: leave this item with the owner (leftover end --with-owner), who decides what may be written')
    kinds = sorted({kind for kind, _ in credentials(f'{title}\n{body}')})
    if kinds:
        raise Failure('credential_outgoing', f"The text holds what looks like a credential ({', '.join(kinds)}): leave this item with "
                                             'the owner (leftover end --with-owner), who decides what may be written')


def check_issue(found, url, marker=''):
    """Whether the issue GitHub returned is of this repository and still open and, with a marker, is this item's own."""
    if found['url'].lower() != url.lower() or found['pull_request']:
        raise Failure('leftover_issue', f'{url} is no issue of this repository')
    if marker not in found['body']:
        raise Failure('leftover_issue', f"{url} does not hold this item's marker: create the issue with the text of leftover text")
    if found['state'] != 'open':
        raise Failure('leftover_issue', f'{url} is closed. A problem that was fixed needs a later ruling, not a closed issue')


def require_other_ticket(identifier, status, own):
    """An end is work that is still to do, so it is no ticket that ended, and never the one that left the item."""
    if identifier == own or status in ('Done', 'Cancelled'):
        why = 'is the ticket that left this item' if identifier == own else f'is {status}'
        raise Failure('leftover_ticket', f'{identifier} {why}: name a ticket that is still to be worked on')


def check_debt_ticket(body, identifier, marker, *, corrective=False):
    if corrective:
        if marker not in body:
            raise Failure('leftover_ticket', f"{identifier} must hold the marker of the item it corrects: {marker}")
    elif marker not in body or not re.search(r'^\W*Work Type\W*:\W*Tech Debt\W*$', body, re.M):
        raise Failure('leftover_ticket', f"{identifier} must have Work Type: Tech Debt and hold this item's text with its marker")


def leftover_end(entry, kind, at, sequence):
    """The ledger event of one end, or of a request to file the item (SENDS)."""
    return dict(schema=1, sequence=sequence, kind=kind, ruling=entry['ruling'], item=entry['item']['id'], at=at)


def was_sent(entry, events):
    """Whether a request to file this item left, and nothing is known of what came of it."""
    last = _last([row for row in events if row['kind'] in SENDS], entry, True)
    return bool(last) and last['kind'] == 'request' and entry['end'] is None
