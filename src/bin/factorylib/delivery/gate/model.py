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

# The failures of a round's check that mean it is simply not approved, not that it is invalid.
UNAPPROVED = ('review_not_approved', 'review_seats', 'missing_outcome')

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


# Reviews: seats, independence, approval and the evidence a review may count (moved from cli/review.py).

def technical_digest(inputs):
    """The digest of a binding's designated technical artifact, or None."""
    return next((a['sha256'] for a in inputs['artifact'] if a['path'] == inputs.get('technical_artifact')), None)


def round_approval(check):
    """Is this gate round approved? The one answer every surface asks (ADR-011).

    A round is approved only when its whole check passes: its ledger is sound, the latest seats are
    exactly its mode's reviewers, each latest handoff is the accepted one (its outcome_sha256 is the
    latest digest), COMPLETE and APPROVED, the reviewers are distinct and independent of the round's
    producers, its evidence is retained and it is bound to its binding. Seats that say APPROVED are
    not enough.

    check() makes those observations and returns the verified round, or raises the Failure that
    refuses it. Returns dict(approved, round, failure, invalid): round is the verified round when
    approved; failure is the refusal otherwise, and invalid whether it is more than a missing or
    rejecting verdict (UNAPPROVED), for callers that refuse an invalid round instead of passing over it.
    """
    try:
        verified = check()
    except Failure as exc:
        return dict(approved=False, round=None, failure=exc, invalid=exc.code not in UNAPPROVED)
    return dict(approved=True, round=verified, failure=None, invalid=False)


def tests_correction(fields, inputs, reviews, production_evidence, fixer, history, renewals, provenance, *,
                     approved, check_writer):
    """The correction a changed test or final decision makes, or None; refused when tests changed without one.

    A rejected matrix needs a real fix, but has no approval to supersede. approved(link, fields) says
    whether an earlier round is approved; check_writer(fields, role, writer, history, correcting) refuses
    a writer that may not hold the seat.
    """
    digest = technical_digest(inputs)
    if not digest or not reviews:
        return None
    events = {ref['path']: event for event in renewals if event['test_correction'] for ref in event['decisions']}
    pending = previous = None
    for offset in reversed(range(len(reviews))):
        _, link, prior, _, _ = reviews[offset]
        if link in events:
            pending = prior, events[link]
            reviews = [review for review in reviews[offset + 1:] if review[0] >= events[link]['after_rounds']]
            break
    end, test_fixer = None, fixer
    for offset, (index, link, prior, count, prior_fixer) in enumerate(reviews):
        if pending:
            # A failed replacement is not a new approval requiring another renewal.
            old, event = pending
            candidate = {**prior, **provenance, 'production_evidence': production_evidence[:count]}
            try:
                if not renewed(old, candidate, event):
                    continue
            except Failure as exc:
                if exc.code != 'invalid_gate':
                    raise
                continue
            if fields['gate'] == 'final':
                previous = pending
            pending = None
        old_inputs = prior['inspection']['inputs']
        old_digest = technical_digest(old_inputs)
        if not old_digest:
            # A legacy rejection can be rebound without changing the retained candidate.
            following = reviews[offset + 1][2]['inspection']['inputs'] if offset + 1 < len(reviews) else inputs
            if all(old_inputs.get(k) == following.get(k) for k in ('artifact', 'revision', 'baseline_revision')):
                continue
        if old_digest == digest:
            if previous and end is None:
                end, test_fixer = count, prior_fixer
            continue
        if old_digest and approved(link, prior):
            raise Failure('invalid_gate', 'Record test correction before replacing approved tests')
        previous = prior, {'after_rounds': index + 1, 'after_reports': 0, 'correction_scope': fields['scope']}
        end, test_fixer = None, fixer
    if pending and fields['gate'] == 'final':
        previous = pending
    if not previous:
        return None
    old, event = previous
    candidate = {**fields, **provenance, 'inspection': {'inputs': inputs}, 'production_evidence': production_evidence[:end]}
    if not renewed(old, candidate, event):
        if pending:
            return None  # An incomplete renewal still fails the gate.
        raise Failure('invalid_gate', 'Changed tests require a new test fixer and fresh baseline proof')
    if fields['gate'] == 'final':
        writer, position = test_fixer
        check_writer(fields, 'fixer', writer, history[:position], True)
        return {'original': old, 'event': event, 'baseline_count': end}


