"""GateRound decisions. Pure: round ledgers, route history, bindings and observations in; decisions out.

Rounds and their numbering, the delivery route that orders the gates, review bindings, reviewer seats
and their independence, approval, the staged proof and the routes that fill a contextual seat.

The resolver observes the series (the original contextual host, its runtime and its settlement) and
asks contextual_route; a dispatch for the seat is then checked against the route with admit_contextual.

Where a decision needs an observation only on some paths (a round's verdicts, a commit, a checkout
entry), the caller passes a function that observes it, so the model asks for it exactly when and in
the order the rule does.
"""
import hashlib
import json
import re

from ...core import Failure
from ..assignment import LANES, REVIEW_LANES, REVIEW_SEATS

REVIEWERS = set.union(*REVIEW_SEATS.values())

# What a reviewer may decide.
VERDICTS = ('APPROVED', 'REQUEST_CHANGES', 'BLOCKED')


def contextual_route(previous, authority, runtime, instance):
    """The legal route for the next contextual assignment after `previous`, the last one in the series.

    authority is the writer classification of the previous dispatch, runtime its pane state (settled,
    working, blocked, ...) and instance whether its process is live. Returns dict(action, reason) with,
    for routes that start a review, the writer it needs ('original' or 'fresh') and the round ('later'
    for a continuation, which must not reuse the previous round).
    """
    if authority == 'held':
        if runtime in ('working', 'blocked') and instance == 'live':
            return dict(action='wait', reason='The original contextual reviewer is busy')
        return dict(action='hold', reason='Reconcile conflicting or unavailable reviewer identity and runtime')
    if runtime == 'settled' and 'retirement_digest' not in previous:
        return dict(action='continue', writer='original', round='later', reason='Verified the settled contextual session')
    if 'retirement_digest' in previous:
        return dict(action='replace', writer='fresh', restart_reason='retired',
                    reason='Unpublished reviewer execution explicitly retired')
    if authority == 'legacy_unknown':
        return dict(action='request_decision', writer='fresh',
                    reason='Confirm inactivity of the historical reviewer on another boot')
    return dict(action='replace', writer='fresh', restart_reason='pane_lost', reason=f'Previous reviewer absent ({authority})')


def admit_contextual(route, target, previous, *, names, round_number, assignment, invalid):
    """Hold a dispatch the route cannot accept: dict(action='hold', ...), or None when it may proceed.

    round_number and assignment identify the previous contextual assignment; names are the writers
    already used in the series.
    """
    if route['action'] == 'continue':
        if invalid or target.get('model') or target['round'] <= round_number or target['assignment'] == assignment:
            return dict(action='hold', reason='The live reviewer cannot receive this assignment; reconcile its host')
        if target['writer'] != previous['predecessor_name']:
            return dict(action='hold', required_action='continue', reason='Settle this dispatch as never launched '
                        'and prepare another attempt with the original contextual writer')
    elif route.get('writer') == 'fresh' and target['writer'] in names:
        return dict(action='hold', required_action='replace', reason='Settle this dispatch as never launched '
                    'and prepare another attempt with a fresh contextual writer')
    return None


def latest_seats(assignments):
    """The latest assignment of each role in a round's ledger, by attempt."""
    latest = {}
    for item in assignments:
        role = item['role']
        if role not in latest or item['attempt'] > latest[role]['attempt']:
            latest[role] = item
    return latest


# Moved from cli/handoff.py, cli/artifact.py and cli/evidence.py: is a round record the pinned, well-formed one?

def _sha256(value):
    return isinstance(value, str) and len(value) == 64 and all(c in '0123456789abcdef' for c in value)


def round_shape_valid(fields):
    """Whether a round record names its gate and scope and a positive ordinal."""
    return (isinstance(fields.get('gate'), str) and isinstance(fields.get('scope'), str)
            and type(fields.get('round')) is int and fields['round'] >= 1)


def round_pinned(fields, link, expected, opened):
    """Whether a round record sits at its pinned path for the pinned run and ticket, with a ledger, mode, decision and binding."""
    return not (link != expected['round'] or fields['run'] != opened['run'] or
                fields['ticket'] != opened['ticket'] or not isinstance(fields['assignments'], list) or
                fields.get('mode') not in ('light', 'full') or
                not isinstance(fields.get('decision'), str) or not fields['decision'].strip() or
                not _sha256(fields.get('binding')))


