"""Intake confirmation: which text of an intake its owner confirms, and whether they confirmed it (ADR-046). Pure.

The ledger's last event of an intake decides. Whoever asks gives the note's text as `confirmed_text` derives it, and composes
the answer unchanged with facts of its own.
"""
import difflib
import hashlib
from html import escape
import re

from ...core import Failure
from .bodies import section_start
from .delegation import answerer, attributed, delegate_label, delegate_limits, delegate_note, given_by, with_delegate, within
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
                and len(calls) == request['pages'] and all(approval['session'] == request['session'] and attributed(approval, request)
                                                           and given_by(approval) == given_by(event['approvals'][0])
                                                           for approval in event['approvals']))
    except (KeyError, TypeError, Failure):
        return False


def confirmation_event(request, sequence, key, approvals):
    return dict(schema=1, sequence=sequence, kind='confirmation', request=key, run=request['run'], intakes=request['intakes'],
                approvals=approvals)


def unconfirmation_event(sequence, identifier, reason):
    if not reason.strip():
        raise Failure('invalid_reason', 'Say why the confirmation is withdrawn')
    return dict(schema=1, sequence=sequence, kind='withdrawal', id=identifier, reason=reason.strip())


def _last_confirmation(events, identifier):
    return next((event for event in reversed(events) if event['kind'] == 'confirmation'
                 and any(row['id'] == identifier for row in event['intakes'])), None)


def by_owner(events, intakes):
    """Whether the owner themselves gave the last confirmation of each of these intakes."""
    found = [_last_confirmation(events, row['id']) for row in intakes]
    return not any(event and given_by(event['approvals'][0]) for event in found)


def delegable_confirmation(events, identifiers):
    """What a delegation must hold for its delegate to confirm these intakes: (its kinds, ''), or ([], why only the owner can)."""
    last = {}
    for event in events:
        last.update({name: event['kind'] for name in [event.get('id'), *(row['id'] for row in event.get('intakes', ()))] if name})
    back = [name for name in identifiers if last.get(name) == 'withdrawal']
    if back:
        return [], f"{', '.join(back)}: the confirmation was withdrawn, and only the owner gives it again"
    return ['intakes'], ''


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
    given, last = {}, next((event for event in reversed(events) if event.get('id') == identifier
                 or any(row['id'] == identifier for row in event.get('intakes', ()))), None)
    if last is None:
        answer, reason = 'unconfirmed', (f'The owner has not confirmed the intake {identifier} here; with `--ready` in place of its ID, one '
                                         'request covers every intake that a waiting ticket comes from')
    elif last['kind'] == 'withdrawal':
        answer, reason = 'withdrawn', f"The owner withdrew the intake {identifier}: {last['reason']}"
    elif last_confirmed(events, identifier) == text:
        given = given_by(last['approvals'][0])
        answer, reason = 'confirmed', f"{answerer(last['approvals'][0])} confirmed this text of the intake {identifier}"
    else:
        answer, reason = 'changed', f"The intake {identifier} is not the text that {within(last['approvals'][0])} confirmed"
    following = '' if answer == 'confirmed' else how_to_confirm(slug, [identifier])
    return dict(id=identifier, answer=answer, sha256=text_digest(text), reason=reason, next=following, **given)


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


def _depth(line):
    return -1 if _label(line) is not None else len(line) - len(line.lstrip())


def _places(lines):
    """What each line stands under: the nearest line above that starts a section or is indented less, without its mark."""
    places, open_ = [], []
    for line in lines:
        depth = _depth(line)
        above = [name for other, name in open_ if other < depth]
        places.append(above[-1] if above else '')
        if line.strip():
            open_ = [row for row in open_ if row[0] < depth]
            open_.append((depth, re.sub(r'^\s*(?:#{1,6} +|[-*+] +|\d+[.)] +)?', '', line).rstrip(':')))
    return places


def changed_lines(events, intakes):
    """By the ID of each intake with another text than the owner confirmed last: every line removed or added, as (sign, place, line)."""
    changes = {}
    for row in intakes:
        before = last_confirmed(events, row['id'])
        if before is None or before == row['text']:
            continue
        sides = {'-': before.split('\n'), '+': row['text'].split('\n')}
        places, at, changes[row['id']] = {sign: _places(lines) for sign, lines in sides.items()}, dict.fromkeys(sides, 0), []
        for line in difflib.ndiff(*sides.values()):
            if line[0] in sides:
                changes[row['id']].append((line[0], places[line[0]][at[line[0]]], line[2:]))
            for sign in sides:
                at[sign] += line[0] in (sign, ' ')
    return changes


_KINDS = {'-': 'Removed: ', '+': 'Added: '}


def form_text(intakes, changes, *, own=True):
    """What the owner reads: each intake whole, after the lines that changed since the text that was confirmed last. own: whether
    they confirmed that one themselves."""
    parts = []
    for row in intakes:
        parts.append(f"{row['id']}: {row['title']}")
        if row['id'] in changes:
            lines = [_KINDS[sign] + line.strip() for sign, _, line in changes[row['id']] if line.strip()]
            parts.append('\n'.join([f"Changed since the text {'you' if own else 'that was'} confirmed before:", *lines, '', 'The whole text now:']))
        parts.append(row['text'].strip('\n'))
    return '\n\n'.join([*parts, LEFT_OUT])