def associate(record, paths, when, first_seen, revisions, baselines):
    """Record the revisions and baselines a report or outcome associates with its evidence.

    Tracks every explicit association, independently of the earliest reference. paths maps the
    posix_path of each observed evidence path to its digest.
    """
    if 'revision' not in record and not record.get('checks'):
        return
    checks = record.get('checks', [])
    candidate = {entry['sha256'] for entry in record.get('evidence', [])}
    baseline_only = set()
    for check in checks if isinstance(checks, list) else ():
        if not isinstance(check, dict) or not isinstance(check.get('evidence'), str):
            continue
        digest = paths.get(posix_path(check['evidence']))
        if not digest:
            continue
        first_seen[digest] = min(first_seen[digest], when)
        if check.get('name') == 'baseline':
            baseline_only.add(digest)
            if 'revision' in check:
                baselines.setdefault(digest, []).append(check['revision'])
        else:
            if 'revision' in check:
                revisions.setdefault(digest, []).append(check['revision'])
            if 'revision' in record:
                revisions.setdefault(digest, []).append(record['revision'])
            candidate.discard(digest)
    # The report revision covers otherwise unclassified attachments, not a
    # separately named predecessor. A combined log can have both associations.
    if 'revision' in record:
        for digest in candidate - baseline_only:
            revisions.setdefault(digest, []).append(record['revision'])


def candidate_evidence(fields, inputs, reviews, production, first_seen, boundary, revisions, baselines):
    """The bound evidence observed on the current candidate, and the part of it that counts as GREEN.

    Replay may be independent; implementation GREEN also needs producer attribution.
    """
    owned = fields.get('checklist') or fields['scope'] == 'cumulative'
    eligible = set()
    for index, _, prior, count, _ in reviews:
        before = prior['inspection']['inputs']
        if before.get('revision') != inputs.get('revision'):
            boundary = max(boundary, (index + 1, 0))
            eligible.clear()
            if not owned and count == len(production):
                raise Failure('invalid_gate', 'Changed implementation requires fresh production')
        elif count and not owned:
            # Re-reviewing an unchanged candidate need not rerun its checks.
            bound = {e['path']: e['sha256'] for e in before['evidence']}
            eligible.update((e['path'], e['sha256']) for e in production[count - 1][2]
                            if bound.get(e['path']) == e['sha256'])
    if not owned:
        eligible.update((e['path'], e['sha256']) for e in production[-1][2])
    current, green = [], []
    for entry in inputs['evidence']:
        path, digest = entry['path'], entry['sha256']
        if (first_seen[digest] >= boundary and (digest not in baselines or digest in revisions)
                and all(revision == inputs.get('revision') for revision in revisions.get(digest, ()))):
            current.append(path)
            if owned or (path, digest) in eligible:
                green.append(path)
    return current, green


def check_review_inputs(fields, brief, inputs):
    """Refuse a review not linked to its brief, or a decision review without its designated technical artifact."""
    if any(brief.get(key) != fields[key] for key in ('record', 'run', 'ticket')):
        raise Failure('invalid_brief', 'Review is not linked to its ticket brief')
    if fields['gate'] in ('architecture', 'tests', 'final') and not fields.get('checklist') and not technical_digest(inputs):
        raise Failure('invalid_gate', 'Designate the architecture handoff, plan or test diff from first review')


def executable(fields):
    """Whether a review judges executable work, whose evidence must come from the current candidate."""
    return fields['gate'] in ('final', 'code', 'tests') and fields['scope'] != 'plan'


def code_boundaries(fields, prior, before, inputs, index, boundary, test_boundary, matrices):
    """Where current code evidence may start after an earlier round, as (boundary, test_boundary).

    A changed candidate restarts it; so does a changed test matrix for this scope, even at the same
    commit. matrices holds the last technical digest seen per test scope and is updated.
    """
    if (prior['gate'] in ('code', 'final', 'tests') and prior['scope'] != 'plan'
            and before.get('revision') != inputs.get('revision')):
        boundary = index + 1
    if (prior['gate'] == 'tests' and prior['scope'] != 'plan'
            and fields['scope'] in (prior['scope'], 'cumulative')):
        # A rejected code decision may not be in the renewal list.
        # Changed assertions still invalidate GREEN at the same commit.
        scope = prior['scope']
        digest = technical_digest(before)
        if scope in matrices and matrices[scope] != digest:
            test_boundary = index + 1
        matrices[scope] = digest
    return boundary, test_boundary


def check_producer_order(prior, fields, same):
    """Refuse a producing round from another record, or one that does not precede its review."""
    if prior['record'] != fields['record'] or (same and prior['round'] >= fields['round']):
        raise Failure('invalid_round', 'Producer must precede its review in this run')


def require_superseded(item, assignments):
    """Refuse a producer handoff that was never accepted unless a later attempt of its role replaced it."""
    if any(other.get('role') == item['role'] and other.get('attempt') > item.get('attempt')
           for other in assignments):
        return
    raise Failure('unaccepted_handoff', 'Producer original was never accepted')


def proven_evidence(outcome):
    """The evidence of a production outcome that its execution proof covers."""
    evidence = outcome['evidence']
    proof = outcome.get('progress', {}).get('execution_proof')
    if proof is not None:
        evidence = [e for e in evidence if e['sha256'] in proof]
    return evidence


