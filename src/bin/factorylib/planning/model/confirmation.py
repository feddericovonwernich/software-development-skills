"""Intake confirmation: which text of an intake its owner confirms, and whether they confirmed it (ADR-046). Pure.

The ledger's last event of an intake decides. Whoever asks gives the note's text as `confirmed_text` derives it, and composes
the answer unchanged with facts of its own.
"""
import difflib
import hashlib
from html import escape
import re
import textwrap

from ...core import Failure
from .bodies import section_start
from .identity import planning_id
from .intake import REPLAY_OWNER

CONFIRM_FIELD = 'intake_confirmation'
CONFIRM = 'Confirm this scope'
QUESTION = 'Is this what you want built?'
LEFT_OUT = ('Not part of what you confirm, because the factory keeps it: status, IDs and links, where the request came from, how it '
            'was confirmed, the ticket that replays the demo and the breakdown into tickets.')

# What the factory itself keeps in an intake. Everything else counts, a section nobody thought of included.
_KEYS = ('entity', 'version', 'status', 'tags', 'projectKey', 'created', 'updated', 'source', 'factoryBuild', 'factorySourceRevision')
_READINESS, _DEMO = 'Readiness for Decomposition', 'Demo contract'
_FIELDS = {  # Each one-line field: the section it belongs to, None for the top of the note, and the values the vault gives it.
    'Request Intake ID': (None, planning_id(code='R') + '|<full project R ID assigned when filed; Unallocated only for an unfiled '
                                                        'draft>|Unallocated|'),
    'Project Note': (None, r'\[\[(?:tickets-system/[\w.-]+/project|\.\.\.)\]\]|'),
    'Interpretation status': (_READINESS, r'Unconfirmed|Confirmed|Unconfirmed \| Confirmed|'),
    'Decomposition decision': (_READINESS, r'Not Ready|Ready|Not Ready \| Ready|'),
    'Confirmation method': (_READINESS, '.*'),
    REPLAY_OWNER: (_DEMO, '.*'),
}
_LISTS = {  # Each list: its label, and the same with what the template adds to it.
    label: name for name, added in (
        ('Related Notes', ' (optional)'), ('Conversation Context', ''),
        ('Confirmation Evidence', ' (required when Interpretation status is `Confirmed`)'), ('Decomposition Proposal', ''),
        ('Traceability Plan', ''), ('Definition of Ready Checklist', '')) for label in (name, name + added)}
# The sections that count, in the template's order, and after how many of them each list has its place.
_ORDER = ('Conversation Evidence', 'System Understanding', 'Requirement Atoms', 'Assumptions to Validate', 'Open Questions', _DEMO,
          _READINESS, 'Notes')
_AFTER = {'Related Notes': 0, 'Conversation Context': 0, 'Confirmation Evidence': 1, 'Decomposition Proposal': 6, 'Traceability Plan': 6,
          'Definition of Ready Checklist': 8}
# What starts each of them, as the vault reads its sections. The two it never reads need their whole name, which are common words.
_STARTS = [re.compile(r'(?:#{1,6} +)?' + name + r'(?: [(/].*)?:?' if name in ('Open Questions', 'Notes') else section_start(name)) for name in _ORDER]
_LIST_START = re.compile('(?:#{1,6} +)?(?:' + '|'.join(f'({name})' for name in _AFTER) + r')(?: \(|:|$)', re.I)
_IN_LIST = re.compile(r'$|[ \t]|[-*+](?: |$)|\d+[.)](?: |$)')


def _label(line):
    """The section a line starts, or None: a heading, or a line of its own that ends in a colon."""
    found = re.fullmatch(r'(#{1,6} +)?([^\s#-].*?)(:?)', line)
    return found[2] if found and (found[1] or found[3] and line[0].isalpha()) else None


def _displacing(name, number, sections):
    """The line numbers of the counted sections that a list is not between as in the template. sections: line number, place in _ORDER."""
    return [line for line, place in sections if (place < _AFTER[name]) != (line < number)]


