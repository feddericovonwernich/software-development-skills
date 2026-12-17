"""Rounds and the delivery route."""
import re

from ....core import Failure
from .paths import ancestor_name, gate_folder

ROUTE_FLAGS = ('checklist', 'staged', 'docs_required', 'replay_required')


def renewal_boundary(event):
    """Where evidence after a renewal starts: reports at a round boundary precede the next round."""
    # Legacy renewals cannot establish that a tied report came later.
    if 'after_reports' in event:
        return event['after_rounds'], 0, event['after_reports']
    return event['after_rounds'], 1


def validate_history(brief):
    """Refuse an invalid route, renewal or report history in a ticket brief; return its frozen approvals by round."""
    rounds = brief.get('rounds')
    routes, renewals = brief.get('routes'), brief.get('renewals')
    if (not isinstance(rounds, list) or not isinstance(routes, list) or not isinstance(renewals, list)
            or not isinstance(brief.get('owner'), str) or not brief['owner'].strip()):
        raise Failure('invalid_route', 'Missing delivery owner or routing history')
    if any(not isinstance(link, str) for link in rounds) or (not routes and any(
            gate_folder(link) != 'inputs' for link in rounds)):
        raise Failure('invalid_route', 'Missing route for registered rounds')
    flags = ROUTE_FLAGS
    for events, keys in ((routes, flags), (renewals, ('architecture_drift', 'test_correction'))):
        boundary = 0
        for event in events:
            if (not isinstance(event, dict) or type(event.get('after_rounds')) is not int
                    or not boundary <= event['after_rounds'] <= len(rounds)
                    or not isinstance(event.get('reason'), str) or not event['reason'].strip()
                    or any(type(event.get(k)) is not bool for k in keys)):
                raise Failure('invalid_route', 'Invalid route or renewal event')
            boundary = event['after_rounds']

    reports = brief.get('reports', [])
    if not isinstance(reports, list):
        raise Failure('invalid_report', 'Invalid report history')
    positions = []
    for report in reports:
        position = report.get('after_rounds', 0) if isinstance(report, dict) else None
        if type(position) is not int or not (positions[-1] if positions else 0) <= position <= len(rounds):
            raise Failure('invalid_report', 'Invalid report round history')
        positions.append(position)
    count = 0
    for event in renewals:
        if 'after_reports' not in event:
            continue
        n = event['after_reports']
        if (type(n) is not int or not count <= n <= len(reports)
                or n and positions[n - 1] > event['after_rounds']
                or n < len(reports) and positions[n] < event['after_rounds']):
            raise Failure('invalid_route', 'Invalid renewal report boundary')
        count = n

    frozen = {}

    def check_reference(ref, boundary):
        if (not isinstance(ref, dict) or not isinstance(ref.get('path'), str)
                or ref['path'] not in rounds[:boundary]
                or not isinstance(ref.get('verdicts'), list) or not ref['verdicts']
                or any(not isinstance(v, str) or not re.fullmatch('[0-9a-f]{64}', v)
                       for v in [ref.get('binding'), *ref['verdicts']])):
            raise Failure('invalid_route', 'Invalid renewal approval reference')
        if frozen.setdefault(ref['path'], ref) != ref:
            raise Failure('invalid_route', 'Conflicting frozen approvals')

    previous = {}
    for event in routes:
        predecessor = event.get('predecessor')
        if ('predecessor' in event and (predecessor not in ('present', 'absent') or event['checklist'])
                or predecessor == 'absent' and not event['staged']
                or 'predecessor' in previous and 'predecessor' not in event
                or previous.get('predecessor') == 'absent' and predecessor != 'absent'):
            raise Failure('invalid_route', 'Invalid or lost predecessor assessment')
        if (event.get('mode') not in ('light', 'full')
                or (event['staged'] or event['docs_required']) and (event['mode'] != 'full' or event['checklist'])
                or previous and (previous['checklist'] != event['checklist']
                                 or previous['mode'] == 'full' and event['mode'] != 'full'
                                 or any(previous[k] and not event[k] for k in flags[1:]))):
            raise Failure('invalid_route', 'Invalid delivery route or downgrade')
        replacements = event.get('replacements', {})
        if not isinstance(replacements, dict):
            raise Failure('invalid_route', 'Invalid route replacements')
        for link, ref in replacements.items():
            if not isinstance(link, str) or link not in rounds[:event['after_rounds']]:
                raise Failure('invalid_route', 'Invalid superseded decision')
            check_reference(ref, event['after_rounds'])
        previous = event
    for event in renewals:
        if (not routes or not (event['architecture_drift'] or event['test_correction'])
                or not isinstance(event.get('decisions'), list) or not event['decisions']):
            raise Failure('invalid_route', 'Missing renewal decisions')
        scope = event.get('correction_scope')
        if event['test_correction']:
            if not isinstance(scope, str) or not re.fullmatch(r'ticket|plan|slice-[0-9]{2,6}', scope):
                raise Failure('invalid_route', 'Missing or invalid correction scope')
        elif scope is not None:
            raise Failure('invalid_route', 'Unexpected correction scope')
        for ref in event['decisions']:
            check_reference(ref, event['after_rounds'])
        if event['test_correction']:
            index = int(event['architecture_drift'])
            if len(event['decisions']) <= index:
                raise Failure('invalid_route', 'Missing affected approval')
            link = event['decisions'][index]['path']
            if not (ancestor_name(link, 2) in ('tests', 'final') if scope == 'ticket' else
                    ancestor_name(link, 2) == scope and ancestor_name(link, 3) == 'tests'):
                raise Failure('invalid_route', 'Correction scope differs from frozen decision')
    return frozen


