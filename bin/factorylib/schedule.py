"""Read-only scheduling eligibility and conflict inspection."""

from itertools import combinations
import json
from pathlib import Path

from .core import Failure, component, result


def _manifest(path):
    try:
        data = json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, UnicodeError, ValueError) as exc:
        raise Failure('invalid_manifest', 'Cannot read scheduling manifest') from exc
    if not isinstance(data, dict) or type(data.get('limit')) is not int or data['limit'] < 1 or not isinstance(data.get('tickets'), list) or not isinstance(data.get('holds'), list):
        raise Failure('invalid_manifest', 'Manifest requires a positive limit, tickets and holds')
    seen = set()
    tickets = []
    for item in data['tickets']:
        if not isinstance(item, dict):
            raise Failure('invalid_manifest', 'Ticket must be an object')
        identifier = component(item.get('id'))
        if identifier in seen:
            raise Failure('invalid_manifest', f'Duplicate ticket: {identifier}')
        seen.add(identifier)
        if (not isinstance(item.get('status'), str) or not item['status'].strip() or
                'queue' not in item or (item['queue'] is not None and not isinstance(item['queue'], str)) or
                any(type(item.get(key)) is not bool for key in ('confirmed', 'planning_verified', 'active', 'pi_authorized')) or
                any(not isinstance(item.get(key), list) for key in ('dependencies', 'writes', 'effects'))):
            raise Failure('invalid_manifest', f'Incomplete ticket: {identifier}')
        deps = set()
        for dep in item['dependencies']:
            if not isinstance(dep, dict) or type(dep.get('verified')) is not bool:
                raise Failure('invalid_manifest', f'Invalid dependency: {identifier}')
            dep_id = component(dep.get('id'))
            if dep_id in deps or dep_id == identifier:
                raise Failure('invalid_manifest', f'Duplicate or self dependency: {identifier}')
            deps.add(dep_id)
        writes = []
        unknown_path = False
        for value in item['writes']:
            if not isinstance(value, str) or not value.strip() or any(c in value for c in '*?[]') or not Path(value).is_absolute():
                unknown_path = True
                continue
            try:
                writes.append(Path(value).resolve())
            except (OSError, RuntimeError, ValueError):
                unknown_path = True
        effects, unknown_effects = _effects(item['effects'])
        tickets.append((item, writes, effects, unknown_path, unknown_effects))
    holds = []
    attempts = set()
    for item in data['holds']:
        if not isinstance(item, dict) or not isinstance(item.get('effects'), list) or item.get('state') not in ('unknown', 'resolved'):
            raise Failure('invalid_manifest', 'Invalid external effect hold')
        attempt = component(item.get('attempt'))
        if attempt in attempts:
            raise Failure('invalid_manifest', f'Duplicate hold attempt: {attempt}')
        attempts.add(attempt)
        effects, unknown = _effects(item['effects'])
        if item['state'] == 'unknown':
            holds.append((attempt, effects, unknown or not effects))
    return data['limit'], tickets, holds


def _effects(values):
    effects = set()
    unknown = False
    for value in values:
        if not isinstance(value, str) or not value.strip() or value.strip().lower() in ('unknown', '*'):
            unknown = True
        else:
            effects.add(value.strip())
    return effects, unknown


def _conflict(left, right):
    _, paths_a, effects_a, unknown_path_a, unknown_effect_a = left
    _, paths_b, effects_b, unknown_path_b, unknown_effect_b = right
    reasons = []
    if unknown_path_a or unknown_path_b:
        reasons.append('unknown write scope')
    elif any(a == b or a in b.parents or b in a.parents for a in paths_a for b in paths_b):
        reasons.append('overlapping write paths')
    if unknown_effect_a or unknown_effect_b:
        reasons.append('unknown effect scope')
    elif effects_a & effects_b:
        reasons.append('overlapping effects: ' + ', '.join(sorted(effects_a & effects_b)))
    return reasons