def accepted_digests_valid(assignments):
    """Whether every ledger entry is a mapping whose accepted outcome digest, if any, is a SHA-256."""
    return not any(not isinstance(item, dict) or ('outcome_sha256' in item and not _sha256(item['outcome_sha256']))
                   for item in assignments)


def round_matches(fields, record, run, ticket, gate, scope, number):
    """Whether a round record is the pinned one: record, run, ticket, gate, scope (ticket or cumulative when unscoped) and ordinal."""
    actual = fields.get('scope')
    return not (fields.get('record') != record or fields.get('run') != run or fields.get('ticket') != ticket
                or fields.get('gate') != gate or (scope is not None and actual != scope)
                or (scope is None and actual not in ('ticket', 'cumulative')) or fields.get('round') != number)
# Paths, as PurePosixPath reads them, without importing pathlib.

def _split(path):
    if not isinstance(path, str):
        raise TypeError(f'expected a str path, not {type(path).__name__}')
    root = '//' if path.startswith('//') and not path.startswith('///') else '/' if path.startswith('/') else ''
    return root, [part for part in path.split('/') if part and part != '.']


def posix_path(path):
    """The normal form of a POSIX path: two paths name the same file exactly when these are equal."""
    root, parts = _split(path)
    return root + '/'.join(parts) or '.'


def ancestor_name(path, depth):
    """The name of the depth-th parent of a path (Path(path).parent.parent.name for depth 2)."""
    _, parts = _split(path)
    return parts[-depth - 1] if len(parts) > depth else ''


def gate_folder(link):
    """The gate folder a round link sits in."""
    return ancestor_name(link, 2)


# Rounds and the delivery route (moved from cli/round.py).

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


# Review bindings (moved from cli/binding.py).

BINDING_CATEGORIES = ('requirements', 'artifact', 'evidence')
MANIFEST_KEYS = set(BINDING_CATEGORIES) | {'revision', 'baseline_revision', 'snapshot', 'producers', 'slices', 'proof',
                                           'technical_artifact'}


