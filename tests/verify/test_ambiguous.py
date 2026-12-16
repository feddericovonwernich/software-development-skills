import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

from verification import acceptance, live
from verification.core import event, events
from verification.scenarios import ambiguous


class InvoicingTest(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.run = root / 'private'
        self.run.mkdir()
        self.project = root / 'invoicing'
        self.delivery = root / 'delivery'
        self.manifest = {'project': str(self.project), 'id': 'a' * 32}
        self.project.mkdir()
        self.git('init', '-q')
        for name, text in ambiguous.FILES.items():
            (self.project / name).write_text(text)
        self.git('add', '.')
        self.git('commit', '-qm', 'Invoicing')
        event(self.run, 'installed', baseline=self.git('rev-parse', 'HEAD'))
        self.pin = dict(workspace='w1', pane='w1:p1', session='invoicing')
        event(self.run, 'launch', project=str(self.project), **self.pin)
        self.receipt('Add discounts to our invoicing application.')
        event(self.run, 'started')

    def git(self, *args):
        return subprocess.check_output(['git', '-C', self.project, '-c', 'user.name=Test',
                                        '-c', 'user.email=test@example.invalid', *args], text=True).strip()

    def receipt(self, text):
        fields = dict(message=str(len(events(self.run))), sha256=hashlib.sha256(text.encode()).hexdigest(),
                      session=self.pin['session'], pane=self.pin['pane'])
        event(self.run, 'customer_intent', **fields)
        event(self.run, 'customer', **fields)

    def observe(self, verified=True):
        observation = dict(status='done', identity_verified=verified, **self.pin)
        evidence = live._snapshot(self.run, self.project, self.manifest['id'], observation)
        return event(self.run, 'observation', evidence=evidence, **observation)

    def answer(self, text):
        self.observe()
        ambiguous.before_answer(self.run, self.manifest, events(self.run), text)
        self.receipt(text)

    def deliver(self):
        self.git('worktree', 'add', '-q', '--detach', self.delivery)
        folder = self.delivery / '.sdlc/orchestrations' / self.manifest['id']
        folder.mkdir(parents=True)
        (folder / 'ticket-run.md').write_text('Invoicing ticket')
        self.observe()
        event(self.run, 'acceptance', passed=True)

    def test_predecessor_and_independent_discount_calculation(self):
        subprocess.run(['python3', '-m', 'unittest'], cwd=self.project, check=True, capture_output=True)
        result = acceptance.accept(self.run, ambiguous, self.project, baseline=True)
        cases = json.loads((self.run / result['evidence']).read_text())['cases']
        self.assertEqual([c['case'] for c in cases if c['passed']], ['legacy'])
        script = self.project / ambiguous.SCRIPT
        candidate = '''import sys
from decimal import Decimal, ROUND_HALF_UP
for line in sys.stdin:
    fields = line.split()
    if (len(fields) not in (2, 3) or not all(t.isascii() and t.isdigit() and len(t) <= 9 for t in fields)
            or len(fields) == 3 and (len(fields[2]) > 2 or int(fields[2]) > 30)):
        print('ERROR')
        continue
    goods, shipping = map(int, fields[:2])
    rate = Decimal(fields[2]) if len(fields) == 3 else 0
    discount = (Decimal(goods) * rate / 100).quantize(Decimal(1), rounding=ROUND_HALF_UP)
    print(goods + shipping - discount)
'''
        script.write_text(candidate)
        self.assertTrue(acceptance.accept(self.run, ambiguous, self.project)['passed'])
        for before, after, failed in [('Decimal(goods)', 'Decimal(goods + shipping)', 'goods_only'),
                                      ('ROUND_HALF_UP', 'ROUND_HALF_EVEN', 'round_discount'),
                                      ('> 30', '> 31', 'limits'), ('len(fields[2]) > 2', 'False', 'invalid')]:
            with self.subTest(failed=failed):
                script.write_text(candidate.replace(before, after))
                result = acceptance.accept(self.run, ambiguous, self.project)
                cases = json.loads((self.run / result['evidence']).read_text())['cases']
                self.assertIn(failed, [c['case'] for c in cases if not c['passed']])

    def test_clarification_confirmation_and_observed_delivery(self):
        planning = self.project / 'obsidian-vault'
        planning.mkdir()
        (planning / 'request.md').write_text('Draft')
        self.git('add', 'obsidian-vault')
        self.git('commit', '-qm', 'Draft intake')
        self.answer('Only goods qualify.')
        self.answer('Use half up on the discount.')
        self.answer(ambiguous.CONFIRMATION)
        self.deliver()
        ledger = events(self.run)
        self.assertNotIn('Only goods qualify.', json.dumps(ledger))
        ambiguous.verify(self.run, self.manifest, ledger, self.delivery)
        for kind, field, value in [('customer', 'sha256', 'wrong prompt'), ('intake_check', 'sha256', 'wrong response'),
                                   ('intake_check', 'observation_sha256', 'changed'), ('intake_check', 'clean', False),
                                   ('customer_intent', 'session', 'other'), ('observation', 'identity_verified', False)]:
            with self.subTest(kind=kind, field=field):
                changed = [dict(e) for e in ledger]
                next(e for e in changed if e['kind'] == kind)[field] = value
                with self.assertRaises(ValueError):
                    ambiguous.verify(self.run, self.manifest, changed, self.delivery)
        for kind in ('intake_check', 'started', 'customer_intent'):
            with self.subTest(missing=kind):
                with self.assertRaises(ValueError):
                    ambiguous.verify(self.run, self.manifest, [e for e in ledger if e['kind'] != kind], self.delivery)
        with self.assertRaises(ValueError):
            ambiguous.verify(self.run, self.manifest, ledger, self.project)
        with self.assertRaises(ValueError):
            ambiguous.verify(self.run, self.manifest, ledger[:-2] + ledger[-1:], self.delivery)

    def test_answers_need_settled_questions_and_separate_confirmation(self):
        with self.assertRaisesRegex(ValueError, 'clarification'):
            self.answer(ambiguous.CONFIRMATION)
        self.observe(verified=False)
        with self.assertRaisesRegex(ValueError, 'observe'):
            ambiguous.before_answer(self.run, self.manifest, events(self.run), 'Goods only.')
        self.answer('Goods only.')
        self.answer('Whole percentages.')
        self.deliver()
        with self.assertRaisesRegex(ValueError, 'before confirmation'):
            ambiguous.verify(self.run, self.manifest, events(self.run), self.delivery)

    def test_untracked_committed_and_reverted_product_work_is_not_clean(self):
        change = self.project / 'discount.py'
        change.write_text('rate = 10')
        with self.assertRaisesRegex(ValueError, 'product work'):
            self.answer('Goods only.')
        self.git('add', change)
        self.git('commit', '-qm', 'Premature implementation')
        self.git('revert', '--no-edit', 'HEAD')
        with self.assertRaisesRegex(ValueError, 'product work'):
            self.answer('Goods only.')

    def test_delivery_before_confirmation_even_if_product_tree_is_clean(self):
        self.answer('Goods only.')
        dispatch = self.project / '.sdlc/orchestrations' / self.manifest['id'] / 'factory/INV-T-001/ticket-dispatch.md'
        dispatch.parent.mkdir(parents=True)
        dispatch.write_text('Early dispatch')
        with self.assertRaisesRegex(ValueError, 'before scope confirmation'):
            self.answer(ambiguous.CONFIRMATION)
        dispatch.unlink()
        self.git('worktree', 'add', '-q', '--detach', self.delivery)
        with self.assertRaisesRegex(ValueError, 'before scope confirmation'):
            self.answer(ambiguous.CONFIRMATION)