def _counted(body):
    """The lines of a body that count: all but the factory's own, each left out only where and as the template writes it.

    Also each of the factory's own that counts because of where it stands or how it is written.
    """
    lines = [line.rstrip() for line in body.replace('\r\n', '\n').replace('\r', '\n').split('\n')]
    sections = [(number, place) for number, line in enumerate(lines) for place, start in enumerate(_STARTS) if start.fullmatch(line)]
    place, seen, inside, kept, misplaced = None, set(), False, [], []
    for number, line in enumerate(lines):
        if inside and _IN_LIST.match(line):
            continue
        label, inside = _label(line), False
        bare = re.sub(r'^\s*(?:#{1,6} +|- +)?', '', line)
        listed = _LIST_START.match(line)
        named = _LISTS.get(label) or listed and [*_AFTER][listed.lastindex - 1] or next((name for name in (*_FIELDS, *_LISTS.values()) if bare.lower().startswith(name.lower() + ':')), None)
        first = named not in seen
        seen.add(named)
        if label is not None and (not line.startswith('# ') or number in dict(sections)):  # The note's title is no section.
            place = next((_ORDER[index] for start, index in sections if start == number), label)
        if first and named in _AFTER and (label in _LISTS or listed):
            displacing = _displacing(named, number, sections)
            inside = label in _LISTS and not displacing
            if inside:
                line = ''
            else:
                misplaced.append(f'{named} would count' + (f' because of the line "{lines[displacing[0]]}"' if displacing else ''))
        elif first and named in _FIELDS:
            where, values = _FIELDS[named]
            found = re.fullmatch(r'(?:- )?' + re.escape(named) + r':[ \t]*(.*)', line)
            if found and re.fullmatch(values, found[1]) and (place == where or found[1] == '' and place == named):
                line = ''
            elif where:  # Those at the top of the note do not change once its ID is issued.
                misplaced.append(f'{named} would count')
        kept.append(line)
    return kept, misplaced


def _spelled(entries):
    """The frontmatter that counts, as it is written: YAML reads several spellings as one value. A comment always counts."""
    for key, written in entries:
        for line in written.splitlines():
            yield from (comment.strip() for comment in re.findall(r'(?:^|\s)#.*$', line)) if key in _KEYS else (line.rstrip(),)


def confirmed_text(entries, body):
    """The text of an intake that its owner confirms. entries are those of its frontmatter: each top-level key, None for what
    belongs to none, with its part of the text as written."""
    lines = [*_spelled(entries), '', *_counted(body)[0]]
    return re.sub(r'\n{3,}', '\n\n', '\n'.join(lines)).strip('\n') + '\n'


def misplaced_parts(body):
    """What the factory keeps in a body, but not where or as the template writes it: each counts, and the factory's next edit would too."""
    return _counted(body)[1]


def text_digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


# The ledger

def _filled(row, *keys):
    return all(isinstance(row[key], str) and row[key].strip() for key in keys)


def check_confirmation_event(event, sequence):
    """Refuse an event that is not the next complete one of its ledger."""
    try:
        valid = event['schema'] == 1 and event['sequence'] == sequence
        if event['kind'] == 'confirmation':
            identifiers = [row['id'] for row in event['intakes']]
            valid = (valid and identifiers and len(set(identifiers)) == len(identifiers) and event['approvals'] and _filled(event, 'request', 'run')
                     and all(_filled(row, 'id', 'text') and isinstance(row['title'], str) for row in event['intakes'])
                     and all(_filled(approval, 'session', 'call', 'result') for approval in event['approvals']))
        else:
            valid = valid and event['kind'] == 'withdrawal' and _filled(event, 'id', 'reason')
    except (KeyError, TypeError, AttributeError):
        valid = False
    if not valid:
        raise Failure('invalid_confirmations', 'The ledger of confirmed intakes is damaged; none counts as confirmed until it is reconciled')
    return event