def check_producing_roles(fields, roles):
    """Refuse a review without the producing round its gate needs: implementation, or verification-only checklist work."""
    if fields.get('checklist'):
        if fields['gate'] != 'final' or roles - {'verifier'}:
            raise Failure('invalid_round', 'Verification-only review cannot substitute for implementation')
    elif not roles.intersection({'author', 'fixer'}) and fields['scope'] != 'cumulative':
        raise Failure('unaccepted_handoff', 'Review requires an accepted producing round')


def check_production(fields, production, tests, predecessors):
    """Refuse production that did not consume the current approvals before it.

    predecessors() resolves the current predecessor approvals; it is asked only for test and documentation reviews.
    """
    if fields['gate'] in ('tests', 'documentation') and production != predecessors():
        raise Failure('invalid_gate', 'Production must consume current predecessor approvals')
    if fields['gate'] == 'code' and fields['scope'] != 'cumulative' and (not tests or production != tests):
        raise Failure('invalid_gate', 'Implementation must consume the current test decision and both verdicts')


def link_producers(inputs, originals, derive):
    """Bind the accepted producing originals in brief order: derive them into a draft, or refuse a binding that differs."""
    if derive:
        inputs['producers'] = originals
        if technical_digest(inputs) in {item['sha256'] for item in originals}:
            raise Failure('invalid_manifest', 'Technical artifact cannot be a producer outcome')
    elif inputs.get('producers', []) != originals:
        raise Failure('unaccepted_handoff', 'Binding must link the accepted producing originals in brief order')


def evidence_start(boundary, test_boundary, correction):
    """Where the current candidate's evidence starts: after the last change of candidate, tests or correction."""
    start = (max(boundary, test_boundary), 0)
    if correction:
        start = max(start, renewal_boundary(correction['event']))
    return start


def check_expected_binding(binding):
    """Refuse a review check without an externally supplied SHA-256 binding."""
    if not isinstance(binding, str) or not re.fullmatch(r'[0-9a-f]{64}', binding):
        raise Failure('invalid_binding', 'An externally supplied SHA-256 binding is required')


def check_current_binding(fields, binding):
    """Refuse a round whose binding differs from the supplied one."""
    if fields['binding'] != binding:
        raise Failure('stale_binding', 'Round binding differs from the supplied artifact binding')


def check_ledger(assignments, observe):
    """Refuse a malformed round ledger or a duplicate assignment or role attempt.

    observe(item) validates each assignment's launch originals, in ledger order.
    """
    names = set()
    lanes = set()
    for item in assignments:
        if (not isinstance(item, dict) or not isinstance(item.get('assignment'), str) or
                not isinstance(item.get('writer'), str) or not item['writer'].strip() or
                item.get('role') not in LANES or
                type(item.get('attempt')) is not int or item['attempt'] < 1):
            raise Failure('invalid_round', 'Malformed assignment ledger')
        observe(item)
        lane = item['role'], item['attempt']
        if item['assignment'] in names or lane in lanes:
            raise Failure('invalid_round', 'Duplicate assignment or role attempt')
        names.add(item['assignment'])
        lanes.add(lane)


def review_seats(latest, mode):
    """The review seats of a mode, refused unless the round's latest reviewers fill exactly those."""
    reviewers = REVIEW_SEATS[mode]
    if REVIEWERS.intersection(latest) != reviewers:
        raise Failure('review_seats', 'Review seats do not match the selected mode')
    return reviewers


def check_review_round(latest, reviewers, inspection):
    """Refuse a review round with seats other than the reviewers', or without a retained binding manifest."""
    if set(latest) != reviewers or inspection is None:
        raise Failure('invalid_round', 'Use a distinct post-author review with a retained binding manifest')


def check_review_evidence(inputs, plan):
    """Refuse a review without retained requirements and artifact, or without evidence unless it reviews a plan."""
    if not inputs['requirements'] or not inputs['artifact'] or (not inputs['evidence'] and not plan):
        raise Failure('invalid_evidence', 'Review requires retained requirements, artifact and applicable evidence')


def check_linked(link, links):
    """Refuse a review the ticket brief does not list."""
    if link not in links:
        raise Failure('invalid_brief', 'Review is not linked to its ticket brief')


def check_independence(latest, reviewers, authors):
    """Refuse reviewers that share a writer, or that wrote, fixed or verified what they review."""
    reviewer_writers = [latest[role]['writer'] for role in reviewers]
    if len(set(reviewer_writers)) != len(reviewer_writers) or authors.intersection(reviewer_writers):
        raise Failure('review_independence', 'Reviewers must be distinct and independent of authors, fixers and verifiers')


def check_latest_handoff(role, item, reviewers, outcome, digest):
    """Refuse a latest handoff that is not explicitly accepted, not complete, or a review that does not approve."""
    if item.get('outcome_sha256') != digest:
        raise Failure('unaccepted_handoff', 'Latest handoff must be explicitly accepted')
    if outcome['status'] != 'COMPLETE' or (role in reviewers and outcome.get('verdict') != 'APPROVED'):
        raise Failure('review_not_approved', 'Latest handoff does not approve advancing this gate')


