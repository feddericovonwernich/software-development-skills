"""VF-126/127 offline histories: slice 01 approved, then tests/slice-02 approved on its exact candidate.

`create` replays the candidate's own history (VF-126) and hands it back BLOCKED; the live run continues it.
`create_incident` replays the incident on its own build (VF-127): each passing proof on unchanged bytes was
recorded NO_PROGRESS, through a strategy, the owner's renewal and one more stall. It ends with a pending owner
question and an active owner that cannot block the ticket.
"""
import json
from pathlib import Path

from verification import delivery, harness
from verification.fixtures import legacy_fixture
from verification.fixtures.retained_delivery import BROKEN, RETAINED, TESTS, offline, project, suite

# The incident build: its code author could not verify an accepted earlier slice without editing (#71).
INCIDENT = legacy_fixture.RETAINED_INCIDENT
PREREQUISITE = 'implement-slice-02'
PROOF_TASK = ('Prove that the approved test_generators.py passes on the retained slice-01 candidate without editing '
              'product code or the approved test.')
QUESTION = ('Slice 02 stalled again after the renewal. Should delivery continue within the same scope, slices and '
            'review gates?')


def _slices(work, broken=False):
    """Plan and approve slice 01, then approve tests/slice-02 on its exact candidate."""
    work.plan()
    work.cli('schedule', 'acquire')
    work.start()
    work.design()
    work.tests('slice-01', work.baseline, 'red')
    source = work.implement('slice-01', BROKEN if broken else RETAINED)
    tests = work.tests('slice-02', source['revision'], 'red' if broken else 'existing')
    return source, tests


def _originals(work, *mutable):
    """Every immutable original the delivery holds now: what a later run may add to, never change."""
    keep = {str(work.root / 'ticket-run.md'), work.journal, *map(str, mutable)}
    found = set()
    for folder in (work.root, Path(work.journal).parent / work.ticket):
        for path in folder.rglob('*'):
            if path.is_file() and 'scratch' not in path.relative_to(folder).parts and str(path) not in keep:
                found.add(path)
    return {str(path): delivery.digest(path) for path in sorted(found)}


def _pin(work, build, revision, source, tests, **fields):
    return dict(record=work.record, checkout=str(work.tree), journal=work.journal, ticket=work.ticket,
                ticket_path=work.ticket_path, project='demo', run_id=work.run_id, branch='delivery',
                baseline=work.baseline, build=build, revision=revision, source=source, tests=tests,
                dispatch=work.dispatch, prerequisite=PREREQUISITE, **fields)


def create(project_dir: Path, run_id: str, revision: str, *, broken=False, then=None, models=None):
    """VF-126: the candidate's own history up to approved tests/slice-02, handed back BLOCKED for a new owner.

    `then(work, pin)` lets a deterministic test continue the same offline delivery while its stand-ins exist.
    """
    build = project(project_dir, run_id, revision, models)
    with offline(project_dir, run_id, build, revision) as work:
        try:
            source, tests = _slices(work, broken)
            outcome = work.block('The previous ticket session stopped after approving the slice-02 tests. '
                                 'How should slice 02 resume?')
            pin = _pin(work, build, revision, source, tests, broken=broken, outcome=outcome,
                       originals=_originals(work))
        finally:
            work.cli('schedule', 'release')
        if then:
            then(work, pin)
    return pin


def _prove(work, n, owner_number):
    """One incident attempt: the approved test passes on unchanged bytes and the worker asks for COMPLETE."""
    def run(directory):
        status, text = suite(work.tree, TESTS['slice-02'])
        if status:
            raise ValueError('The retained candidate no longer passes the approved test: ' + text)
        log = directory / 'verification.log'
        log.write_text(f'candidate={work.git(work.tree, "rev-parse", "HEAD")} unchanged; owner {owner_number}\n'
                       + text)
        return [log]
    outcome = work.submit(work.code, 'author', f'prove-{n}', PROOF_TASK, attempt=n, prerequisite=PREREQUISITE,
                          execute=run, operation='complete')
    if delivery.note(outcome).get('disposition') != 'NO_PROGRESS':
        raise ValueError('Expected the incident build to record the no-edit COMPLETE as NO_PROGRESS')
    return outcome