def answered(event, request, slug):
    """Whether a confirmation is complete and the owner's whole answer to its request, at the place of the ledger it was made for."""
    try:
        check_confirmation_event(event, event['sequence'])
        calls = {approval['call'] for approval in event['approvals']}
        return (all(request[key] == value for key, value in dict(
                    slug=slug, run=event['run'], ledger=event['sequence'] - 1, intakes=event['intakes'], pages=len(event['approvals'])).items())
                and len(calls) == request['pages'] and all(approval['session'] == request['session'] for approval in event['approvals']))
    except (KeyError, TypeError, Failure):
        return False


def confirmation_event(request, sequence, key, approvals):
    return dict(schema=1, sequence=sequence, kind='confirmation', request=key, run=request['run'], intakes=request['intakes'],
                approvals=approvals)


def unconfirmation_event(sequence, identifier, reason):
    if not reason.strip():
        raise Failure('invalid_reason', 'Say why the confirmation is withdrawn')
    return dict(schema=1, sequence=sequence, kind='withdrawal', id=identifier, reason=reason.strip())


def last_confirmed(events, identifier):
    """The text of this intake that was confirmed last, also when it was withdrawn since, or None."""
    return next((row['text'] for event in reversed(events) if event['kind'] == 'confirmation'
                 for row in event['intakes'] if row['id'] == identifier), None)


def how_to_confirm(slug, identifiers):
    """Who asks the owner to confirm these intakes, and how: one request for all of them."""
    return (f"The coordinator asks the owner with `factory intake confirm-request {slug} {' '.join(identifiers)}`, which shows the text in "
            'the planning checkout; a ticket owner asks the coordinator with `question create`')


def confirmation_answer(events, slug, identifier, text):
    """Whether the owner has confirmed exactly this text: confirmed, changed, withdrawn or unconfirmed, and what to do."""
    last = next((event for event in reversed(events) if event.get('id') == identifier
                 or any(row['id'] == identifier for row in event.get('intakes', ()))), None)
    if last is None:
        answer, reason = 'unconfirmed', (f'The owner has not confirmed the intake {identifier} here; with `--ready` in place of its ID, one '
                                         'request covers every intake that a waiting ticket comes from')
    elif last['kind'] == 'withdrawal':
        answer, reason = 'withdrawn', f"The owner withdrew the intake {identifier}: {last['reason']}"
    elif last_confirmed(events, identifier) == text:
        answer, reason = 'confirmed', f'The owner confirmed this text of the intake {identifier}'
    else:
        answer, reason = 'changed', f'The intake {identifier} is not the text that the owner confirmed'
    following = '' if answer == 'confirmed' else how_to_confirm(slug, [identifier])
    return dict(id=identifier, answer=answer, sha256=text_digest(text), reason=reason, next=following)


# Requests and their form

def fitting(intakes, limit):
    """The intakes one request shows, in order, and the IDs left for the next one. The first always goes."""
    size, shown = 0, []
    for row in intakes:
        size += len(row['text'])
        if shown and size > limit:
            break
        shown.append(row)
    return shown, [row['id'] for row in intakes[len(shown):]]


REMOVED, ADDED = 'Removed: ', 'Added: '


def changed_lines(events, intakes):
    """The lines removed and added since the text the owner confirmed last, by the ID of each intake that has another text now."""
    changes = {}
    for row in intakes:
        before = last_confirmed(events, row['id'])
        if before is not None and before != row['text']:
            changes[row['id']] = [(REMOVED if line[0] == '-' else ADDED) + line[2:].strip() for line in difflib.ndiff(
                before.split('\n'), row['text'].split('\n')) if line[:2] in ('- ', '+ ') and line[2:].strip()] or ['Only empty lines']
    return changes