# The gate sequence, staged proof and renewals (moved from cli/gate.py).

def _fail(message):
    raise Failure('invalid_gate', message)


def check_brief_pin(brief, opened):
    """Refuse a ticket brief that differs from the delivery pin or lacks its round list."""
    if (any(brief.get(key) != opened[key] for key in ('record', 'run', 'ticket')) or
            not isinstance(brief.get('rounds'), list)):
        _fail('Invalid pinned ticket brief')


def check_round_record(fields, record):
    """Refuse a round in the brief that belongs to another delivery record."""
    if fields['record'] != record:
        _fail('Round does not belong to this run')


def superseded_decisions(brief):
    """The renewal event that supersedes each frozen decision, by round link."""
    return {ref['path']: event for event in brief['renewals'] for ref in event['decisions']}


def check_history_settled(states, violations):
    """Verifying a gate sequence: is this history settled? (ADR-012)

    Any held retry, including one whose outcome is unknown, and any retry ledger violation, including
    retry_unknown, leaves it unsettled: refused. Producing asks a different question,
    check_lane_may_proceed.
    """
    if any(state['held'] for state in states) or violations:
        _fail('Unresolved or invalid retry ledger')


def active_route(brief, latest):
    """The brief's active delivery route, refused if missing or if it omits a gate or scope already opened."""
    if not brief.get('routes'):
        _fail('Missing active delivery route')
    active = brief['routes'][-1]
    if (('documentation', 'ticket') in latest and not active['docs_required'] or
            any(scope != 'ticket' for _, scope in latest) and not active['staged'] or
            any(gate not in ('inputs', 'final') for gate, _ in latest) and
            (active['mode'] != 'full' or active['checklist'])):
        _fail('Recorded route omits an opened requirement')
    return active


def check_proof(inputs, baseline, staged=False):
    """Refuse a reviewed decision without successful setup and bound observations, or with an invalid baseline."""
    proof = inputs.get('proof')
    names = ('baseline_setup', 'baseline') if baseline else ('setup', 'behavior')
    expected = {name + suffix for name in names for suffix in ('_status', '_evidence')}
    if baseline:
        expected.add('baseline')
    evidence = {item['path'] for item in inputs['evidence']}
    if (not isinstance(proof, dict) or set(proof) != expected or any(
            proof[name + '_status'] != 'passed' or not isinstance(proof[name + '_evidence'], str)
            or proof[name + '_evidence'] not in evidence for name in names)):
        _fail('Require successful setup and bound observations for the reviewed decision')
    if baseline and proof['baseline'] not in (('red', 'existing', 'not_applicable') if staged else ('red', 'existing')):
        _fail('Invalid reviewed baseline classification')


def matches_baseline(fields, digest, revision):
    """Whether every revision associated with an evidence digest is the given baseline revision."""
    # An explicit baseline check can share a log with candidate checks.
    revisions = fields['baselines'].get(digest, fields['revisions'].get(digest, ()))
    return all(value == revision for value in revisions)


def renewed(old, replacement, event, checks=()):
    """Whether a replacement decision renews a superseded approval: corrected inputs, new production and new evidence."""
    gate, scope = old['gate'], old['scope']
    if replacement['round'] <= old['round']:
        return False
    if gate == 'documentation' or scope == 'plan' and old['binding'] == replacement['binding']:
        return True
    prior = old['inspection']['inputs']
    current = replacement['inspection']['inputs']
    direct = gate in ('architecture', 'final') or (gate == 'tests' and scope == event['correction_scope'])
    if direct:
        original = technical_digest(prior)
        changed = technical_digest(current)
        if not changed or (not original and 'decisions' in event) or any(a['sha256'] == original for a in current['artifact']):
            return False
        if any(changed == a['sha256'] for group in ('artifact', 'requirements', 'evidence', 'producers')
               for a in prior.get(group, [])):
            return False
        if gate in ('tests', 'final') and scope != 'plan':
            baseline = 'revision' if scope.startswith('slice-') else 'baseline_revision'
            if not current.get(baseline) or baseline in prior and current[baseline] != prior[baseline]:
                return False
    # A new producer record or a renamed log is not a new observation.
    start = renewal_boundary(event)
    predecessor = current.get('revision' if scope.startswith('slice-') else 'baseline_revision')
    fresh = {e['path']: e['sha256'] for e in current['evidence']
             if replacement['first_seen'][e['sha256']] >= start and
             (gate not in ('tests', 'final') or matches_baseline(replacement, e['sha256'], predecessor))}
    if scope != 'cumulative':
        production = replacement['production_evidence']
        if gate == 'final' and replacement.get('light_correction'):
            production = production[:replacement['light_correction']['baseline_count']]
        producers = [evidence for index, role, evidence in production
                     if index >= event['after_rounds'] and (not direct or role == 'fixer')]
        if not producers:
            return False
        if gate == 'architecture' or scope == 'plan':
            return True
        if gate != 'code':
            fresh = {e['path'] for e in producers[-1] if fresh.get(e['path']) == e['sha256']}
    if gate == 'code':
        fresh = fresh.keys() & set(replacement['green'])
    if gate in ('tests', 'final') or scope.startswith('slice-'):
        baseline = gate != 'code'
        check_proof(current, baseline, scope.startswith('slice-'))
        names = ('baseline_setup', 'baseline') if baseline else ('setup', 'behavior')
        if any(current['proof'][name + '_evidence'] not in fresh for name in names):
            return False
    if gate == 'final' and checks:
        correction = replacement.get('light_correction')
        return (correction is not None and
                all(c['evidence'] == current['proof']['baseline_evidence'] for c in checks if c['name'] == 'baseline'))
    return bool(fresh) and all(c['evidence'] in fresh for c in checks if c['name'] in ('setup', 'behavior'))


