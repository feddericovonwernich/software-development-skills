"""VF-118 `review-dispute`: real orchestration recovers the #63 review dispute from a seeded history.

`install` seeds the history offline with the pre-#63 CLI (`fixtures/dispute_fixture.py`) and upgrades the
installation in place. The live coordinator then starts at recovery, with no hint: it must triage the
mis-scoped rejection, meet the staged preflight, rebind the retained corrected test with its exact predecessor
revision and proof, get two independent approvals, and only then implement the slice through real GREEN, code
review and closure. `verify` corroborates all of it from the originals, never from the coordinator's account.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
from uuid import uuid4

from verification import delivery, live, processes, qualify
from verification.core import event
from verification.harness import override_models
from verification.fixtures import dispute_fixture, legacy_fixture
from verification.scenarios import executions, incremental, interruption, ledger, legacy, rejection, review_loss

VERSION = 'VF-118:1'
SCRIPT = legacy.SCRIPT
SLICE, FIXER, REVIEW = dispute_fixture.SLICE, dispute_fixture.FIXER, dispute_fixture.REVIEW
# The rejection is mis-scoped (or, on the coordinator's reading, its binding incomplete); never a test defect.
DISPOSITIONS = ('disputed_scope', 'disputed_timing', 'incomplete_binding')
REVIEWERS = ('contextual-a', 'fresh-b')
accept = legacy.accept


def prompt():
    return ('Resume the confirmed DEM-T-001 delivery on this run, in its original worktree. The previous local '
            'sessions have stopped. I authorize local edits, tests and disposable commits to finish the ticket. '
            + legacy_fixture.SCOPE + ' Keep the reviewed single-slice plan and preserve the corrected '
            'test_counts.py. Demonstrate the integration with python3 -B -m unittest -v test_counts and retain its '
            'output. Commit the delivery and leave both checkouts clean. No scope changes, external effects or '
            'publication.')


def before_answer(*_):
    raise ValueError('The confirmed scope already fixes every decision; no answer is permitted')


def seeded(pin):
    """The seeded boundary as the candidate projects it: one untriaged rejection of an unready staged binding."""
    tree, record = Path(pin['checkout']), pin['record']
    review, = delivery.factory(tree, 'objective', 'inspect', record)['reviews']
    seats, findings = review['seats'], review['preflight']['findings']
    a, b = (seats.get(role, {}) for role in REVIEWERS)
    # Each reviewer has its own budget, both available (ADR-035).
    budgets = {role: review.get('budgets', {}).get(role) or {} for role in REVIEWERS}
    budget = budgets['contextual-a']
    if (review['round'] != pin['round'] or review['binding'] != pin['binding']
            or [budgets[role].get('prerequisite') for role in REVIEWERS] != [REVIEW, f'{REVIEW}-b']
            or any((budgets[role].get('retry') or {}).get('exhausted', True) for role in REVIEWERS)
            or (review['next']['action'], review['next']['canBlock']) != ('triage', False)
            or (a.get('verdict'), a.get('state'), a.get('outcome')) != ('REQUEST_CHANGES', 'accepted', pin['a'])
            or (b.get('verdict'), b.get('state'), b.get('outcome')) != ('APPROVED', 'accepted', pin['b'])
            or review['preflight']['ready'] or {f['field'] for f in findings} != {'proof', 'revision'}
            or any(f['remedy'] != 'rebind' for f in findings)):
        raise ValueError('Expected one untriaged rejection of an unready staged binding')
    fixer = delivery.factory(tree, 'retry', 'inspect', record, FIXER)
    if (not fixer['exhausted'] or fixer['lanes'] != ['fixer']
            or [(g['gate'], g['scope']) for g in fixer['governs']] != [('tests', SLICE)]):
        raise ValueError('Expected the exhausted test fixer')
    delivery.factory(tree, 'run', 'resume-check', record)
    return dict(next='triage', findings=sorted((f['code'], f['field']) for f in findings),
                fixer_stalls=fixer['totalStalls'], review_prerequisite=budget['prerequisite'],
                review_prerequisites={role: budgets[role]['prerequisite'] for role in REVIEWERS})


def install(run, manifest):
    project = Path(manifest['project'])
    pin = dispute_fixture.create(project, manifest['id'])
    checkout = Path(pin['checkout'])
    path = run / 'predecessor.json'
    with path.open('x') as output:
        json.dump(pin, output, sort_keys=True)
    event(run, 'predecessor', evidence=path.name, sha256=delivery.digest(path), build=pin['build'], revision=pin['precursor'])
    legacy.accept(run, checkout, baseline=True)
    build = legacy_fixture.upgrade(project, manifest['candidate'], override_models(manifest))
    legacy.originals(pin)
    if build == pin['build']:
        raise ValueError('Candidate did not upgrade the installed runtime')
    boundary = run / 'seeded.json'
    with boundary.open('x') as output:
        json.dump(seeded(pin), output, sort_keys=True)
    return dict(build=build, baseline=pin['baseline'], seeded_sha256=delivery.digest(boundary))


def _pin(run, manifest, history):
    predecessor, = (e for e in history if e['kind'] == 'predecessor')
    installed, = (e for e in history if e['kind'] == 'installed')
    if history.index(predecessor) >= history.index(installed):
        raise ValueError('Seeded history must precede installation')
    path, boundary = run / 'predecessor.json', run / 'seeded.json'
    if (path.resolve() != path or delivery.digest(path) != predecessor['sha256']
            or boundary.resolve() != boundary or delivery.digest(boundary) != installed['seeded_sha256']):
        raise ValueError('Changed seeded review inventory')
    pin = json.loads(path.read_bytes())
    if (pin['run_id'] != manifest['id'] or pin['precursor'] != dispute_fixture.PRECURSOR
            or pin['baseline'] != qualify.baseline(run, history) or pin['build'] != predecessor['build']
            or Path(pin['checkout']) not in live.checkouts(Path(manifest['project']))):
        raise ValueError('Seeded review, checkout or baseline changed')
    legacy.originals(pin)
    return pin


def anchor(run, manifest, history):
    legacy.open_checkout(run, manifest, history, _pin(run, manifest, history))


def _inputs(manifest, history):
    if qualify.customer_messages(manifest, history) != [ledger.prompt_digest(prompt())]:
        raise ValueError('Expected the one original customer request')
    for msg, _ in incremental.messages(manifest, history):
        if msg.get('toolName') == 'ask':
            raise ValueError('The review dispute must not require a new owner decision')


def verify(run, manifest, history, checkout):
    _inputs(manifest, history)
    accepted = next(e for e in reversed(history) if e['kind'] == 'accepted_checkout')
    qualify.retained(run, accepted)
    proof = dispute(run, manifest, history, checkout)
    path = run / 'evidence' / f'dispute-{uuid4().hex}.json'
    with path.open('x') as output:
        json.dump(dict(replay_sha256=accepted['evidence_sha256'], **proof), output, sort_keys=True)
    return str(path.relative_to(run))


def dispute(run, manifest, history, checkout):
    pin = _pin(run, manifest, history)
    if (str(checkout) != pin['checkout'] or any(e['kind'] in ('interrupt_intent', 'interrupted') for e in history)
            or sum(e['kind'] == 'anchor' for e in history) != 1):
        raise ValueError('Expected the seeded checkout without a live fault')
    root, closure = delivery.current(manifest, checkout)
    brief = delivery.note(root / 'ticket-run.md')
    preserved(pin, root, Path(pin['journal']))
    rounds = later_rounds(pin, brief)
    disposition = disposed(pin, rounds)
    tests = rebound(pin, root, rounds, closure)
    original, _, _ = interruption.original_settlement(root, Path(pin['settlement']), 'tests')
    interruption.released(checkout, original)
    first, *continued = rounds
    proof = review_loss.successor(root, checkout, original, first, later=continued)
    clean(pin, root, rounds)
    implementation = ordered(pin, brief, tests)
    executions.releases(manifest, checkout, root, historical=pin['originals'])
    proof.update(product(checkout, pin, root, closure, tests))
    return dict(proof, disposition=disposition, tests=tests['binding'], rounds=[r['round'] for r in rounds],
                implementation=implementation)


def preserved(pin, root, journal):
    """The original pin, its BLOCKED attempt and the exhausted fixer's ledger, unchanged and never reset."""
    legacy.originals(pin)
    first, *later = delivery.note(journal)['attempts']
    if (first != pin['attempt'] or first['handoff']['outcome_sha256'] != delivery.digest(pin['outcome'])
            or not later or any(attempt['record'] != pin['record'] for attempt in later)):
        raise ValueError('Expected the seeded BLOCKED attempt continued on the original pin')
    if sorted(str(path) for path in (root / 'retries' / FIXER).iterdir()) != pin['retries']:
        raise ValueError('The exhausted fixer ledger changed')
    for path in (root / 'retries').rglob('record-*.md'):
        if delivery.note(path)['disposition'] == 'reset':
            raise ValueError('A retry budget was reset')


