"""Rounds of a factory run that a checker rules on (ADR-051): both seats report, and the ruling decides."""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import sys
from unittest.mock import patch

from support.cli import FACTORY
from support.continuity import bind
from support.execution import authority
from support.handoff import digest, metadata
from support import ROOT, transcripts
from support.publishing import PublishingFixture
from verification import processes

sys.path.insert(0, str(FACTORY.parent))
from factorylib.cli import _lanes

FIXER_CHECK = (ROOT / 'resources/skills/software-development/sdlc-orchestrator/references/checked-review/fixer-check.md').read_text().strip()
QUOTED = 'tests/test_summary.py:1 says "assert summary([]) == 0".'


def finding(identity='F1', mark='now', **changes):
    return dict(dict(id=identity, mark=mark, title=f'Problem {identity}', why='The empty count is not checked.',
                     places='test_summary.py:1', data_risk=False), **changes)


def item(identity, state, *sources, **changes):
    fix = {'BLOCK': 'Assert the empty count.', 'GAP': 'Add a test that fails without the count.',
           'UNPROVEN': 'Run the demo with an empty list.'}.get(state, '')
    return dict(dict(id=identity, state=state, title=f'Item {identity}', why=QUOTED, places='test_summary.py:1', fix=fix,
                     **{'from': list(sources)}, data_risk=False, untestable=False), **changes)


def ref(verdict, identity='F1'):
    """How a ruling names one finding of an accepted verdict."""
    return f'{digest(Path(verdict))}:{identity}'


def _native(data):
    return json.dumps(data, separators=(',', ':'), ensure_ascii=False).encode()


def _fingerprint(*fields):
    return hashlib.sha256(_native(fields)).hexdigest()


class ReviewerSeries:
    """The native originals of one decision's contextual reviewer. Each round's session is closed when the next round
    comes, so a fresh one replaces it, as the native tools record that."""

    def __init__(self, delivery):
        self.delivery, self.last = delivery, None

    def start(self, launch, token):
        """Write the reservation and the host of a reserved launch."""
        path = self.path(launch)
        path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        assignment = {key: launch[key] for key in ('name', 'assignment_id', 'attempt', 'gate', 'round', 'review_scope',
                                                   'review_binding_id', 'run', 'ticket', 'dispatch', 'verdict', 'audit_manifest')}
        assignment.update(series=path.parent.name, host_start=str(path), dispatch_digest=launch['sha256'],
                          audit_digest=launch['audit_sha256'], review_token=token,
                          review_pair_id=_fingerprint(*(launch[key] for key in ('run', 'ticket', 'gate', 'round',
                                                                                'review_binding_id'))))
        if self.last:
            assignment.update(restart_reason='pane_lost', **self.last)
        path.write_bytes(_native(assignment))
        session = f"reviewer-{launch['assignment_id']}"
        host = dict(pane='w9:p1', workspace='w9', session=session, name=launch['name'], reservationDigest=digest(path),
                    instance=dict(pid=2**31 - 1, start='1', scope=processes.scope()))
        receipt = Path(f'{path}.host.json')
        receipt.write_bytes(_native(host))
        bind(launch['dispatch'], host['pane'], session)
        return path, assignment, host, receipt

    def path(self, launch):
        if self.last:
            return Path(self.last['restart_from']).with_name(
                f"{self.last['preceding_assignment_id']}.{self.last['preceding_attempt']}.next.json")
        series = _fingerprint(*(launch[key] for key in ('run', 'ticket', 'gate', 'review_scope')))
        return self.delivery / 'review-control' / series / 'start.json'

    def settle(self, started, launch, outcome):
        path, assignment, host, receipt = started
        settled = path.with_name(f"{launch['assignment_id']}.{launch['attempt']}.settled.json")
        settled.write_bytes(_native(dict(host, assignment=assignment, turn='closed-turn', hostDigest=digest(receipt),
                                         verdictDigest=digest(outcome))))
        self.last = dict(restart_from=str(path), preceding_assignment_id=launch['assignment_id'],
                         preceding_attempt=launch['attempt'], preceding_host_digest=digest(receipt),
                         preceding_settlement_digest=digest(settled), preceding_reservation_digest=digest(path),
                         preceding_verdict_digest=digest(outcome))