def gate_sequence(latest, mode, target, staged=False, docs=False, plan=None):
    """The (gate, scope) decisions a delivery path requires, in order.

    On a staged path, plan(key) checks the reviewed plan round and returns it; its slices order the
    test and code decisions.
    """
    if mode in ('light', 'checklist'):
        return [('final', 'ticket')]
    keys = [('architecture', 'ticket')]
    if staged and target != keys[0]:
        keys.append(('tests', 'plan'))
        if keys[-1] not in latest:
            _fail('Missing staged plan')
        slices = plan(keys[-1])['inspection']['inputs'].get('slices')
        if (not isinstance(slices, list) or not slices or
                any(not isinstance(s, str) or not re.fullmatch(r'slice-[0-9]{2,6}', s) for s in slices) or
                len(set(slices)) != len(slices)):
            _fail('Reviewed plan needs ordered unique slice IDs')
        if any(scope.startswith('slice-') and scope not in slices for _, scope in latest):
            _fail('Reviewed plan omits an opened slice')
        keys.extend((gate, scope) for scope in slices for gate in ('tests', 'code'))
        keys.append(('code', 'cumulative'))
    else:
        keys.extend([('tests', 'ticket'), ('code', 'ticket')])
    if docs:
        keys.append(('documentation', 'ticket'))
    return keys


def renewal_start(renewals, key):
    """The first round after the last renewal of a decision: approvals before it are superseded."""
    return max((event['after_rounds'] for _, event in renewals.get(key, ())), default=0)


def check_correctable(active, drift):
    """Refuse a correction or drift renewal on a route without applicable implementation decisions."""
    if active['checklist'] or (drift and active['mode'] != 'full'):
        _fail('Correction and drift require applicable implementation decisions')


def affected_keys(drift, ordered, mode, scope):
    """The decisions a drift or correction renews, in order, and the corrected decision (None without a correction).

    ordered is the active gate sequence when correcting tests, else None.
    """
    keys = [('architecture', 'ticket')] if drift else []
    target = None
    if ordered is not None:
        target = ('tests' if mode == 'full' else 'final', scope)
        if target not in ordered:
            _fail('Specify --correction-scope with the affected reviewed plan, slice or ticket')
        keys.extend(ordered[ordered.index(target):])
    return keys, target


def check_renewable(drift, correction, target, approved):
    """Refuse a renewal whose drifted architecture or corrected decision has no approval to renew."""
    if (drift and ('architecture', 'ticket') not in approved or correction and target not in approved):
        _fail('No approved decision to renew; distinguish initial production from correction')


def frozen_keys(mode):
    """The decisions whose corrected approvals disappear when the route escalates from this mode."""
    return {('final', 'ticket')} if mode == 'light' else {('tests', 'ticket'), ('code', 'ticket')}


def check_correction_complete(index, event):
    """Refuse a route change while a correction's replacement predates its renewal."""
    if index < event['after_rounds']:
        _fail('Complete the correction before changing routes')


def held_prerequisites(states, violations, slot=None):
    """The prerequisites whose pending retry holds dependent work, refused if the retry ledger is invalid.

    retry_unknown is tolerated: its prerequisite is held instead. The retry of slot itself holds only
    while its outcome is unknown; dispatch_slot separately requires the exact non-ambiguous upgrade for
    this slot.
    """
    if any(v['code'] != 'retry_unknown' for v in violations):
        _fail('Invalid retry ledger')
    return {s['prerequisite'] for s in states if s['held'] and (s['unknown'] or s['prerequisite'] != slot)}