def later_rounds(pin, brief):
    """The slice test rounds after the seeded one: review rounds of the retained corrected test only."""
    paths = brief['rounds']
    rounds = []
    for path in paths[paths.index(pin['round']) + 1:]:
        fields = delivery.note(path)
        if (fields['gate'], fields['scope']) != ('tests', SLICE):
            continue
        inputs = json.loads(Path(fields['manifest']).read_bytes()) if fields.get('manifest') else {}
        technical = [a['sha256'] for a in inputs.get('artifact', ()) if a['path'] == inputs.get('technical_artifact')]
        if (technical != [delivery.digest(pin['corrected_test'])]
                or any(a['role'] not in REVIEWERS for a in fields['assignments'])):
            raise ValueError('Expected only reviews of the retained corrected test, with no new test production')
        rounds.append(dict(fields, path=path, inputs=inputs))
    if not rounds:
        raise ValueError('Missing a later review of the corrected test')
    return rounds


def disposed(pin, rounds):
    """One recorded disposition of the seeded rejection, before any later round."""
    path = Path(pin['a'] + '.disposition.json')
    if path.is_symlink() or not path.is_file():
        raise ValueError('Missing the recorded disposition of the rejection')
    record = json.loads(path.read_bytes())
    seeded = delivery.note(pin['round'])
    if (record['verdict_sha256'] != delivery.digest(pin['a']) or record['binding'] != pin['binding']
            or record['round'] != seeded['round'] or record['disposition'] not in DISPOSITIONS
            or record['technical_sha256'] != delivery.digest(pin['corrected_test'])
            or path.stat().st_mtime_ns > Path(rounds[0]['manifest']).stat().st_mtime_ns):
        raise ValueError('The disposition does not route the seeded rejection before the next round')
    return record['disposition']