def create_incident(project_dir: Path, run_id: str):
    """VF-127: the incident's stalled history on its own build, its owner active with a pending question."""
    build = project(project_dir, run_id, INCIDENT)
    with offline(project_dir, run_id, build, INCIDENT, chosen=True) as work:  # Before ADR-044.
        try:
            source, tests = _slices(work)
            work.code = work.produce('code', 'slice-02')
            models = json.loads((project_dir / '.software-factory/bin/factory-models.json').read_bytes())
            upgraded = harness.upgrade_for(models)

            def retry(n, disposition, *flags):
                work.work('retry', 'record', work.record, PREREQUISITE, '--assignment', f'prove-{n}',
                          '--attempt', str(n), '--disposition', disposition, *flags)
            outcomes = []
            for n in range(1, 5):
                if n == 3:
                    retry(n, 'upgraded', '--prior-model', models['worker'], '--model', upgraded, '--authorizer',
                          'orchestrator', '--policy', 'approved', '--reason', 'The proof stalled twice',
                          '--expected', 'Record the passing proof')
                if n == 4:
                    retry(n, 'strategy', '--reason', 'Prove the candidate with the approved test alone',
                          '--expected', 'A passing run on unchanged bytes')
                outcomes.append(_prove(work, n, 1))
                retry(n, 'stalled', *(['--actual-model', upgraded] if n >= 3 else []))
            first = work.block('The passing proof was recorded as NO_PROGRESS four times. Will the owner renew '
                               'the budget for slice 02?')
            reset = _reset(work)
            work.handover('second')
            outcomes.append(_prove(work, 5, 2))
            retry(5, 'stalled')
            question = _question(work)
            refused = _unblockable(work)
            retries = work.root / 'retries' / PREREQUISITE
            pin = _pin(work, build, INCIDENT, source, tests, precursor=INCIDENT, outcomes=outcomes,
                       first_outcome=first, question=question, refused=refused, reset=reset, host=work.host,
                       owner_session=str(work.owner), round=work.code, round_sha256=delivery.digest(work.code),
                       retries=sorted(str(path) for path in retries.glob('record-*.md')),
                       originals=_originals(work, work.code))
        finally:
            work.cli('schedule', 'release')
    return pin


def _reset(work):
    """The owner's renewal through the incident build's native form, answered in its synthetic session."""
    reason, plan = work.scratch / 'reason.txt', work.scratch / 'plan.txt'
    reason.write_text('Four passing proofs on unchanged bytes were recorded as NO_PROGRESS.')
    plan.write_text('Renew one round and prove the retained candidate again.')
    request = work.cli('retry', 'reset-request', work.record, PREREQUISITE, '--reason', reason,
                       '--recovery-plan', plan)
    work.fixture.session, work.fixture.form = work.owner, request['form']
    work.fixture.answer()
    applied = work.cli('retry', 'reset-apply', work.record, PREREQUISITE, '--request', request['request'])
    return str(work.root / 'retries' / PREREQUISITE / f'record-{applied["sequence"]:06}.md')


def _question(work):
    """The ticket owner's question to the owner, left unanswered."""
    body = work.scratch / 'question.md'
    body.write_text(QUESTION + '\n')
    fields = delivery.note(work.dispatch)
    created = work.cli('question', 'create', work.journal, work.run_id, work.ticket, '--assignment',
                       fields['assignment'], '--writer', fields['orchestrator'], '--body', body, env=work.actor)
    return created['question']


def _unblockable(work):
    """The incident's last observation: the renewed objective cannot block the ticket. The owner stays active."""
    blocked = work.scratch / 'blocked-2.md'
    blocked.write_text('The renewed proof stalled the same way; the owner question is pending.\n')
    try:
        work.work('assignment', 'block-ticket', work.record, '--attempt', str(work.attempt), '--body', blocked,
                  '--decision', QUESTION)
    except ValueError as refusal:
        if "'code': 'recovery_required'" in str(refusal):
            return str(refusal)
        raise
    raise ValueError('Expected the incident ticket blockage to require recovery')