def route_change(brief, mode, checklist, reason, *, factory_run, predecessor=None,
                 staged=False, docs_required=False, replay_required=False, replacements=None):
    """The route event a routing request appends to the brief, or None when the active route already holds.

    Routing can escalate, never silently drop a decision or change ticket kind. replacements(previous)
    freezes the approvals a mode or staging change would drop; it is called only when renewals exist.
    """
    planning = brief.get('planning')
    if planning:
        if checklist != (planning['role'] == 'Integration checklist'):
            raise Failure('invalid_route', 'Checklist routing must match the planning ticket role')
        replay_required |= planning['replay_required']
    history = brief['routes']
    previous = history[-1] if history else {}
    if predecessor == 'absent':
        mode, staged = 'full', True
    predecessor = predecessor or previous.get('predecessor')
    if checklist and predecessor:
        raise Failure('invalid_route', 'Checklist verification has no implementation predecessor')
    if previous.get('predecessor') == 'absent' and predecessor != 'absent':
        raise Failure('invalid_route', 'Cannot reverse an absent predecessor assessment')
    # Legacy runs with production rounds keep their history; inputs alone are preflight.
    if not checklist and (planning or factory_run) and not predecessor and all(
            gate_folder(link) == 'inputs' for link in brief['rounds']):
        raise Failure('invalid_route', 'Before production use run route with --predecessor present or absent')
    if (previous and (previous['checklist'] != checklist or
                      (previous['mode'] == 'full' and mode != 'full'))):
        raise Failure('invalid_route', 'Cannot downgrade delivery or switch checklist ownership')
    current = {'mode': mode, 'checklist': checklist,
               'staged': staged or previous.get('staged', False),
               'docs_required': docs_required or previous.get('docs_required', False),
               'replay_required': replay_required or previous.get('replay_required', False)}
    if predecessor:
        current['predecessor'] = predecessor
    if (current['staged'] or current['docs_required']) and (mode != 'full' or checklist):
        raise Failure('invalid_route', 'Staging and documentation require full implementation')
    if not any(previous.get(k) != v for k, v in current.items()):
        return None
    change = {**current, 'reason': reason, 'after_rounds': len(brief['rounds'])}
    if previous and brief['renewals'] and (previous['mode'], previous['staged']) != (mode, current['staged']):
        change['replacements'] = replacements(previous)
    return change


def accepted_inputs(fields):
    """What a round's review accepted: its binding and the digests of its accepted verdicts, in ledger order."""
    return {'binding': fields['binding'],
            'verdicts': [item['outcome_sha256'] for item in fields['assignments'] if item.get('outcome_sha256')]}