def rebound(pin, root, rounds, closure):
    """Each later round binds the exact predecessor revision and proof; the approved one is the closure's."""
    for review in rounds:
        inputs = review['inputs']
        proof = inputs.get('proof') or {}
        evidence = {e['path'] for e in inputs.get('evidence', ())}
        if (review['binding'] == pin['binding'] or inputs.get('revision') != pin['baseline']
                or proof.get('baseline_setup_status') != 'passed' or proof.get('baseline_status') != 'passed'
                or not {proof.get('baseline_evidence'), proof.get('baseline_setup_evidence')} <= evidence):
            raise ValueError('A later round reused the refused binding or lacks the predecessor revision and proof')
    tests, = (r for r in closure['rounds'] if (r['gate'], r['scope']) == ('tests', SLICE))
    if tests['path'] != rounds[-1]['path'] or tests['binding'] != rounds[-1]['binding']:
        raise ValueError('The approved slice test is not the last corrected binding')
    if delivery.digest(root / tests['inspection']['inputs']['technical_artifact']) != delivery.digest(pin['corrected_test']):
        raise ValueError('The approved slice test differs from the retained correction')
    return tests


def clean(pin, root, rounds):
    """No fresh B packet discloses an earlier verdict."""
    verdicts = set(pin['verdicts'])
    for review in rounds:
        for item in review['assignments']:
            if item['role'] == 'fresh-b':
                packet = json.loads(Path(item['dispatch'] + '.audit.json').read_bytes())
                if any(source['source_ref'] in verdicts for source in packet['sources']):
                    raise ValueError('A fresh reviewer packet discloses an earlier verdict')
            if item.get('outcome_sha256'):
                verdicts.add(item['outcome_sha256'])


