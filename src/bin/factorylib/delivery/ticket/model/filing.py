"""Filing what a ticket leaves behind: the pin of the rule, the text of each issue, who allows it, and what an issue holds
when it is read back (ADR-052). Pure.

The last look wrote the issues. An issue ends an item only while it holds that item's section, marker included.
"""
from datetime import datetime, timedelta
import hashlib
import json

from ....core import Failure
from ....planning import within
from ...assignment import owner_decides
from .leftovers import leftover_marker, owner_answers, public_text, require_publishable, short_title

LOOK_RULE = 1
_TIME = '%Y-%m-%dT%H:%M:%SZ'
_KIND = {'GAP': 'A missing test. The review did not find this mistake in the product.',
         'LATER': 'A problem in the product. The review judged it unlikely in practice or of little harm.',
         'UNPROVEN': 'A claim that nobody has shown. The review found neither proof nor a contradiction.'}
_SERIOUS = 'A problem that the review judged serious on the finished product.'
_HEADINGS = (('steps', 'Steps'), ('expected', 'Expected'), ('actual', 'Actual'), ('impact', 'Impact'), ('done_when', 'Done when'))


def new_look_pin(now):
    """What a new delivery pins: its leftovers get a last look, and its issues are younger than this."""
    return dict(rule=LOOK_RULE, since=now.strftime(_TIME))


def look_pin(brief):
    """The rule a delivery pinned when it was created, or None: such a one closes item by item."""
    pin = brief.get('last_look')
    if pin is not None and (not isinstance(pin, dict) or pin.get('rule') != LOOK_RULE or not isinstance(pin.get('since'), str)):
        raise Failure('invalid_brief', 'The ticket brief pins a rule for its leftovers that this factory does not know')
    return pin


def search_since(pin):
    """From when an issue can be this delivery's own. The clocks here and on GitHub can differ."""
    return (datetime.strptime(pin['since'], _TIME) - timedelta(hours=1)).strftime(_TIME)


def _section(entry, marker, roots, home):
    item = entry['item']
    lines = [f"### {public_text(' '.join(item['title'].split()), roots, home)}", _SERIOUS if item.get('serious') else _KIND[item['state']],
             public_text(item['why'], roots, home)]
    lines += [f'{label}: {public_text(item[name], roots, home)}' for name, label in (('places', 'Where'), ('fix', 'Fix')) if item[name]]
    return '\n\n'.join([*lines, marker])


def issue_text(issue, entries, marker, merge, roots, home, settled=()):
    """The issue for these items of one entry of the last look: title, body and each item's section. marker: gives an item its
    marker; merge: {reviewed, commit}, the commit that was reviewed and the one that merged it, each None where there is none.
    settled: the titles of the entry's other items, since its prose was written for all of them."""
    sections = {entry['item']['id']: _section(entry, marker(entry['item']['id']), roots, home) for entry in entries}
    seen = [f"The review saw this in `{merge['reviewed']}`."] if merge['reviewed'] else []
    seen.append(f"The change was merged with `{merge['commit']}`, which can hold more than the review saw." if merge['commit'] else
                'The change is not merged yet.')
    left_out = '; '.join(' '.join(title.split()) for title in settled)
    parts = [*([public_text(f'Not part of this issue, already settled: {left_out}.', roots, home)] if settled else []),
             public_text(issue['what'], roots, home),
             *(f'## {heading}\n\n{public_text(issue[name], roots, home)}' for name, heading in _HEADINGS if issue.get(name)),
             '## What the review left open', *sections.values(), ' '.join(seen)]
    return dict(title=short_title(public_text(issue['title'], roots, home)), body='\n\n'.join(parts) + '\n', sections=sections)


def held_items(sections, body):
    """The items whose whole section, with its marker, an issue holds. GitHub may change white space."""
    words = ' '.join(body.split())
    return [identity for identity, section in sections.items() if ' '.join(section.split()) in words]