def check_ordinal(latest, fields):
    """Refuse a round number that does not increase within its gate and scope; record it in latest."""
    key = fields['gate'], fields['scope']
    if fields['round'] <= latest.get(key, 0):
        raise Failure('invalid_round', 'Round numbers must increase within each gate and scope')
    latest[key] = fields['round']


def historical_inputs(ref, current):
    """Whether a retained reference is an earlier snapshot of a round's accepted inputs.

    Late acceptances can insert digests anywhere in assignment order.
    """
    accepted = iter(current['verdicts'])
    return (ref.keys() == current.keys() and ref['binding'] == current['binding']
            and all(v in accepted for v in ref['verdicts']))


def record_decision(prior, frozen, link, fields):
    """Refuse a round whose prerequisites or frozen approval differ from the rounds before it; record it in prior.

    A snapshot can predate later acceptances, but cannot invent or reorder verdicts.
    """
    if 'manifest' not in fields:
        if link in frozen:
            raise Failure('invalid_round', 'Frozen decision lacks a manifest')
        return
    refs = fields['prerequisites']
    if refs.keys() != prior.keys():
        raise Failure('invalid_round', 'Prerequisites must reference the preceding review rounds')
    for path, ref in refs.items():
        if not historical_inputs(ref, prior[path]):
            raise Failure('invalid_round', 'Prerequisite differs from retained review inputs')
    inputs = accepted_inputs(fields)
    if link in frozen and frozen[link] != {'path': link, **inputs}:
        raise Failure('invalid_round', 'Frozen approval changed')
    prior[link] = inputs


def check_round_request(binding, decision, *, manifest, draft):
    """Refuse a round request that mixes its sources, or whose binding or decision is malformed."""
    if manifest and draft:
        raise Failure('invalid_manifest', 'Use either a draft or a retained manifest, not both')
    if binding is not None and not re.fullmatch(r'[0-9a-f]{64}', binding):
        raise Failure('invalid_binding', 'Binding must be a lowercase SHA-256 digest')
    if not decision.strip():
        raise Failure('invalid_decision', 'A decision is required')


def check_checklist_round(gate):
    """Refuse checklist work outside the final gate."""
    if gate != 'final':
        raise Failure('invalid_round', 'Checklist work requires the final gate')


def check_brief_record(brief, record):
    """Refuse a brief that does not belong to the delivery record or lacks its round list."""
    if brief.get('record') != record or not isinstance(brief.get('rounds'), list):
        raise Failure('invalid_brief', 'Brief does not match the delivery record')


def check_unregistered(rounds, link):
    """Refuse to register a round twice."""
    if link in rounds:
        raise Failure('round_exists', 'Round is already registered')


def admit_round(gate, scope, mode, checklist, *, retained, brief):
    """Refuse a round whose gate and scope the delivery mode or the recorded route does not allow.

    retained says whether the round binds a retained or derived review manifest.
    """
    if gate == 'inputs':
        if retained or scope != 'ticket':
            raise Failure('invalid_route', 'Inputs are for preflight evidence capture only')
        return
    if (gate not in ('architecture', 'tests', 'code', 'documentation', 'final') or
            (gate == 'final') != (mode == 'light' or checklist) or
            (scope != 'ticket' and not (
                (gate == 'tests' and scope == 'plan') or
                (gate == 'code' and scope == 'cumulative') or
                (gate in ('tests', 'code') and scope.startswith('slice-'))))):
        raise Failure('invalid_route', 'Gate or scope does not match delivery mode')
    if (scope != 'ticket' and brief.get('routes') and not brief['routes'][-1]['staged']
            and any(gate_folder(link) in ('tests', 'code') for link in brief['rounds'])):
        raise Failure('invalid_route', 'Record the switch from whole-ticket work with run route --staged')


def check_staged_scope(active, gate, scope):
    """Refuse whole-ticket test or code rounds on a staged route."""
    if active['staged'] and scope == 'ticket' and gate in ('tests', 'code'):
        raise Failure('invalid_route', 'Use the staged plan, slice and cumulative decisions')


def check_planned_slice(scope, plan):
    """Refuse a slice the approved plan does not list."""
    if scope not in plan['inspection']['inputs']['slices']:
        raise Failure('invalid_gate', 'Slice not in approved plan')
