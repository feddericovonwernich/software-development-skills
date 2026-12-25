"""The ledger of the owner's answers to checked decisions, and the native form that asks for one (ADR-051)."""
import hashlib
from html import escape
from pathlib import Path
import secrets

from . import _approval, _checked, _delegations, _durable, _ledger, _permissions, _runtime
from .._layout import layout
from ..core import Failure, component, result
from ..delivery.assignment import LAST_LOOK
from ..delivery.gate import (
    ANSWER_FIELD, APPROVE_ANSWER, check_answer_fresh, check_answer_request, check_decided_answer, check_owner_answer,
    decided_item, delegable_answer, item_subject, look_waiver, owner_answer, parse_answer_request, parse_owner_answer, require_not_the_owners, rounds_subject,
)
from ..delivery.ticket import find_leftover, in_force, read_brief
from ..planning import with_delegate
from .artifact import _read_body
from .round import locked, validate_history
from .schedule import _ownership


def folder(root, *, create=False):
    """Append-only and beside the holds: the brief may not change after a handoff, and the owner answers a blocked ticket."""
    return _durable._private(Path(root) / 'owner-answers', create)


def recorded(opened):
    """Every answer of the delivery, each checked against its approved request or its recorded decision."""
    path = folder(opened['delivery_root'])
    events = _ledger.events(path, parse_owner_answer, Failure(
        'invalid_answers', "The ledger of the owner's answers is damaged; reconcile it before asking again"))
    decisions = None
    for event in events:
        if 'decision' in event:
            decisions = read_brief(Path(opened['ticket_run']))[0].get('decisions', []) if decisions is None else decisions
            check_decided_answer(event, decisions)
        else:
            check_owner_answer(event, _request(path, event.get('request')))
    return events


def _request(path, key):
    source = path / 'requests' / f'{component(str(key))}.json'
    if not source.is_file():
        raise Failure('invalid_answer', 'Use the request that review answer-request returned, unchanged')
    raw = _durable._read(source, private=True)
    check_answer_request(hashlib.sha256(raw).hexdigest(), key)
    return parse_answer_request(raw)


def _where(data):
    return f"{data['repository']}, which is {'public' if data['public'] else 'private'}" if data.get('repository') else 'a Tech Debt ticket'


def _form(data, key):
    def row(label, text):
        return f'<p>{label}: {escape(str(text))}</p>'
    about = {
        'rounds': lambda: row('Review rounds that ended without approval', f"{data['count']} of {data['allowed']}")
        + row('Your answer', f"{data['rounds']} more review round(s) for this decision"),
        'item': lambda: row('Item', f"{data['item']}, {data['title']}") + row('Question', data['question']) + row('Your answer', data['answer']),
        'leftover': lambda: row('Item', f"{data['item']} [{data['state']}], {data['title']}") + row('What was found', data['question'])
        + row('Where it goes', data['goes']) + ''.join(row('What was merged differs from what was closed', line) for line in data.get('differences', ()))
        + (row(f"The issue, in {_where(data)}", data['text'][0]) if data.get('text') else '')
        + ''.join(f'<p>{escape(line)}</p>' for line in data.get('text', ('', ''))[1].splitlines() if line.strip()),
        'look': lambda: row('The checker of the last look has no attempt left', 'you can renew it instead')
        + row('Your answer', 'close this ticket without it, and give each open item its end one by one'),
    }[data['kind']]()
    offered = data.get('delegate')
    form = (f"<form><p>Review request {key}</p><p>{data['ticket']} / {data['gate']}/{data['scope']}, run {data['run']}</p>{about}"
            '<p>This approves no review: the next ruling judges the work against it.</p>'
            '<fieldset><legend>Is this your answer?</legend>'
            f'<label><input type="radio" name="{ANSWER_FIELD}" value="deny" checked>No, not this</label>'
            f'<label><input type="radio" name="{ANSWER_FIELD}" value="approve">{APPROVE_ANSWER}</label></fieldset></form>')
    return with_delegate(form, offered, field=ANSWER_FIELD, label=APPROVE_ANSWER, limits=data['kind'] in ('item', 'leftover'))


def _state(opened, brief, owner, subject, decision):
    """What a request binds, and must still hold when the answer is applied."""
    rows = _checked.history(opened, brief, decision=decision)[0]
    seen = [[row['round'], [item['sha256'] for item in row['verdicts']], [item['sha256'] for item in row['rulings']]] for row in rows]
    return dict(subject, run=opened['run'], ticket=opened['ticket'], delivery_root=opened['delivery_root'],
                gate=decision[0], scope=decision[1], history=hashlib.sha256(_ledger.encode(seen)).hexdigest(),
                answers=len(recorded(opened)),
                session=str(_approval.session(_runtime.snapshot(), owner, Path(opened['planning_root']))))