def inspect(args):
    limit, tickets, holds = _manifest(args.manifest)
    if getattr(args, 'limit', None) is not None:
        if args.limit < 1:
            raise Failure('invalid_limit', 'Concurrency limit must be positive')
        limit = min(limit, args.limit)
    active = [ticket for ticket in tickets if ticket[0]['active']]
    by_id = {ticket[0]['id']: ticket[0] for ticket in tickets}
    available = max(0, limit - len(active))
    held = {}
    eligible = []
    conflicts = []
    for left, right in combinations(tickets, 2):
        reasons = _conflict(left, right)
        if reasons:
            conflicts.append({'tickets': [left[0]['id'], right[0]['id']], 'reasons': reasons})
    for ticket in tickets:
        item, paths, effects, unknown_path, unknown_effects = ticket
        identifier = item['id']
        reasons = []
        if item['active']:
            reasons.append('already active')
        elif available == 0:
            reasons.append('no available slots')
        if item['status'] != 'Ready':
            reasons.append('ticket is not Ready')
        if not item['confirmed']:
            reasons.append('intake is not confirmed')
        if not item['planning_verified']:
            reasons.append('planning is not verified')
        for dep in item['dependencies']:
            if not dep['verified']:
                reasons.append(f"dependency not verified: {dep['id']}")
            dependency = by_id.get(dep['id'])
            if dependency and (dependency['status'] != 'Done' or dependency['active']):
                reasons.append(f"dependency not complete or still active: {dep['id']}")
        if ('-PI-' in identifier or item['queue'] in ('PI', 'process-improvement')) and not item['pi_authorized']:
            reasons.append('process improvement requires explicit authorization')
        if unknown_path:
            reasons.append('unknown write scope')
        if unknown_effects:
            reasons.append('unknown effect scope')
        for attempt, held_effects, unknown in holds:
            if unknown or unknown_effects or effects & held_effects:
                reasons.append(f'unresolved external effect hold: {attempt}')
        for other in active:
            if other is not ticket:
                for reason in _conflict(ticket, other):
                    reasons.append(f"active {other[0]['id']}: {reason}")
        if reasons:
            held[identifier] = reasons
        else:
            eligible.append(identifier)
    return result({'limit': limit, 'active': [t[0]['id'] for t in active], 'available_slots': available,
                   'eligible': eligible, 'held': held, 'conflicts': conflicts},
                  judgment_required=('Verify scope, dependency evidence, authorization, external holds and business priority independently.',))


def check(args):
    report = inspect(args)
    data = report['data']
    selected = args.ticket
    violations = []
    if len(selected) != len(set(selected)):
        violations.append({'code': 'duplicate_selection', 'message': 'Ticket IDs must be distinct'})
    if len(selected) > data['available_slots']:
        violations.append({'code': 'capacity_exceeded', 'message': 'Selected tickets exceed available slots'})
    for identifier in dict.fromkeys(selected):
        if identifier not in data['eligible']:
            reasons = data['held'].get(identifier, ['ticket is not in the manifest'])
            violations.append({'code': 'ticket_not_eligible', 'message': f"{identifier}: {'; '.join(reasons)}"})
    chosen = set(selected)
    for conflict in data['conflicts']:
        if set(conflict['tickets']) <= chosen:
            violations.append({'code': 'ticket_conflict', 'message': f"{', '.join(conflict['tickets'])}: {'; '.join(conflict['reasons'])}"})
    data['selected'] = selected
    return result(data, judgment_required=report['judgment_required'], violations=violations)


def register(parser):
    actions = parser.add_subparsers(required=True)
    for name in ('inspect', 'candidates', 'conflicts'):
        action = actions.add_parser(name)
        action.add_argument('manifest')
        if name in ('inspect', 'candidates'):
            action.add_argument('--limit', type=int)
        action.set_defaults(handler=inspect)
    action = actions.add_parser('check')
    action.add_argument('manifest')
    action.add_argument('--ticket', action='append', required=True)
    action.set_defaults(handler=check)