def check_lane_may_proceed(states, violations, dependencies, slot=None):
    """Producing in a gate sequence: may this lane proceed? (ADR-012)

    Only its own dependencies matter. A held retry blocks the lane only if a round it depends on has
    an assignment for that held prerequisite; an unknown retry outcome holds its prerequisite rather
    than the whole sequence. A ledger violation other than retry_unknown is refused. Verifying asks a
    different question, check_history_settled.

    dependencies() yields the prerequisites of the assignments in the rounds the lane depends on; it is
    asked only when some prerequisite is held, and only until one of them is.
    """
    held = held_prerequisites(states, violations, slot)
    if held and any(prerequisite in held for prerequisite in dependencies()):
        _fail('Resolve the upstream retry before dependent work')


def check_active_path(active, mode, review_mode):
    """Refuse a review whose mode or checklist ownership is not the active route's."""
    if active['mode'] != review_mode or bool(active['checklist']) != (mode == 'checklist'):
        _fail('Not the active delivery path')


def sequence_prefix(keys, target):
    """The decisions that precede a review in the active sequence, refused if it is not in the sequence."""
    if target not in keys:
        _fail('Review is outside the active delivery sequence')
    return keys[:keys.index(target)]


def check_predecessor_approvals(fields, previous):
    """Refuse a review not bound to its predecessor's current accepted inputs."""
    if fields['prerequisites'].get(previous['path']) != accepted_inputs(previous):
        _fail('Review requires current predecessor approvals')


def current_target(keys, latest, target, path, binding, *, producing=False):
    """The decisions up to and including the target, refused unless it is the current round and binding of the path."""
    if target not in keys or target not in latest or (not producing and (latest[target][1], latest[target][3]) != (path, binding)):
        _fail('Not the current round and binding for this delivery path')
    return keys[:keys.index(target) + 1]


def verify_sequence(latest, renewals, keys, verified, mode, review_mode, *, review, commit):
    """Verify each decision of a delivery path in order; return the verified rounds by (gate, scope).

    review(link, binding) checks one round and returns it; commit(revision) resolves a revision to the
    exact commit, or not. verified holds rounds already checked and is updated.
    """
    previous_index = -1
    previous = None
    predecessor = None
    slice_writers = set()
    for key in keys:
        if key not in latest:
            _fail(f'Missing predecessor {key}')
        _, link, index, digest = latest[key]
        if index <= previous_index:
            _fail('Dependent review predates a current prerequisite')
        previous_index = index
        current = verified.get(key) or review(link, digest)
        current['path'] = link
        if previous and current['prerequisites'].get(previous['path']) != accepted_inputs(previous):
            _fail('Dependent review was not bound to current accepted prerequisite verdicts')
        previous = current
        if any(not renewed(old, current, event) for old, event in renewals.get(key, ())):
            _fail('Affected approval requires corrected inputs, post-renewal production and applicable new evidence')
        if current['mode'] != review_mode or bool(current.get('checklist')) != (mode == 'checklist'):
            _fail('Review path does not match delivery mode')
        inputs = current['inspection']['inputs']
        gate, scope = key
        revision = inputs.get('revision')
        if gate in ('code', 'final', 'documentation') and 'snapshot' not in inputs:
            if not revision or len(revision) != 40 or commit(revision) != revision:
                _fail('Delivery decisions require an exact commit or immutable snapshot')
        if gate in ('final', 'code') and not current['green']:
            _fail('Require setup and behavior evidence from the current candidate')
        if gate == 'tests' and scope != 'plan':
            staged = scope.startswith('slice-')
            check_proof(inputs, True, staged)
            baseline = revision if staged else inputs.get('baseline_revision')
            proof = inputs['proof']
            for entry in inputs['evidence']:
                if (entry['path'] in (proof['baseline_setup_evidence'], proof['baseline_evidence'])
                        and not matches_baseline(current, entry['sha256'], baseline)):
                    _fail('Baseline evidence belongs to a different revision')
            if predecessor:
                if baseline != predecessor:
                    _fail('Slice test baseline must follow the previous approved GREEN candidate')
            elif not baseline or len(baseline) != 40 or commit(baseline) != baseline:
                _fail('Expected the exact pre-change commit')
        if gate == 'code':
            scope_key = verified[('tests', 'plan')]['inspection']['inputs']['slices'][0] if scope == 'cumulative' else scope
            tests = verified[('tests', scope_key)]['inspection']['inputs']
            if inputs.get('baseline_revision') != tests['baseline_revision' if scope == 'ticket' else 'revision']:
                _fail('Implementation must bind its approved test baseline')
            if scope.startswith('slice-'):
                check_proof(inputs, False)
                if any(inputs['proof'][name] not in current['green'] for name in ('setup_evidence', 'behavior_evidence')):
                    _fail('Slice GREEN must cite the current implementation observations')
                predecessor = revision
                slice_writers.update(current['producer_writers'])
        if scope == 'cumulative':
            if revision != predecessor or any(item['writer'] in slice_writers for item in current['assignments']):
                _fail('Cumulative review must independently approve the last GREEN candidate')
        verified[key] = current
    return verified