def form_text(events, intakes):
    """What the owner reads: each intake whole, after the lines that changed since the text they confirmed last."""
    parts, changes = [], changed_lines(events, intakes)
    for row in intakes:
        parts.append(f"{row['id']}: {row['title']}")
        if row['id'] in changes:
            parts.append('\n'.join(['Changed since the text you confirmed before:', *changes[row['id']], '', 'The whole text now:']))
        parts.append(row['text'].strip('\n'))
    return '\n\n'.join([*parts, LEFT_OUT])


# OMP opens a form at its end, on 70% of the terminal's rows. With the choices, this is what a terminal of 22 rows and 80 columns shows.
NOTICE_ROWS, NOTICE_COLUMNS = 6, 72


def _notice(changes, pages):
    """What stands right above the choices of an OMP form: the changed lines, or how many there are and where."""
    since = 'changed since the text you confirmed before'
    lines = [line for name, changed in changes.items() for line in (f'{name} {since}:', *changed)]
    if sum(len(textwrap.wrap(line, NOTICE_COLUMNS)) for line in lines) <= NOTICE_ROWS:
        return '\n'.join(lines)
    names = ', '.join(changes) if len(changes) <= 3 else f'{len(changes)} intakes'
    removed, added = (sum(line.startswith(kind) for changed in changes.values() for line in changed) for kind in (REMOVED, ADDED))
    return (f"{names} {since}. Lines removed: {removed}, added: {added}. They are above{' or on an earlier page' if pages > 1 else ''}: "
            'scroll up to read them.')


def _units(text):
    return len(text.encode('utf-16-le')) // 2  # As a harness counts characters.


CUT, RESUMED = ' [cut]', '[continued] '


def paged(text, limit):
    """The text in pages of at most so many characters, cut between lines, or inside a line that fits in none."""
    pages, page = [], ''
    pending = text.split('\n')
    while pending:
        line = pending.pop(0)
        joined = f'{page}\n{line}' if page else line
        if _units(joined) <= limit:
            page = joined
        elif page:
            pages.append(page)
            page = ''
            pending.insert(0, line)
        else:
            room = (limit - len(CUT)) // 2 if _units(line) != len(line) else limit - len(CUT)
            space = line.rfind(' ', len(RESUMED) + 1, room)
            at = space if space > 0 else room
            pages.append(line[:at] + CUT)
            pending.insert(0, RESUMED + line[at:])
    return [*pages, page] if page else pages


def confirmation_asks(text, slug, key, *, plain, limit, changes):
    """The native asks that show the text, in order: plain text for Claude Code, a form for OMP. No two are equal."""
    def shown(part, number, total):
        head = f'Intake request {key}', f'{slug} / the scope you confirm, page {number} of {total}'
        if plain:
            return dict(questions=[dict(question='\n\n'.join(['\n'.join(head), part, QUESTION]), header='Intake', multiSelect=False, options=[
                dict(label='Not yet', description='Nothing is confirmed'),
                dict(label=CONFIRM, description='The factory builds this text, once every page is confirmed')])])
        notice = f'<pre>{escape(_notice(changes, total), quote=False)}</pre>' if changes else ''
        return dict(html=f'<form><p>{head[0]}</p><p>{head[1]}</p><pre>{escape(part, quote=False)}</pre>{notice}<fieldset><legend>{QUESTION}</legend>'
                         f'<label><input type="radio" name="{CONFIRM_FIELD}" value="deny" checked>Not yet</label>'
                         f'<label><input type="radio" name="{CONFIRM_FIELD}" value="approve">{CONFIRM}</label></fieldset></form>')
    room = limit - _units(shown('', 999, 999)['questions'][0]['question']) if plain else limit
    parts = paged(text, room)
    return [shown(part, number, len(parts)) for number, part in enumerate(parts, 1)]


def require_same_scope(request, observed):
    """Refuse a request whose ledger, coordinator or intakes changed since the owner saw its pages."""
    changed = [key for key, value in observed.items() if request.get(key) != value]
    if changed:
        raise Failure('confirmation_stale', f"The {', '.join(changed)} changed since this request was made; make a new one")
