"""What a submission is worth, and the worktree progress it is measured by.

The worktree observation (`progress`) and the execution proof are gathered by the caller and passed
in, so every surface that publishes or validates an outcome asks the same rules.
"""
from ....core import Failure
from .checks import check_receipt_proof
from .vocabulary import DISPOSITIONS, HANDOFFS, IMPEDIMENT_CATEGORIES, IMPEDIMENT_FIELDS, REVIEW_LANES, SAFE_STOPS


def implementation(fields):
    """Whether the assignment is implementation work, which must change product to complete."""
    return fields['role'] in ('author', 'fixer') and fields['gate'] in ('code', 'final')


def completion_requirement(dispatch):
    """What completing this dispatch requires (ADR-021): its kind, the product change and the proof it needs.

    `kind` is `verify` for a dispatch bound to verify a retained candidate, `recheck` for implementation work
    bound to a recheck at dispatch, `implement` for other implementation work and `other` for everything else.
    `change` is `substantive`, `none_required`, `forbidden` or `n/a`; `proof` is `evidence`, `execution`
    (fresh output retained for this assignment) or `observed_check` (a check the factory ran). Every surface
    that prepares, publishes, validates or continues an assignment asks this, never the dispatch fields.
    """
    if 'verify_retained' in dispatch:
        return dict(kind='verify', change='forbidden', proof='observed_check',
                    reason='Verify the retained candidate without changing product or approved tests, through a '
                           'check the factory observed. This build cannot observe one, so completion is refused.')
    if not implementation(dispatch):
        return dict(kind='other', change='n/a', proof='evidence',
                    reason='Not implementation work: completion needs no product change.')
    if dispatch.get('recheck'):
        return dict(kind='recheck', change='none_required', proof='execution',
                    reason='Reverify the bound unit with fresh execution output; unchanged product need not be edited.')
    if dispatch.get('persistence'):
        return dict(kind='implement', change='substantive', proof='execution',
                    reason='Make a substantive scoped product change and retain fresh execution output.')
    return dict(kind='implement', change='substantive', proof='evidence',
                reason='Make the scoped product change. A check of existing behaviour completes only when the '
                       'dispatch binds a recheck.')


def impediment_of(fields):
    if 'impediment' not in fields:
        return None
    value = fields['impediment']
    if (not isinstance(value, dict) or value.keys() != set(IMPEDIMENT_FIELDS)
            or any(not isinstance(text, str) or not text.strip() for text in value.values())
            or value['category'] not in IMPEDIMENT_CATEGORIES):
        raise Failure('invalid_impediment', 'Supply a valid category, operation, observation, impact and resolution')
    return {key: value[key].strip() for key in IMPEDIMENT_FIELDS}


def substantiated(impediment, evidence):
    if not impediment:
        return False
    category = impediment['category']
    return category in SAFE_STOPS or bool(evidence and category not in ('unknown', 'missing_deliverable'))


def incomplete(progress):
    """Whether the observed worktree leaves the assignment's scope or its protected inputs."""
    inputs = progress['protected_inputs']
    return (progress.get('error') or progress['outside_scope'] or inputs['changed_paths']
            or not inputs['retained_intact'])


def stale_proof(dispatch, evidence):
    excluded = dispatch.get('fresh_after_repair')
    return excluded is not None and not any(e.get('sha256') not in excluded for e in evidence)


def needs_change(dispatch, executed):
    """Whether completing needs a product change: implementation work, unless its bound recheck has fresh output.

    `executed` is the fresh execution output retained for this assignment.
    """
    change = completion_requirement(dispatch)['change']
    return change == 'substantive' or change == 'none_required' and not executed


def recheck_output(dispatch, proof):
    """The fresh execution output a recheck retained, less the digests a legacy recheck excluded itself."""
    # Old dispatches kept the exclusion set on the recheck itself.
    excluded = dispatch['recheck'].get('exclude', ())
    return [digest for digest in proof(True) if digest not in excluded]


def _recorded_output(dispatch, outcome):
    """The execution output a published recheck original recorded.

    Originals published before ADR-021 may record none: they replay under the evidence rule they were
    published by.
    """
    progress = outcome.get('progress', {})
    if 'execution_proof' in progress:
        return progress['execution_proof']
    excluded = dispatch['recheck'].get('exclude', dispatch.get('fresh_after_repair', ()))
    return [e.get('sha256') for e in outcome['evidence'] if e.get('sha256') not in excluded]


def disposition_of(fields):
    """The disposition a submission asks for, and its validated impediment."""
    status = fields.get('status')
    impediment = impediment_of(fields)
    disposition = fields.get('disposition', 'COMPLETE' if status == 'COMPLETE' else
                             'IMPEDIMENT' if impediment else 'NO_PROGRESS')
    if disposition not in DISPOSITIONS or status != ('COMPLETE' if disposition == 'COMPLETE' else 'BLOCKED'):
        raise Failure('invalid_outcome', 'Status and assignment disposition conflict')
    if impediment and disposition != 'IMPEDIMENT':
        raise Failure('invalid_impediment', 'Report impediments with the IMPEDIMENT disposition')
    if 'handoff' in fields and disposition != 'PARTIAL':
        raise Failure('invalid_outcome', 'Handoff is only valid for PARTIAL')
    return disposition, impediment


