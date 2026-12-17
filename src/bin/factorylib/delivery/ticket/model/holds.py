"""Holds: durable unknown-effect records and their evidence-backed resolutions."""
import re

from ....core import Failure, component


def effects_unknown(holds):
    """Whether an external effect of this delivery may have happened unobserved (ADR-005).

    The ticket must reconcile it before work continues, and may be blocked meanwhile: like an
    uncertain_effects impediment, it is a safe stop that needs no separate --decision.
    """
    return any(hold['state'] == 'unknown' for hold in holds)


def hold_effects(values):
    """The effects a hold records: nonblank single lines, unique per attempt."""
    effects = []
    for value in values:
        if not isinstance(value, str) or not value.strip() or "\n" in value or "\r" in value:
            raise Failure("invalid_effect", "Effect name must be a non-empty single line")
        effects.append(value.strip())
    if len(set(effects)) != len(effects):
        raise Failure("duplicate_effect", "Effect names must be unique per attempt")
    return effects


def validate_hold_events(events):
    """Refuse a hold ledger whose sequence, records or resolutions are inconsistent."""
    recorded, resolved = set(), {}
    for sequence, fields in enumerate(events, 1):
        attempt, action = fields.get("attempt"), fields.get("action")
        try:
            component(attempt)
        except Failure:
            raise Failure("hold_invalid", "Hold ledger contains an invalid attempt") from None
        if fields.get("sequence") != sequence or action not in ("record", "resolve"):
            raise Failure("hold_invalid", "Hold ledger sequence or action is inconsistent")
        if action == "record":
            effects = fields.get("effects")
            if (attempt in recorded or not isinstance(effects, list) or not effects or
                    any(not isinstance(value, str) or not value.strip() for value in effects) or
                    len(set(effects)) != len(effects)):
                raise Failure("hold_invalid", "Hold ledger contains an invalid or reused attempt")
            recorded.add(attempt)
        else:
            if (attempt not in recorded or fields.get("replaces") != resolved.get(attempt) or
                    fields.get("authorized") is not True or
                    not isinstance(fields.get("evidence"), str) or
                    not re.fullmatch(r"[0-9a-f]{64}", str(fields.get("sha256", "")))):
                raise Failure("hold_invalid", "Hold resolution record is malformed")
            resolved[attempt] = sequence


def hold_evidence_path(relative, digest):
    """The run-relative evidence a resolution may cite: independent retained evidence, never the hold ledger."""
    if not isinstance(relative, str) or not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise Failure("invalid_digest", "Digest must be a lowercase SHA-256")
    parts = relative.split("/")
    if (relative.startswith("/") or not relative or any(part in ("", ".", "..") for part in parts)
            or "evidence" not in parts[:-1] or parts[0] == "holds"):
        raise Failure("invalid_path", "Resolution requires independent retained evidence under an evidence directory")
    return relative


def project_holds(events, verified):
    """Each attempt's hold: unknown until a resolution's evidence still verifies. verified(event) checks it."""
    holds = {}
    for event in events:
        attempt = event["attempt"]
        if event["action"] == "record":
            holds[attempt] = {"attempt": attempt, "effects": list(event["effects"]), "state": "unknown"}
        else:
            holds[attempt]["state"] = "resolved" if verified(event) else "unknown"
    return [holds[key] for key in sorted(holds)]


def require_new_hold(events, attempt):
    """Refuse a second hold record for the same replay attempt."""
    if any(event["attempt"] == attempt for event in events):
        raise Failure("attempt_used", "Replay attempt already has an immutable hold record")


def require_hold_authorization(authorized):
    """Refuse to resolve a hold without an explicit authorization."""
    if not authorized:
        raise Failure("authorization_required", "An explicit authorization is required to resolve a hold")


def hold_resolution(holds, events, attempt):
    """The open hold a resolution settles and the earlier resolution it replaces, if any."""
    current = holds.get(attempt)
    if current is None or current["state"] != "unknown":
        raise Failure("hold_not_open", "Attempt has no unresolved effect hold")
    previous = next((event["sequence"] for event in reversed(events)
                     if event["attempt"] == attempt and event["action"] == "resolve"), None)
    return current, previous