def is_digest(value):
    """Whether a value is a lowercase SHA-256 digest."""
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def binding_digest(inputs):
    """The binding of a review: the SHA-256 of its canonical inputs."""
    encoded = json.dumps(inputs, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def manifest_shape_valid(manifest):
    """Whether a binding manifest is a mapping with the three ordered categories and only known keys."""
    return isinstance(manifest, dict) and set(BINDING_CATEGORIES) <= set(manifest) and not set(manifest) - MANIFEST_KEYS


def check_draft_manifest(manifest, draft):
    """Refuse producers in a draft: the factory derives the accepted originals."""
    if draft and manifest is not None and 'producers' in manifest:
        raise Failure('invalid_manifest', 'Omit producers; the factory derives the accepted originals')


def valid_revision(value):
    """Whether a manifest revision names a commit or a snapshot digest."""
    return isinstance(value, str) and bool(re.fullmatch(r"[0-9a-f]{40}(?:[0-9a-f]{24})?", value))


def bound_categories(manifest):
    """The manifest categories whose entries a binding holds, in order."""
    return (*BINDING_CATEGORIES, 'producers') if 'producers' in manifest else BINDING_CATEGORIES


def binding_entry(category, item, *, draft):
    """A manifest entry as bound, dict(path, sha256), and None; or None and the violation that refuses it.

    A draft may name a path alone, or leave its digest to the factory. Capture metadata describes the
    producing session, not the bytes being bound, and is dropped.
    """
    if draft and isinstance(item, str):
        item = {'path': item, 'sha256': None}
    if (category != 'producers' and isinstance(item, dict)
            and item.keys() == {'path', 'sha256', 'factoryBuild', 'factorySourceRevision'}
            and isinstance(item['factoryBuild'], str) and isinstance(item['factorySourceRevision'], str)
            and re.fullmatch(r'sha256:[0-9a-f]{64}|unknown', item['factoryBuild'])
            and re.fullmatch(r'[0-9a-f]{40}|unknown', item['factorySourceRevision'])):
        item = {'path': item['path'], 'sha256': item['sha256']}
    if not isinstance(item, dict) or set(item) != {"path", "sha256"}:
        return None, {"code": "invalid_manifest", "message": f"Invalid {category} entry"}
    relative, digest = item["path"], item["sha256"]
    if not isinstance(relative, str):
        return None, {"code": "invalid_path", "message": f"Invalid {category} path"}
    if not is_digest(digest) and not (draft and digest is None):
        return None, {"code": "invalid_digest", "message": f"Invalid {category} digest for {relative!r}"}
    return item, None


def safe_relative(relative):
    """Whether a manifest path is a plain relative POSIX path that stays inside the delivery root."""
    if not isinstance(relative, str) or not relative or "\\" in relative or "\x00" in relative:
        return False
    root, parts = _split(relative)
    return not (root or '..' in parts or posix_path(relative) != relative)


def technical_artifact(path, inputs):
    """The designated technical artifact, refused unless it is a bound artifact distinct from the supporting inputs."""
    technical = next((a for a in inputs['artifact'] if a['path'] == path), None)
    if not technical or any(technical['sha256'] == item['sha256']
                            for group in ('requirements', 'evidence', 'producers') for item in inputs.get(group, [])):
        raise Failure('invalid_manifest', 'Designate a retained technical artifact distinct from supporting inputs')
    return path


def snapshot_revision(snapshot, inputs, *, observe=None):
    """The revision of a scoped checkout snapshot, refused unless each path maps to a bound artifact and Git mode.

    A draft passes observe(name), the (mode, digest) of that checkout path or None; a draft may then name
    an artifact alone, and the snapshot must match the checkout. Such entries are completed in place.
    """
    if not isinstance(snapshot, dict) or not snapshot:
        raise Failure('invalid_snapshot', 'Expected a nonempty scoped checkout path map')
    artifacts = {item['path']: item['sha256'] for item in inputs['artifact']}
    content = {}
    for name, entry in snapshot.items():
        root, parts = _split(name)
        whole = [root, *parts] if root else parts
        if (not whole or root or posix_path(name) != name or '..' in parts
                or whole[0] in ('.git', '.sdlc') or '\\' in name or '\x00' in name):
            raise Failure('invalid_snapshot', 'Unsafe snapshot checkout path')
        if observe is not None:
            actual = observe(name)
            if isinstance(entry, str) and actual:
                entry = snapshot[name] = {'artifact': entry, 'mode': actual[0]}
        if entry is None:
            content[name] = None
        elif (isinstance(entry, dict) and set(entry) == {'artifact', 'mode'} and
              entry['mode'] in ('100644', '100755') and isinstance(entry['artifact'], str) and entry['artifact'] in artifacts):
            content[name] = (entry['mode'], artifacts[entry['artifact']])
        else:
            raise Failure('invalid_snapshot', 'Map each file to a retained artifact and Git mode, or null for deletion')
        if observe is not None and actual != content[name]:
            raise Failure('invalid_snapshot', f'Checkout differs from selected snapshot: {name}')
    revision = hashlib.sha256(json.dumps(content, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    if inputs.get('revision', revision) != revision:
        raise Failure('invalid_snapshot', 'Snapshot revision does not match retained content')
    return revision


def binding_reference(fields, record, run, ticket):
    """Whether a round is a valid binding reference for this delivery: its pin, a binding and a ledger."""
    return not (fields.get("record") != record or fields.get("run") != run or fields.get("ticket") != ticket
                or not isinstance(fields.get("binding"), str) or not isinstance(fields.get("assignments"), list))


def binding_drift(report):
    """Whether a binding inspection found the inputs drifted: no binding, or an original not verified."""
    return report["binding"] is None or any(change["status"] != "verified" for change in report["changes"])


def binding_impact(previous, assignments, binding, drift):
    """Whether a round's binding changed, and the review handoffs that change affects."""
    changed = drift or binding is None or previous != binding
    affected = []
    if changed:
        for item in assignments:
            if isinstance(item, dict) and item.get("role") in REVIEW_LANES:
                affected.append({key: item.get(key) for key in
                                 ("assignment", "role", "attempt", "dispatch", "sha256", "outcome")})
    return changed, affected