def _checkpoint(dispatch, requirement, fields, disposition, impediment, progress, evidence, proof, receipt):
    def reject(reason):
        raise Failure('continuation_required', 'Continue the current assignment. ' + reason)

    if disposition == 'IMPEDIMENT':
        if not substantiated(impediment, evidence):
            reject('Describe a concrete impediment and retain diagnostics, or report an explicit unsuccessful attempt.')
        if impediment['category'] in SAFE_STOPS:
            return disposition
    if disposition == 'NO_PROGRESS' and 'disposition' not in fields:
        reject('Report NO_PROGRESS explicitly with diagnostic evidence.')
    if disposition == 'PARTIAL':
        handoff = fields.get('handoff')
        if (not isinstance(handoff, dict) or handoff.keys() != {'category', 'reason'}
                or handoff['category'] not in HANDOFFS or not isinstance(handoff['reason'], str)
                or len(handoff['reason'].split()) < 2):
            reject('PARTIAL requires a concrete handoff: dependency_repair, resource_limit or authorized_pause.')
    advance = disposition in ('COMPLETE', 'PARTIAL')
    if advance:
        if incomplete(progress):
            reject('Restore approved inputs and resolve changes outside the checkpoint scope.')
        if disposition == 'PARTIAL' or requirement['change'] != 'none_required' or progress['changed_paths']:
            excluded = dispatch.get('milestone_exclude', {})
            if not any(pair['before'] != pair['after'] and pair['after'] not in excluded.get(name, ())
                       for name, pair in progress['fingerprints'].items()):
                reject('Make a substantive scoped product change, not a cosmetic edit or reversion.')
    if advance and dispatch.get('check'):
        # ADR-023: a bound check counts only when the factory observed it run.
        observed = check_receipt_proof(dispatch, *receipt())
        if not observed['fresh']:
            reject(observed['reason'])
        progress['check_receipt'] = {**observed['receipt'], 'evidence': observed['evidence']}
        executed = observed['proof']
    else:
        executed = proof(advance)
    if not executed:
        reject('Retain fresh execution output in scratch_dir, separate from source and outcome text.' if advance
               else 'Retain diagnostic evidence in scratch_dir, separate from source and outcome text.')
    progress['execution_proof'] = executed
    return disposition


def progress_decision(dispatch, fields, requested, progress, evidence, refs, proof, receipt=None):
    """The disposition this submission publishes, or Failure('continuation_required') with what to do next.

    `requested` is disposition_of(fields); `progress` is the worktree observation, `evidence` the submitted
    references and `refs` the well-formed ones; `proof(fresh)` returns the execution output retained for it.
    For a checkpoint that binds a check, `receipt()` returns (latest check receipt, observation) for
    check_receipt_proof, and only that receipt proves execution.
    """
    disposition, impediment = requested
    requirement = completion_requirement(dispatch)
    changed = bool(progress['changed_paths'])
    if disposition == 'COMPLETE' and progress['outside_scope']:
        raise Failure('outside_scope', 'Completion cannot include changes outside the assigned write scope')
    if requirement['kind'] == 'verify' and disposition in ('COMPLETE', 'PARTIAL'):
        # Fails closed until the factory can observe the check that proves a retained candidate (#71 EP-045).
        raise Failure('continuation_required', 'Continue the current assignment. ' + requirement['reason'] +
                      ' If the attempt failed, report NO_PROGRESS with diagnostic evidence.')
    if dispatch.get('persistence'):
        return _checkpoint(dispatch, requirement, fields, disposition, impediment, progress, evidence, proof, receipt)

    def requires_change():
        if requirement['change'] != 'none_required':
            return requirement['change'] == 'substantive'
        # ADR-021: a recheck is met by fresh execution output, never by any evidence reference.
        progress['execution_proof'] = recheck_output(dispatch, proof)
        return not progress['execution_proof']

    if disposition == 'COMPLETE':
        # ADR-003: a completion that does not qualify is refused, never published as another disposition.
        reason = ('Restore approved inputs and resolve changes outside the assigned scope.'
                  if 'progress_baseline' in dispatch and incomplete(progress) else
                  'Retain fresh execution output from after the repair.' if stale_proof(dispatch, refs) else
                  ('Retain fresh execution output in scratch_dir, separate from source and outcome text.'
                   if requirement['kind'] == 'recheck' else requirement['reason'])
                  if not changed and requires_change() else None)
        if reason:
            raise Failure('continuation_required', 'Continue the current assignment. ' + reason +
                          ' If the attempt failed, report NO_PROGRESS with diagnostic evidence.')
    elif disposition == 'IMPEDIMENT' and not substantiated(impediment, evidence):
        disposition = 'NO_PROGRESS'
    elif disposition == 'PARTIAL' and not (changed or evidence and not requires_change()):
        disposition = 'NO_PROGRESS'
    return disposition