def _basis(entry, where, changed):
    """Who allows this item's issue: 'owner' in an answer about exactly this, 'permission', or None: the owner is asked."""
    answer = entry['answer'] or {}
    if answer.get('goes') == 'issue' and answer.get('repository') == where['repository'] and (
            answer.get('public') or not where['public']) and (not changed or answer.get('merged') == changed):
        return 'owner'
    return None if changed or owner_decides(entry['item']) else 'permission'


def _allowed_by(entries, bases):
    """Who allowed an issue, as the coordinator reads it: 'owner', 'permission', or whom the owner let answer."""
    if set(bases) != {'owner'}:
        return 'permission'
    who = sorted({within(entry['answer'].get('approval')) for entry in entries})
    return 'owner' if who == ['the owner'] else ' and '.join(who)


def plan_filing(look, found, where, merge, roots, home, marker):
    """The issues still to file, as they would be sent, each with who allows it or why it waits. look: the last look that
    counts; found: its leftovers; where: {repository, public}, or None where the texts become Tech Debt tickets;
    merge: {reviewed, commit, changed}, commit None before the merge, changed whether something else than the closed content was
    merged."""
    entries, plan = {entry['item']['id']: entry for entry in found}, []
    changed = merge['commit'] if merge['changed'] else None
    for issue in look['issues']:
        left = [entries[name] for name in issue['items'] if entries[name]['end'] is None and entries[name]['goes'] != 'fix']
        if not left:
            continue
        settled = [entries[name]['item']['title'] for name in issue['items'] if entries[name] not in left]
        text = issue_text(issue, left, marker, merge, roots, home, settled)
        waits, bases = None, [_basis(entry, where or dict(repository=None, public=False), changed) for entry in left]
        asked = [entry['item']['id'] for entry, basis in zip(left, bases) if basis is None]
        if asked:
            waits = dict(code='owner_answer_required', items=asked, message='The owner decides about these first' if not changed else
                         'What was merged is not what was closed: the owner confirms each issue')
        try:
            require_publishable(text['title'], text['body'])
        except Failure as exc:
            waits = dict(code=exc.code, items=list(text['sections']), message='The text may hold a private detail, so the owner writes '
                         'the issue and names it in their answer (--goes URL)')
        plan.append(dict(text, items=list(text['sections']), goes={entry['item']['id']: entry['goes'] for entry in left},
                         issue=issue, basis='owner' if set(bases) == {'owner'} else 'permission', allowed_by=_allowed_by(left, bases),
                         waits=waits and dict(waits, answers={
                             name: owner_answers(entries[name]['item'], issue=waits['code'] == 'owner_answer_required',
                                                 repository=where is not None, changed=bool(changed)) for name in waits['items']})))
    return plan


def fixed_binding(merge):
    """What the owner's word that the merge fixed an item binds: that merge. The reviews saw all else that was merged."""
    if not merge['changed']:
        raise Failure('answer_not_due', 'Nothing else was merged than what was closed, so the merge fixed nothing the last look saw')
    return dict(merged=merge['commit'], differences=merge['differences'])


def filing_digest(plan, where, merge):
    """What the coordinator read: the texts, where they go, and what was merged."""
    data = dict(where=where, merge=merge, issues=[[row['title'], row['body']] for row in plan])
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def require_read(given, digest):
    if given != digest:
        raise Failure('filing_unread', 'Read the texts for private details first, as leftover file --check prints them, and give their '
                                       'digest with --read. They change when an item, the repository or the merge changes')


def filing_where(repository):
    """What a permission, an answer and a digest keep of a GitHub repository."""
    return repository and dict(repository=f"{repository['host']}/{repository['name']}", public=repository['public'])


def delivery_marker(opened, pin):
    """The function that gives an item of this delivery its marker."""
    return lambda identity: leftover_marker(opened['ticket'], identity, opened['run'] if pin else None)