# OMP opens a form at its end, on 70% of the terminal's rows. With the choices, this is what a terminal of 22 rows and 80 columns shows.
NOTICE_ROWS, NOTICE_COLUMNS = 6, 72


def _rows(line):
    """The most rows a line takes: any character beyond the Latin ones may be two columns wide, and a long word starts a row."""
    rows, used = 1, 0
    for word in line.replace('\t', '   ').split(' '):
        width = sum(1 if ord(character) < 0x250 else 2 for character in word)
        if used and used + 1 + width <= NOTICE_COLUMNS:
            used += 1 + width
        else:
            rows += bool(used) + max(width - 1, 0) // NOTICE_COLUMNS
            used = min(width, NOTICE_COLUMNS)
    return rows


def _notice(changes, pages, own=True, room=NOTICE_ROWS):
    """What stands right above the choices of an OMP form: each changed line under its place, or how many there are and where.
    own: whether the owner confirmed the last text themselves; room: the rows it may take."""
    it, them = ('you confirmed it', 'you confirmed them') if own else ('it was confirmed', 'they were confirmed')
    shown, before, texts = [], None, {'-': set(), '+': set()}
    for name, lines in changes.items():
        for sign, place, line in lines:
            if (name, place) != before:
                shown.append(f"{name} changed since {it}{place and f', under {place}'}:")
                before = name, place
            shown.append(_KINDS[sign] + (line.strip() or '(empty line)'))
            if line.strip():
                texts[sign].add((name, place, line.strip()))
    alike = texts['-'] & texts['+']
    if not alike and sum(map(_rows, shown)) <= room:
        return '\n'.join(shown)
    names, rows = ', '.join(changes), [(sign, line.strip()) for lines in changes.values() for sign, _, line in lines]
    removed, empty = sum(sign == '-' for sign, _ in rows), sum(not text for _, text in rows)
    added = len(rows) - removed
    lead = (f"{names if _rows(names) == 1 else f'{len(changes)} of these intakes'} changed since "
            f'{it if len(changes) == 1 else them}.')
    if empty == len(rows):
        return f'{lead} Only empty lines were removed ({removed}) or added ({added}): no word changed.'
    # The list before the whole text has neither the empty lines nor the indentation, as on Claude Code.
    return (f"{lead} Lines removed: {removed}, added: {added}. {f'All but the empty ones ({empty})' if empty else 'They'} are listed "
            + ('above, before the whole text: scroll up to read them.' if pages == 1 else
               f'before the whole text of each intake, on one or more of these {pages} pages.')
            + (' Some were only moved or indented: the list leaves indentation out, the whole text shows it.' if alike else ''))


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


def confirmation_asks(text, slug, key, *, plain, limit, changes, own=True, offered=None):
    """The native asks that show the text, in order: plain text for Claude Code, a form for OMP. No two are equal. own: whether the
    owner confirmed the last text themselves; offered: the delegate whose choice each page also has."""
    said = [delegate_limits(offered['name']), delegate_note(offered)] if offered else []
    label = delegate_label(offered, CONFIRM) if offered else ''

    def shown(part, number, total, notice=''):
        head = f'Intake request {key}', f'{slug} / the scope you confirm, page {number} of {total}'
        if plain:
            return dict(questions=[dict(question='\n\n'.join(['\n'.join([*head, *said]), part, QUESTION]), header='Intake', multiSelect=False, options=[
                dict(label='Not yet', description='Nothing is confirmed'),
                dict(label=CONFIRM, description='The factory builds this text, once every page is confirmed'),
                *([dict(label=label, description='The same, given for the owner')] if offered else [])])])
        about = f'<p>{said[0]}</p>' if offered else ''
        form = (f'<form><p>{head[0]}</p><p>{head[1]}</p>{about}<pre>{escape(part, quote=False)}</pre>{notice}'
                f'<fieldset><legend>{QUESTION}</legend>'
                f'<label><input type="radio" name="{CONFIRM_FIELD}" value="deny" checked>Not yet</label>'
                f'<label><input type="radio" name="{CONFIRM_FIELD}" value="approve">{CONFIRM}</label></fieldset></form>')
        return dict(html=with_delegate(form, offered, field=CONFIRM_FIELD, label=CONFIRM))
    room = limit - _units(shown('', 999, 999)['questions'][0]['question']) if plain else limit
    parts = paged(text, room)
    room_left = max(NOTICE_ROWS - (_rows(said[1]) + _rows(label) if offered else 0), 1)
    notice = f'<pre>{escape(_notice(changes, len(parts), own, room_left), quote=False)}</pre>' if changes and not plain else ''
    return [shown(part, number, len(parts), notice) for number, part in enumerate(parts, 1)]


def require_same_scope(request, observed):
    """Refuse a request whose ledger, coordinator or intakes changed since the owner saw its pages."""
    changed = [key for key, value in observed.items() if request.get(key) != value]
    if changed:
        raise Failure('confirmation_stale', f"The {', '.join(changed)} changed since this request was made; make a new one")