class CheckedFixture(PublishingFixture):
    """A managed ticket on the full path, with its architecture approved. Each decision's rounds count on from 1."""
    staged = native = False

    def setUp(self):
        super().setUp()
        f = self.launch_ticket()
        self.factory_cli = f.factory
        self.call('run', 'route', self.record, '--mode', 'full', '--predecessor', 'present', '--replay-required',
                  *(['--staged'] if self.staged else []), '--reason', 'Checked rounds')
        f.round = Path(self.call('round', 'create', self.record, 'inputs', '1', '--binding', 'a' * 64,
                                 '--decision', 'Capture inputs')['round'])
        self.transition('In Progress', '--preflight')
        f.base = f.commit_summary('No summary\n')
        self.git('push', '-q', 'origin', 'HEAD:main', cwd=self.worktree)
        f.head = f.commit_summary('Show all run counts, including zero\n')
        f.retain_inputs()
        self.numbers, self.attempts, self.producers, self.series = {}, {}, {}, {}
        self.architecture = self.approved_architecture() if self.native else f.review('architecture')

    def approved_architecture(self, **options):
        """An approved architecture round whose reviewer has native originals, so that a later one can follow it."""
        self.evidence = options.get('inputs', self.reviews.final)[1]
        entry = self.reviews.review('architecture', approve=False, **options)
        self.both(Path(entry['path']))
        return entry

    def call(self, *args, **expected):
        return self.reviews.factory(*args, **expected)

    def number(self, gate, scope):
        self.numbers[gate, scope] = self.numbers.get((gate, scope), 0) + 1
        return self.numbers[gate, scope]

    def producing(self, gate, scope='ticket', **expected):
        """A round for a producer of this decision; a refused one takes no number."""
        number = self.number(gate, scope)
        expected = dict(status=1, **expected) if expected else {}
        made = self.call('round', 'create', self.record, gate, str(number), '--scope', scope, '--decision', 'Produce',
                         '--binding', 'a' * 64, **expected)
        if expected:
            self.numbers[gate, scope] -= 1
            return None
        return Path(made['round'])

    def prepare_lane(self, path, role, **expected):
        """Prepare the lane's next attempt; expected describes a refusal, which spends no attempt."""
        key = str(path), role
        self.attempts[key] = attempt = self.attempts.get(key, 0) + 1
        name = f"{role}-{Path(path).parent.parent.name}-{Path(path).parent.name}-{attempt}"
        fields = metadata(path)
        body = self.reviews.root / 'body.md'
        body.write_text(f'Work on {name}.\n')
        prepared = self.call('dispatch', 'prepare', path, role, '--assignment', name, '--attempt', str(attempt), '--body', body,
                             '--prerequisite', f"{fields['gate']}-{fields['scope']}-{role}", **expected)
        if expected:
            self.attempts[key] -= 1
            return None
        return dict(prepared, assignment=name, attempt=attempt, path=path, role=role)

    def reserve(self, prepared, **expected):
        return self.call('dispatch', 'reserve', prepared['dispatch'], '--digest', prepared['sha256'], **expected)

    def accepted(self, prepared, **expected):
        self.call('handoff', 'accept', prepared['path'], prepared['assignment'], str(prepared['attempt']), '--writer',
                  prepared['writer'], '--digest', digest(Path(prepared['outcome'])), **expected)
        return Path(prepared['outcome'])

    def produce(self, gate, scope='ticket', *, role='author', reasons=None, evidence=None, **fields):
        """An accepted producer attempt on its own round."""
        prepared = self.prepare_lane(self.producing(gate, scope), role)
        return self.complete(prepared, evidence or self.reviews.final[1], reasons, **fields)

    def complete(self, prepared, entry, reasons=None, **fields):
        """Publish and accept a producer's outcome."""
        decision = metadata(prepared['path'])
        source = self.reviews.root / 'fields.json'
        source.write_text(json.dumps(dict(writer=prepared['writer'], status='COMPLETE', evidence=[entry], **fields,
                                          **({'gap_reasons': reasons} if reasons is not None else {}))))
        outcome = Path(prepared['outcome'])
        self.call('artifact', 'publish', self.record, outcome.relative_to(self.reviews.delivery), '--fields', source,
                  '--body', self.reviews.root / 'body.md')
        self.accepted(prepared)
        self.producers.setdefault((decision['gate'], decision['scope']), []).append(outcome)
        return prepared

    def version_of(self, name, of_slice=False):
        """Another version of the tests with its own fresh baseline observation: (inputs, evidence). The change does not exist
        yet, so only a slice, which binds the commit before it, has a revision."""
        f = self.reviews
        test = f.retain(f'test_{name}.py', f'assert summary([]) == 0  # {name}\n')
        inputs, evidence = f.bind(name, f.base, f'{f.base} {name}: setup passed; the count is missing\n')
        if not of_slice:
            del inputs['revision']
        return {**inputs, 'artifact': [test], 'technical_artifact': test['path'], 'proof': f.baseline_proof(evidence)}, evidence

    def open_review(self, gate, inputs, scope='ticket', **expected):
        number = self.number(gate, scope)
        path = self.reviews.bound_review(gate, scope, number, 'full', inputs, self.producers.get((gate, scope), []), **expected)
        if expected:
            self.numbers[gate, scope] -= 1
        return path

    def round_of_tests(self, name='first', *, role='author', reasons=None):
        """A tests/ticket review round of a new version, after its producer."""
        inputs, evidence = self.version_of(name)
        self.produce('tests', role=role, reasons=reasons, evidence=evidence)
        self.evidence, self.last_inputs = evidence, inputs
        return self.open_review('tests', inputs)

    def round_of_code(self):
        """A code/ticket review round over the approved tests, after an author who built the change."""
        f = self.reviews
        test, product = self.last_inputs['artifact'][0], f.root / 'summary'
        f.rerun('built')  # Evidence of the built candidate, seen by no earlier round.
        self.evidence, built = f.final[1], product.read_bytes()
        path = self.producing('code')
        product.write_text('No summary\n')
        prepared = self.prepare_lane(path, 'author')
        product.write_bytes(built)
        self.complete(prepared, self.evidence)
        return self.open_review('code', dict(f.final[0], artifact=[f.artifacts[f.head], test], technical_artifact=test['path']))

    def close_checked(self, tests, code, **expected):
        """Check the closure over the approved rounds of tests and code."""
        def entry(path):
            fields = metadata(path)
            return dict(manifest=fields['manifest'], binding=fields['binding'], path=str(path))
        self.closing = [self.architecture, entry(tests), dict(entry(code), revision=self.reviews.head)]
        return self.reviews.check('full', self.closing, **expected)

    def verdict(self, path, role, verdict='APPROVED', findings=(), *, prepared=None, accept=True, **expected):
        prepared = prepared or self.prepare_lane(path, role)
        if role == 'contextual-a' and not expected and accept:
            return self.contextual(prepared, verdict, findings)
        return self.submit_verdict(prepared, verdict, findings, accept, **expected)

    def contextual(self, prepared, verdict, findings):
        """The contextual reviewer's launch, verdict and closed turn, as the native tools record them."""
        fields = metadata(prepared['path'])
        series = self.series.setdefault((fields['gate'], fields['scope']), ReviewerSeries(self.reviews.delivery))
        token = self.call('review', 'resolve', prepared['dispatch'])['token']
        with patch.dict(os.environ, SOFTWARE_FACTORY_EXECUTION_PROTOCOL='1'):
            launch = self.call('dispatch', 'reserve', prepared['dispatch'], '--digest', prepared['sha256'], '--review-token', token)
        started = series.start(launch, token)
        with patch.dict(os.environ, dict(
                authority(launch), SOFTWARE_FACTORY_COMPONENT='worker', SOFTWARE_FACTORY_WORKER_NAME=launch['name'],
                SOFTWARE_FACTORY_ASSIGNMENT_ID=launch['assignment_id'], SOFTWARE_FACTORY_DISPATCH=launch['dispatch'],
                SOFTWARE_FACTORY_DELIVERY_RECORD=str(self.record), SOFTWARE_FACTORY_TICKET_ID=launch['ticket'],
                SOFTWARE_FACTORY_RUN_ID=launch['run'], SOFTWARE_FACTORY_ATTEMPT=launch['attempt'])):
            self.call('execution', 'activate', launch['dispatch'])
            self.submit_verdict(prepared, verdict, findings, False)
            self.call('execution', 'release', launch['dispatch'])
        series.settle(started, launch, Path(prepared['outcome']))
        return self.accepted(prepared)

    def submit_verdict(self, prepared, verdict, findings, accept, **expected):
        root = self.reviews.root
        (root / 'findings.json').write_text(json.dumps(list(findings)))
        (root / 'cited.json').write_text(json.dumps([self.evidence] if verdict != 'BLOCKED' and self.evidence else []))
        cited = ('--evidence', root / 'cited.json') if self.evidence or verdict == 'BLOCKED' else (
            '--evidence-not-applicable', 'Nothing runs in a plan')
        # Always with a list, as a harness sends it that fills in every optional field, also where no round asks for one.
        self.call('artifact', 'verdict', prepared['dispatch'], '--verdict', verdict, '--body', root / 'body.md',
                  *cited, '--findings', root / 'findings.json', **expected)
        return prepared if expected or not accept else self.accepted(prepared)

    def both(self, path, a='APPROVED', b='APPROVED', found_a=(), found_b=()):
        """Both seats' accepted verdicts: (A's outcome, B's)."""
        def found(verdict, listed):
            return listed or ([] if verdict == 'APPROVED' else [finding()])
        return (self.verdict(path, 'contextual-a', a, found(a, found_a)), self.verdict(path, 'fresh-b', b, found(b, found_b)))

    def rule(self, path, items=(), *, prepared=None, accept=True, issues=(), **expected):
        """issues: a list, also where the ruling writes none, or None to leave it out."""
        prepared = prepared or self.prepare_lane(path, 'checker')
        source, written = self.reviews.root / 'items.json', self.reviews.root / 'issues.json'
        source.write_text(json.dumps(list(items)))
        written.write_text(json.dumps(list(issues or [])))
        self.call('artifact', 'ruling', prepared['dispatch'], '--items', source, *(['--issues', written] if issues is not None else []),
                  '--body', self.reviews.root / 'body.md', **expected)
        return prepared if expected or not accept else self.accepted(prepared)

    def closes_item_by_item(self):
        """The delivery is one from before the last look: its brief pins no rule for its leftovers."""
        path = self.reviews.delivery / 'ticket-run.md'
        fields, body = metadata(path), path.read_text().rpartition('\n---\n')[2]
        del fields['last_look']
        path.write_text(f'---\n{json.dumps(fields)}\n---\n{body}')

    def ask_owner(self, *question, **expected):
        """The form the coordinator shows the owner for a checked decision."""
        return self.cli('review', 'answer-request', self.record, *question, **expected)

    def ask_item(self, path, identity, text='An empty list counts as zero.', **expected):
        answer = self.base / 'answer.md'
        answer.write_text(text)
        return self.ask_owner(path, '--item', identity, '--answer', answer, **expected)

    def owner_says(self, request, *, approved=True, **expected):
        """The owner answers the form, and the coordinator records it."""
        self.calls += 1
        call = f'call-{self.calls}'
        transcripts.write(self.session, [transcripts.omp_ask(request['form'], call), transcripts.omp_answer(
            'review_answer', 'Record this as my answer', approved=approved, call=call)])
        return self.cli('review', 'answer-apply', self.record, '--request', request['request'], **expected)

    def stalled(self, prepared, **expected):
        """The lane's attempt ends without a result: its dispatch is settled and its stall recorded."""
        self.call('dispatch', 'settle', prepared['dispatch'], '--authorized', '--never-launched', '--reason', 'The session ended')
        self.record_lane(prepared, 'stalled', **expected)

    @contextmanager
    def claimed(self, path):
        """A claim beside each dispatch of a round that this fixture never launched, for a reader that asks for it."""
        claims = [claim for row in metadata(Path(path))['assignments'] if not (claim := Path(row['dispatch'] + '.launch.json')).exists()]
        for claim in claims:
            claim.write_text('{}')
        try:
            yield
        finally:
            for claim in claims:
                claim.unlink()

    def exhaust_checker(self, path):
        """Every attempt of a round's checker ends without a result, until only the owner can renew its budget."""
        for _ in range(2):
            self.stalled(self.prepare_lane(path, 'checker'))
        name = f'checker-{Path(path).parent.parent.name}-{Path(path).parent.name}'
        slot = dict(path=path, role='checker', assignment=f'{name}-3', attempt=3)
        self.record_lane(slot, 'strategy', '--reason', 'Another way', '--expected', 'A ruling')
        self.stalled(self.prepare_lane(path, 'checker'))
        # The checker already runs on the model an upgrade leads to, so its last attempt keeps it (ADR-034). An upgrade is
        # offered as for every lane; recording it names the one that this lane takes.
        fields, model = metadata(Path(path)), _lanes.lane('reviewChecker')['model']
        self.assertIn('upgrade', self.call('retry', 'inspect', self.record, f"{fields['gate']}-{fields['scope']}-checker")['actions'])
        self.record_lane(dict(slot, assignment=f'{name}-4', attempt=4), 'retained', '--seat', 'reviewChecker', '--prior-model', model,
                         '--model', model, '--reason', 'Two stalls', '--expected', 'A ruling', '--authorizer', 'factory-policy',
                         '--policy', 'one retention')
        last = self.prepare_lane(path, 'checker')
        self.call('dispatch', 'settle', last['dispatch'], '--authorized', '--never-launched', '--reason', 'The session ended')
        self.record_lane(last, 'stalled', '--actual-model', model)

    def record_lane(self, prepared, disposition, *options, **expected):
        fields = metadata(prepared['path'])
        return self.call('retry', 'record', self.record, f"{fields['gate']}-{fields['scope']}-{prepared['role']}", '--assignment',
                         prepared['assignment'], '--attempt', str(prepared['attempt']), '--disposition', disposition, *options, **expected)

    def before_the_rule(self, name, verdict='REQUEST_CHANGES'):
        """A review round as an earlier build wrote it, with the fresh reviewer's plain verdict: (its path, the verdict)."""
        path = self.round_of_tests(name, role='fixer' if self.producers else 'author')
        fields, body = metadata(path), path.read_text().rpartition('\n---\n')[2]
        del fields['ruling_rule']
        path.write_text(f'---\n{json.dumps(fields)}\n---\n{body}')
        prepared, root = self.prepare_lane(path, 'fresh-b'), self.reviews.root
        (root / 'cited.json').write_text(json.dumps([self.evidence]))
        self.call('artifact', 'verdict', prepared['dispatch'], '--verdict', verdict, '--body', root / 'body.md', '--evidence',
                  root / 'cited.json')
        return path, self.accepted(prepared)

    def rejected(self, name, state='BLOCK', **changes):
        """A round of tests whose ruling gives one item this state."""
        path = self.round_of_tests(name, role='fixer' if self.producers else 'author')
        a, _ = self.both(path, a='REQUEST_CHANGES')
        self.rule(path, [item('T1', state, ref(a), **changes)])
        return path

    def gate(self, path, **expected):
        return self.call('gate', 'check', path, '--binding', metadata(path)['binding'], **expected)

    def refused_gate(self, path, code='review_not_approved'):
        self.gate(path, status=1, violation=code)

    def statuses(self):
        found = self.call('objective', 'inspect', self.record)['reviews']
        return {(status['gate'], status['scope']): status for status in found}

    def next(self, gate='tests', scope='ticket'):
        """The review status's next step for one decision, or None once it is approved."""
        status = self.statuses().get((gate, scope))
        return status and status['next']