def validate_progress(dispatch, outcome):
    """Check a published original against the same rules. Returns False for originals that predate progress capture."""
    disposition = outcome.get('disposition')
    if disposition is None and 'progress_baseline' not in dispatch:
        return False  # Historical originals predate progress capture; retain their existing gates.
    if disposition not in DISPOSITIONS or outcome['status'] != ('COMPLETE' if disposition == 'COMPLETE' else 'BLOCKED'):
        raise Failure('invalid_outcome', 'Status and assignment disposition conflict')
    if disposition == 'IMPEDIMENT' and not substantiated(impediment_of(outcome), outcome.get('evidence')):
        raise Failure('invalid_impediment', 'Impediment is not substantiated')
    if disposition != 'COMPLETE' and not (dispatch.get('persistence') and disposition == 'PARTIAL'):
        return False
    requirement = completion_requirement(dispatch)
    if requirement['kind'] == 'verify':
        raise Failure('invalid_progress', 'Completion of a retained candidate needs a check the factory observed')
    if 'progress_baseline' not in dispatch:
        if requirement['kind'] != 'other':
            raise Failure('invalid_progress', 'Implementation has no dispatch baseline')
        return False
    progress = outcome.get('progress', {})
    executed = _recorded_output(dispatch, outcome) if requirement['kind'] == 'recheck' else None
    if (incomplete(progress) or stale_proof(dispatch, outcome['evidence'])
            or needs_change(dispatch, executed) and not progress['changed_paths']):
        raise Failure('invalid_progress', 'Completion lacks clean scoped progress')
    return True


# Progress observation.

def status_of(disposition):
    """The outcome status a disposition publishes: COMPLETE, or BLOCKED for every other disposition."""
    return 'COMPLETE' if disposition == 'COMPLETE' else 'BLOCKED'


def tracks_progress(role):
    """Whether a dispatch of this lane pins a progress baseline: every lane but the review seats."""
    return role not in REVIEW_LANES


def approved_input_refs(fields):
    """The approved round decisions a producer dispatch protects, by round link."""
    refs = dict(fields.get('approved_inputs') or {})
    if fields.get('approved_tests'):
        tests = fields['approved_tests']
        refs[tests['path']] = tests
    return refs


def approved_verdicts(ref, decision):
    """The verdict outcomes of an approved input's round by digest, refusing a round whose binding changed."""
    if ref['binding'] != decision.get('binding'):
        raise Failure('invalid_progress', 'Approved input binding changed')
    return {item.get('outcome_sha256'): item['outcome'] for item in decision['assignments']}


def approved_verdict(verdicts, digest):
    """The outcome an approved verdict digest names, refusing one that left its round."""
    if digest not in verdicts:
        raise Failure('invalid_progress', 'Approved input verdict disappeared')
    return verdicts[digest]


def snapshot_protection(snapshot, artifacts):
    """The protected state of each approved snapshot path: its mode and retained digest, or None when removed."""
    return {name: None if entry is None else {'mode': entry['mode'], 'sha256': artifacts[entry['artifact']]}
            for name, entry in snapshot.items()}


def path_unchanged(name, after, oid, dirty, previous):
    """Whether a candidate path still matches the baseline: its dirty capture, its committed blob, or its absence."""
    if name in dirty:
        return after == dirty[name]
    if previous:
        return oid == previous
    return after is None


def publication_inputs(dispatch, refs, captured, authored):
    """The worktree paths a submission's evidence publishes rather than changes.

    `captured[i]` and `authored[i]` are the worktree origins of `refs[i]` (any capture, and authored
    captures only), or None. Capturing an explicit deliverable alongside a separate result must not
    hide a measured change; broad scopes and authored inputs stay excluded.
    """
    inputs = {name for name in authored if name}
    if not dispatch.get('persistence'):
        kind = completion_requirement(dispatch)['kind']
        writes = dispatch.get('progress_baseline', {}).get('writes', ()) if kind in ('implement', 'recheck') else ()
        results = {ref['sha256'] for ref, name in zip(refs, captured) if ref.get('sha256') and not name}
        for ref, name in zip(refs, captured):
            if name and (name not in writes or not results or results == {ref.get('sha256')}):
                inputs.add(name)
    return inputs


def require_unchanged_progress(recorded, current):
    """Refuse an unaccepted original whose worktree progress changed since it was submitted."""
    if incomplete(current) or recorded['changed_paths'] != current['changed_paths']:
        raise Failure('progress_mismatch', 'Worktree progress changed since submission')