def _subject(opened, brief, args):
    """(the subject, its decision) of the request these arguments make."""
    if getattr(args, 'leftover', None):
        from .leftover import owner_subject
        return owner_subject(opened, brief, args.leftover, args.goes)
    if args.without_last_look:
        return _without_look(opened, brief)
    link = str(Path(args.round_file or '').absolute())
    if link not in brief['rounds']:
        raise Failure('invalid_answer', "Name the decision's round file")
    fields = _checked.ledger(link, Path(opened['delivery_root']), opened)
    decision = fields['gate'], fields['scope']
    subject = (_rounds(opened, brief, decision, link, args.rounds) if args.rounds is not None else
               item_subject(_checked.latest_answer(opened, brief, *decision), link, args.item, _read_body(args.answer)))
    return dict(subject, round=link), decision


def _rounds(opened, brief, decision, link, rounds):
    rows = _checked.history(opened, brief, decision=decision)[0]
    return rounds_subject(_checked.latest_answer(opened, brief, *decision), _checked.before(opened, brief, *decision),
                          rows[-1]['round'] if rows else None, link, rounds)


def _data_risk(opened, brief, data):
    """Whether private data, security or lost data is at stake in what is asked."""
    if data['kind'] == 'leftover':
        from .leftover import found_now
        return find_leftover(found_now(opened, brief, asking=data['item']), data['item'])['item']['data_risk']
    if data['kind'] != 'item':
        return False
    ruling = _checked.latest_answer(opened, brief, data['gate'], data['scope'])['row']['rulings'][-1]
    return next(item['data_risk'] for item in ruling['items'] if item['id'] == data['item'])


def _without_look(opened, brief):
    from . import _last_look
    return look_waiver(_last_look.status(opened, brief, False)), (LAST_LOOK, _last_look.SCOPE)


def _again(opened, brief, data):
    """The same request made of the current state."""
    if data['kind'] == 'leftover':
        from .leftover import owner_subject
        return owner_subject(opened, brief, data['item'], data['goes'])
    if data['kind'] == 'look':
        return _without_look(opened, brief)
    decision = data['gate'], data['scope']
    subject = (_rounds(opened, brief, decision, data['round'], data['rounds']) if data['kind'] == 'rounds' else
               item_subject(_checked.latest_answer(opened, brief, *decision), data['round'], data['item'], data['answer']))
    return dict(subject, round=data['round']), decision


def _scheduled(args, owner):
    opened = layout('open', str(Path(args.record).absolute()))
    if opened['factory_run'] != owner['factory_run'] or opened['planning_root'] != str(args.root):
        raise Failure('answer_held', 'Use the current scheduled delivery in its planning checkout')
    return opened


def _brief(opened):
    brief, _ = read_brief(Path(opened['ticket_run']))
    validate_history(brief)
    return brief


def request(args):
    if (args.item is None) != (args.answer is None) or (args.leftover is None) != (args.goes is None) or (
            sum(value is not None for value in (args.rounds, args.item, args.leftover, args.without_last_look or None)) != 1):
        raise Failure('usage', 'Ask for --rounds N, for --item ID with --answer FILE, for --leftover ID with --goes WHERE, or for '
                               '--without-last-look')
    with _ownership(args.root) as (owner, _, _):
        opened = _scheduled(args, owner)
        root = Path(opened['delivery_root'])
        with locked(Path(opened['record']).parent), locked(root):
            brief = _brief(opened)
            state = _state(opened, brief, owner, *_subject(opened, brief, args))
            state.update(nonce=secrets.token_hex(16), offset=Path(state['session']).stat().st_size)
            offered, alone = _delegations.offering(opened['planning_root'], lambda: _permissions.delivery_project(opened),
                                                   lambda: delegable_answer(state, _data_risk(opened, brief, state), recorded(opened)))
            state.update(offered)
            raw = _ledger.encode(state)
            key = hashlib.sha256(raw).hexdigest()
            _durable._publish(_durable._private(folder(root, create=True) / 'requests', True) / f'{key}.json', raw)
            return dict(request=key, form=_form(state, key), **alone)