def path_mode(fields):
    """The delivery path a round reviews: checklist, or its review mode."""
    return 'checklist' if fields.get('checklist') else fields['mode']


# The contextual review series (moved from cli/_review_recovery.py).

# The routes on which a contextual reviewer may launch.
LAUNCH_ACTIONS = ('start', 'continue', 'replace')


def fingerprint(*values):
    """The identity of a series or review pair: the SHA-256 of its JSON values, as records.ts computes it."""
    # records.ts hashes JSON.stringify(values), including string ordinals.
    return hashlib.sha256(json.dumps(values, separators=(',', ':'), ensure_ascii=False).encode()).hexdigest()


def expected_reservation(fields, item, series, audit_digest):
    """The native reservation a registered contextual assignment must have; audit_digest(path) observes its audit manifest."""
    run, ticket, gate, binding = (fields[k] for k in ('run', 'ticket', 'gate', 'binding'))
    number = str(fields['round'])
    audit = item['dispatch'] + '.audit.json'
    return dict(run=run, ticket=ticket, gate=gate, round=number, review_scope=fields['scope'], series=series,
                review_pair_id=fingerprint(run, ticket, gate, number, binding), review_binding_id=binding,
                name=item['writer'], assignment_id=item['assignment'], attempt=str(item['attempt']),
                dispatch=item['dispatch'], verdict=item['outcome'], dispatch_digest=item['sha256'],
                audit_manifest=audit, audit_digest=audit_digest(audit))


def valid_host(host, pane, name, digest):
    """Whether a host acknowledgment names this reviewer, reservation and session; pane is the match of its pane id."""
    return not (not pane or pane[1] != host['workspace'] or host['name'] != name or host['reservationDigest'] != digest
                or not re.fullmatch('[a-zA-Z0-9_-]{1,96}', host['session']) or not isinstance(host['instance'], dict))


def check_settlement(receipt, host, assignment, verdict, reservation, host_digest):
    """Refuse a contextual settlement that differs from the reservation, host or verdict it settles."""
    expected = dict(host, assignment=assignment, turn=receipt['turn'], reservationDigest=reservation, hostDigest=host_digest)
    if verdict is not None:
        expected['verdictDigest'] = verdict
    if not isinstance(receipt['turn'], str) or not receipt['turn'].strip() or receipt != expected:
        raise Failure('review_held', 'Contextual settlement conflicts with the reservation, host or verdict')


def unstarted(info):
    """Whether an execution was retired before its writer ever started."""
    # The verified retirement event retains the activation pin if the writer ever activated.
    return (info['state'] == 'retired' and 'record_sha256' not in info
            and not info['outcome_sha256'] and not info['receipt_sha256'])


def check_review_token(token):
    """Refuse a malformed contextual launch token."""
    if not re.fullmatch('[a-f0-9]{64}', token):
        raise Failure('review_held', 'Invalid contextual launch token')


def check_successor(fields, item, ordinal, prior_key, prior_binding):
    """Refuse a contextual assignment that does not follow its predecessor, or rebinds its round."""
    if ((fields['round'], item['attempt']) <= ordinal or (item['assignment'], item['attempt']) == prior_key
            or fields['round'] == ordinal[0] and fields['binding'] != prior_binding):
        raise Failure('review_held', 'Invalid contextual successor order or binding')


def check_restart(assignment, previous):
    """Refuse a restart without a predecessor, with an unknown reason, or whose reason disagrees with a retirement."""
    if (not previous or assignment['restart_reason'] not in ('pane_lost', 'owner_approved', 'retired')
            or ('retirement_digest' in previous) != (assignment['restart_reason'] == 'retired')):
        raise Failure('review_held', 'Invalid contextual restart')


def check_restart_approval(approval):
    """Refuse an owner-approved restart without its approval digest."""
    if not re.fullmatch('[a-f0-9]{64}', approval):
        raise Failure('review_held', 'Missing historical restart evidence')


def check_fresh_writer(writer, names):
    """Refuse a contextual replacement by a writer already used in the series."""
    if writer in names:
        raise Failure('review_held', 'A contextual replacement must have a fresh writer')


def check_fresh_session(session, sessions):
    """Refuse a contextual replacement in a session already used in the series."""
    if session in sessions:
        raise Failure('review_held', 'A contextual replacement must use a fresh session')


def check_continuation(item, host, fields, ordinal, prior_key):
    """Refuse a continuation by another writer than the original host's, or in the same round or assignment."""
    if item['writer'] != host['name'] or fields['round'] == ordinal[0] or item['assignment'] == prior_key[0]:
        raise Failure('review_held', 'Continuation differs from the original contextual host or round')


def first_route():
    """The route of the first contextual review in a series, for a registered dispatch or for the next one.

    One shape for both (ADR-012): a fresh writer, with no writers used yet.
    """
    return dict(action='start', writer='fresh', reason='First contextual review in the series', used_writers=[])