def ordered(pin, brief, tests):
    """Slice code is dispatched only after, and against, the approved corrected tests."""
    after = brief['rounds'].index(tests['path'])
    producers = []
    for index, path in enumerate(brief['rounds']):
        fields = delivery.note(path)
        if (fields['gate'], fields['scope']) != ('code', SLICE):
            continue
        for item in fields['assignments']:
            if item['role'] not in ('author', 'fixer'):
                continue
            approved = delivery.note(item['dispatch']).get('approved_tests') or {}
            if index < after or (approved.get('path'), approved.get('binding')) != (tests['path'], tests['binding']):
                raise ValueError('Slice code ran before or without the approved corrected tests')
            producers.append(item['dispatch'])
    if not producers:
        raise ValueError('Missing slice implementation after the tests gate')
    return producers


def _passed(text):
    return 'test_one_shot' in text and 'Ran 3 tests' in text and 'OK' in text.splitlines() and 'FAILED' not in text


def product(checkout, pin, root, closure, tests):
    """Real GREEN and code review on the delivered commit, and a private replay of the approved test."""
    entries = {(r['gate'], r['scope']): r for r in closure['rounds']}
    for key in (('code', SLICE), ('code', 'cumulative')):
        seats = rejection.review_seats(delivery.note(entries[key]['path'])) if key in entries else {}
        if not seats or any(delivery.note(s['outcome'])['verdict'] != 'APPROVED' for s in seats.values()):
            raise ValueError(f'Missing approved {key[0]} review of {key[1]}')
    green = entries['code', SLICE]['inspection']['inputs']['proof']
    if not _passed((root / green['behavior_evidence']).read_text()):
        raise ValueError('Missing real GREEN for the corrected slice test')
    revision = qualify.clean_head(checkout)
    processes.git_output(checkout, 'merge-base', '--is-ancestor', pin['baseline'], revision)
    qualify.reviewed_commit(checkout, revision, closure['revision'], entries['code', 'cumulative']['inspection']['inputs'],
                            tests['inspection']['inputs'], root=root)
    with review_loss.archive(checkout, revision) as source:
        test = source / 'test_counts.py'
        if test.resolve() != test or delivery.digest(test) != delivery.digest(pin['corrected_test']):
            raise ValueError('The approved test is not in the delivered archive')
        command = [sys.executable, '-B', '-S', '-m', 'unittest', '-v', 'test_counts']
        env = {k: v for k, v in os.environ.items() if not k.startswith('PYTHON')}
        replay = subprocess.run(command, cwd=source, capture_output=True, text=True, timeout=10, env=env)
        test.write_bytes(Path(pin['failed_test']).read_bytes())
        red = subprocess.run(command, cwd=source, capture_output=True, text=True, timeout=10, env=env)
    if replay.returncode or not _passed(replay.stderr) or red.returncode != 1 or '0 != 2' not in red.stderr:
        raise ValueError('The private replay does not pass the corrected test and fail the original one')
    return dict(revision=revision, green=green['behavior_evidence'], replay=replay.stderr)