def apply(args):
    with _ownership(args.root) as (owner, _, _):
        opened = _scheduled(args, owner)
        root = Path(opened['delivery_root'])
        with locked(Path(opened['record']).parent), locked(root):
            events = recorded(opened)
            applied = next((event for event in events if event.get('request') == args.request), None)
            if applied:
                return applied
            path = folder(root)
            data = _request(path, args.request)
            brief = _brief(opened)
            check_answer_fresh(data, _state(opened, brief, owner, *_again(opened, brief, data)))
            offered = data.get('delegate')
            with _delegations.fenced(opened['planning_root'], lambda: _permissions.delivery_project(opened), offered) as standing:
                approval = _approval.verify(Path(data['session']), _form(data, args.request), data['offset'],
                                            field=ANSWER_FIELD, label=APPROVE_ANSWER, offered=offered, standing=standing)
                event = owner_answer(data, len(events) + 1, args.request, approval)
                _ledger.append(path, event)
            return event


def form(args):
    """The exact form of a request, for a customer channel that admits only the factory's own forms."""
    with _ownership(args.root) as (owner, _, _):
        record = Path(owner['factory_run']).parent / component(args.ticket) / 'delivery.json'
        path = folder(layout('open', str(record))['delivery_root'])
        return dict(form=_form(_request(path, args.request), args.request))


def decide(args):
    """Answer an OWNER item with a decision the factory recorded under the owner's permission `decide`."""
    from . import _permissions
    from .decision import adr_bytes, require_complete
    from .run import _brief_owner
    opened = layout('open', str(Path(args.record).absolute()), '--worktree', str(args.root))
    if not opened['factory_run']:
        raise Failure('permission_required', f'{_permissions.STANDALONE}: ask them for the answer')
    root, link = Path(opened['delivery_root']), str(Path(args.round_file).absolute())
    with locked(Path(opened['record']).parent), locked(root), _permissions.fence(
            opened['planning_root'], _permissions.project_of(opened), lambda: _permissions.pinned(opened, 'decide')):
        brief = _brief(opened)
        _brief_owner(opened, brief)
        if link not in brief['rounds']:
            raise Failure('invalid_answer', "Name the decision's round file")
        fields = _checked.ledger(link, root, opened)
        entry = next((entry for entry in in_force(brief.get('decisions', [])) if entry['number'] == args.decision), None)
        if entry:
            require_complete(opened, [entry])
        text = (adr_bytes(opened['worktree'], entry['adr']) or b'').decode('utf-8', 'replace') if entry else ''
        found = decided_item(_checked.latest_answer(opened, brief, fields['gate'], fields['scope']), link, args.item, entry,
                             text)
        answers = recorded(opened)
        event = dict(found, gate=fields['gate'], scope=fields['scope'], round=link, schema=1, sequence=len(answers) + 1)
        require_not_the_owners(event, entry, answers)
        _ledger.append(folder(root, create=True), event)
        return result(event, judgment_required=(
            'Only an implementation decision is answered this way, never what the owner wants built.',))


def register(actions):
    action = actions.add_parser('answer-request', help="ask the owner about a checked decision, with the factory's form")
    action.add_argument('record', type=Path)
    action.add_argument('round_file', nargs='?')
    action.add_argument('--rounds', type=int, metavar='N', help='grant this many more review rounds at the limit')
    action.add_argument('--item', metavar='ID', help='an OWNER item of the last ruling')
    action.add_argument('--answer', type=Path, metavar='FILE', help="the owner's answer to that item, in their words")
    action.add_argument('--leftover', metavar='ID', help='an open item whose place the owner decides')
    action.add_argument('--goes', metavar='WHERE', help="'issue', the place where the owner keeps it, and after a last look also 'fix' (now), "
                                                        "the URL of the issue that covers it, or 'fixed: HOW' when something else was merged")
    action.add_argument('--without-last-look', action='store_true', help='let the ticket close without it, once its checker has no attempt left')
    action.set_defaults(handler=request)
    action = actions.add_parser('answer-apply', help="record the owner's answer to a request")
    action.add_argument('record', type=Path)
    action.add_argument('--request', required=True)
    action.set_defaults(handler=apply)
    action = actions.add_parser('answer-form')
    action.add_argument('ticket')
    action.add_argument('--request', required=True)
    action.set_defaults(handler=form)
    action = actions.add_parser('answer-decide', help='answer an OWNER item with a recorded decision')
    action.add_argument('record', type=Path)
    action.add_argument('round_file')
    action.add_argument('--item', required=True, metavar='ID')
    action.add_argument('--decision', type=int, required=True, metavar='N')
    action.set_defaults(handler=decide)