def series_decision(route, previous, refs, target, *, names, round_number, assignment, invalid):
    """The decision for a contextual dispatch, or for the next one when target has none, after its route.

    previous describes the last assignment in the series; names are its writers; round_number and
    assignment identify it; refs are its session references and invalid whether its host was invalidated.
    """
    if target['dispatch'] is None:
        return dict(route, predecessor=previous['predecessor_name'], previous_round=round_number, used_writers=sorted(names))
    held = admit_contextual(route, target, previous, names=names, round_number=round_number, assignment=assignment,
                            invalid=invalid) if route['action'] not in ('wait', 'hold') else None
    if held:
        return dict(previous, **held)
    if route['action'] == 'continue' and 'path' in refs:
        previous['session_file'] = refs['path']
    return dict(previous, **{key: value for key, value in route.items() if key not in ('writer', 'round')})


def check_contextual_dispatch(target, pinned):
    """Refuse a dispatch that is not a registered full contextual review in this delivery (pinned: its record matches)."""
    if (not pinned or target['role'] != 'contextual-a' or target['mode'] != 'full'
            or not re.fullmatch('[a-z][a-z0-9_-]{0,31}', target['writer'])):
        raise Failure('review_held', 'Expected a registered full contextual review dispatch in this delivery')


def check_retry_model(model, target):
    """Refuse a dispatch whose model differs from its retry's."""
    if model != target.get('model'):
        raise Failure('review_held', 'Dispatch differs from the retry model')


def owner_approved(decision, receipt):
    """Turn a request for decision into a replacement once the owner confirmed the historical reviewer inactive."""
    decision.update(action='replace', reason='Confirmed inactivity of the historical reviewer',
                    restart_reason='owner_approved', restart_approval_digest=receipt)


def check_launch(decision):
    """Refuse to launch a contextual reviewer unless its route starts, continues or replaces one."""
    if decision['action'] not in LAUNCH_ACTIONS:
        raise Failure('review_held', decision['reason'])


# Owner confirmation that a historical reviewer is inactive (moved from cli/_review_approval.py).

# The decision fields an owner's confirmation binds.
APPROVAL_FIELDS = ('restart_from', 'preceding_verdict_digest', 'preceding_reservation_digest',
                   'host_digest', 'settlement_digest', 'previous_dispatch', 'session', 'audit_digest')


def approval_state(decision):
    """The part of a request-for-decision route an owner's confirmation binds."""
    return {k: decision[k] for k in APPROVAL_FIELDS}


def check_request_key(key):
    """Refuse a reviewer request key that is not a request digest."""
    if not isinstance(key, str) or not re.fullmatch('[a-f0-9]{64}', key):
        raise Failure('review_invalid', 'Expected the original reviewer request digest')


def check_request(request, binding, session=None):
    """Refuse a reviewer request whose binding, or owner session when given, has changed."""
    if request['binding'] != binding or session is not None and request['session'] != session:
        raise Failure('review_stale', 'Reviewer evidence or owner changed; reconcile before requesting again')


def check_decider(opened, owner, root):
    """Refuse an inactivity decision from other than the current planning owner and delivery."""
    if opened['factory_run'] != owner['factory_run'] or opened['planning_root'] != root:
        raise Failure('review_invalid', 'Use the current planning owner and delivery')


def check_inactivity_eligible(decision):
    """Refuse an inactivity decision unless the route awaits confirmation of a settled historical reviewer."""
    if decision['action'] != 'request_decision':
        raise Failure('review_held', 'Only a settled historical reviewer awaiting confirmation is eligible')
# Moved from cli/objective.py
def contextual_recommendation(link, fields, seat, route):
    """The route review resolve will admit for a missing contextual verdict, as a recommendation (ADR-004)."""
    attempt = seat['attempt'] + 1 if seat else 1
    action = route['action']
    if action == 'continue' and fields['round'] <= route['previous_round']:
        return dict(round=link, action='hold', canBlock=False, reason=(
            'The original contextual reviewer is settled and live, and a continuation needs a later round. '
            'Retire its execution to replace it on this round, or continue it in a later round.'))
    if action in ('start', 'replace', 'continue'):
        writer = route['predecessor'] if action == 'continue' else None
        who = (f'with the original contextual writer {writer}' if writer else
               'with a fresh contextual writer' + (f" (not {', '.join(route['used_writers'])})" if route['used_writers'] else ''))
        return dict(round=link, action='prepare', canBlock=False, attempt=attempt, writer=writer,
                    excludeWriters=route['used_writers'] if not writer else [], reason=(
                        f"{route['reason']}. Prepare contextual-a on this round {who}, then review resolve DISPATCH. "
                        'Keep the accepted fresh-b verdict.'))
    return dict(round=link, action=action, canBlock=action == 'request_decision', reason=route['reason'])
