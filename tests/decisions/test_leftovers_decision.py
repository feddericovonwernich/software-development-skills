"""What a ticket may leave behind, and which end counts (ADR-051). A round that approves holds nothing back, so before this
a gap or a doubt that did not block was only a line in a review file. These are the rules without a CLI."""
from pathlib import Path
import sys
import unittest

from support.cli import FACTORY

sys.path.insert(0, str(Path(FACTORY).parent))
from factorylib.core import Failure
from factorylib.delivery.gate import decided_item, item_subject, owner_answer, rounds_subject
from factorylib.delivery.ticket import (
    check_debt_ticket, check_issue, leftover_end, leftover_goes, leftover_marker, leftover_text, leftovers, require_end,
    require_ends, require_finished, require_issue_chosen, require_publishable, require_ruled, with_owner,
)

URL = 'https://github.com/acme/app/issues/7'


def entry(identity='T1', state='LATER', ruling='r1', **changes):
    item = dict(dict(id=identity, state=state, title='Empty lists', why='It counts one.', places='a.py:1', fix='Count zero.',
                     data_risk=False, untestable=False, **{'from': []}), **changes)
    return dict(gate='tests', scope='ticket', round='x', order=0, ruling=ruling, item=item, carried=False)


def answered(goes, ruling='r1', identity='T1'):
    return dict(kind='leftover', ruling=ruling, item=identity, goes=goes)


class Refusing(unittest.TestCase):
    def refused(self, code, call, *args):
        with self.assertRaises(Failure) as caught:
            call(*args)
        self.assertEqual(caught.exception.code, code)
        return str(caught.exception)


class LeftoversDecisionTest(Refusing):
    def test_only_a_ruling_ends_a_finding_a_block_or_a_question(self):
        """N3, B2, P1."""
        require_ruled([entry()], [])
        self.assertIn('Lost', self.refused('invalid_closure', require_ruled, [], [dict(title='Lost', gate='tests', scope='plan')]))
        for state in ('BLOCK', 'OWNER'):
            self.assertIn('T1', self.refused('invalid_closure', require_ruled, [entry(state=state)], []))

    def test_an_end_holds_for_the_ruling_that_left_the_item(self):
        """B7: a later ruling that leaves the same item asks for its end again, and names the issue it already has."""
        filed = leftover_end(entry(), 'issue', URL, 1)
        self.assertEqual(leftovers([entry()], [filed], [])[0]['end'], dict(kind='issue', at=URL))
        again, = leftovers([entry(ruling='r2')], [filed], [answered('elsewhere')])
        self.assertEqual((again['end'], again['filed_before']), (None, URL))
        self.refused('invalid_closure', require_ends, [again])

    def test_a_question_that_is_open_ends_the_ticket_and_not_the_run(self):
        """O11, C6."""
        asked = leftovers([entry()], [leftover_end(entry(), 'owner', 'The text', 1)], [])
        require_ends(asked)
        self.assertEqual(len(with_owner(asked)), 1)
        self.assertIn('T1', self.refused('leftovers_open', require_finished, {'DEM-1': ['T1'], 'DEM-2': []}))
        require_finished({'DEM-1': []})

    def test_a_real_problem_has_no_other_place_than_an_issue(self):
        """C6: "don't file" is no end for it."""
        self.refused('answer_not_due', leftover_goes, entry(), 'nowhere')
        self.assertEqual(leftover_goes(entry(state='UNPROVEN', fix='Run it.'), ' a  list ')['goes'], 'a list')
        self.refused('invalid_answer', leftover_goes, entry(state='UNPROVEN'), ' ')

    def test_the_owner_decides_before_an_unproven_or_private_item_is_written_anywhere(self):
        for item in (entry(state='UNPROVEN'), entry(state='GAP', data_risk=True)):
            unasked, = leftovers([item], [], [])
            self.refused('owner_answer_required', require_end, unasked, 'issue')
            require_end(unasked, 'owner')
            require_end(leftovers([item], [], [answered('issue')])[0], 'issue')
            kept, = leftovers([item], [leftover_end(item, 'owner', 'The text', 1)], [answered('the vault')])
            self.assertEqual(kept['end'], dict(kind='kept', at='the vault'))
            self.refused('leftover_ended', require_end, kept, 'issue')

    def test_only_an_open_issue_with_the_items_marker_counts(self):
        marker = leftover_marker('DEM-1', 'T1')
        found = dict(url=URL, body=f'Text {marker}', state='open', pull_request=False)
        check_issue(found, URL, marker)
        for wrong in (dict(body='Text'), dict(state='closed'), dict(pull_request=True), dict(url=URL + '1')):
            self.refused('leftover_issue', check_issue, dict(found, **wrong), URL, marker)
        self.assertNotEqual(marker, leftover_marker('DEM-2', 'T1'))
        self.assertNotIn('DEM', marker)
        check_debt_ticket(f'Work Type: Tech Debt\n\n{marker}', 'DEM-3', marker)
        self.refused('leftover_ticket', check_debt_ticket, f'Work Type: Bug\n{marker}', 'DEM-3', marker)

    def test_the_text_says_what_is_known_and_nothing_of_the_run(self):
        item = entry(why='/w/src/a.py and /w/.sdlc/runs/1/x.log, see http://localhost:3000/trace/9 and @someone or `@decorator`.',
                     steps='Run it.', expected='0', actual='1', impact='A wrong count.', rule='AC1')
        title, body = leftover_text(item, 'DEM-1', dict(revision='abc'), [dict(title='Count', why='One too many.', places='')], ['/w'], '/me')
        for gone in ('/w/', '.sdlc', 'localhost', ' @someone'):
            self.assertNotIn(gone, body)
        for kept in ('src/a.py', '`@decorator`', '## Steps', '## Expected', '## Actual', '## Impact', '## Rule', '`abc`', 'One too many.'):
            self.assertIn(kept, body)
        self.assertEqual(title, 'Empty lists')
        title, body = leftover_text(entry(state='UNPROVEN', fix='Run it once.'), 'DEM-1', {}, [], [], '/me')
        self.assertTrue(title.startswith('Check: '))
        self.assertIn('is not proven', body)
        self.assertNotIn('What happens', body)
        self.refused('credential_outgoing', require_publishable, 'Token', 'ghp_' + 'a' * 36)


    def written(self, text, **changes):
        fields = {name: text for name in ('title', 'why', 'places', 'fix', 'steps', 'expected', 'actual', 'impact', 'rule')}
        source = dict(title=text, why=text, places=text)
        return '\n'.join(leftover_text(entry(**fields), 'DEM-1', {}, [source], ['/srv/w'], '/srv/me'))

    def test_no_field_names_a_machine_or_its_network(self):
        for private in ('/home/jo/notes/a.txt', '/Users/jo/a.txt', '~/a.txt', '~jo/a.txt', '/tmp/run-1/a.txt', '/mnt/c/Users/jo/a.txt', '/var/folders/x/a.txt',
                        '/root/a.txt', 'file:///home/jo/a.txt', r'C:\Users\jo\a.txt', '/srv/me/other/a.txt', 'http://localhost:3000/trace',
                        'https://langfuse:3000/trace', 'http://10.0.0.7/x', 'http://192.168.1.4:8080', 'https://git.corp.internal/x',
                        'http://[::1]:3000/x', 'http://user@172.16.0.2/x', '127.0.0.1:3000/trace', 'localhost:3000'):
            with self.subTest(private=private):
                body = self.written(f'see {private} here')
                for gone in (private, 'jo', 'trace', 'a.txt', 'corp', '3000'):
                    self.assertNotIn(gone, body)
                self.assertIn(' here', body)
        for public in ('src/home/a.py:3', 'https://example.com/home/jo/x', 'https://docs.example.com:8443/a', '1.2.3', './tmp/a',
                       'localhost', 'GET /users/1', 'about ~5/10'):
            with self.subTest(public=public):
                self.assertIn(public, self.written(f'see {public} here'))
        self.assertIn('see src/a.py here', self.written('see /srv/w/src/a.py here'))
        self.assertNotIn('secret-side', self.written('see /home/x/w-secret-side/a.py here'))

    def test_no_part_of_a_path_or_host_stays(self):
        for private, public in (
                ('-I/tmp/x -c a.c', '-I(a local path) -c a.c'), ('`-I/tmp/x`', '`-I(a local path)`'), ('/tmp/x | sort', '(a local path) | sort'),
                ('-L/home/jo/a.so:', '-L(a local path)'), ('--root=/home/jo/a.txt', '--root=(a local path)'),
                ('-I/srv/w/include', '-Iinclude'), (r'-IC:\Users\jo\a.txt', '-I(a local path)'), ('(/srv/me)', '((a local path))'),
                ('"/home/jo/My Client/a.txt"', '"(a local path)"'), ("'~/My Client/x'", "'(a local path)'"), ('`/tmp/My Client`', '`(a local path)`'),
                ('"-I/tmp/My Client/x"', '"-I(a local path)"'), (r'"C:\Users\Jo Client\a"', '"(a local path)"'),
                ('"file:///home/jo/My Client/x"', '"(a local path)"'), ("'/home/jo/Client's work/x'", "'(a local path)'"),
                ('"/home/jo/My Client/.sdlc/x/a.log"', '"(a local path)"'), ('/home/jo/My\\ Client/a.txt', '(a local path)'),
                ('/home/jo/a.py:3 and src/b.py', '(a local path) and src/b.py'), ('(in /tmp/x)', '(in (a local path))'),
                ('`cat /tmp/x` or', '`cat (a local path)` or'), ('/tmp/x, then', '(a local path), then'),
                *((host, '(a local address)') for host in (
                    'db.prod.svc', 'db.prod.svc:5432/app', 'db.prod.svc.cluster.local', 'http://db.prod.svc/x', 'https://a.cluster.local:8443/x',
                    'nas.lan', 'printer.local:631', 'git.corp.internal/x/y', 'jo@git.corp.internal', '//nas.lan/share', r'\\nas.lan\share', 'GIT.CORP.LAN')),
                ('-hdb.corp.internal', '(a local address)'), ('--host=db.corp.internal', '--host=(a local address)')):
            with self.subTest(private=private):
                text = self.written(f'see {private} here')
                self.assertIn(f'see {public} here', text)
                require_publishable('T', text)
        for public in ('src/app.local', '.env.local', 'settings.local.json', 'threading.local()', 'https://a.local.example.com/x', 'well-known/tmp/x',
                       'src/tmp/a b', 'a -- b', 'the internal host'):
            with self.subTest(public=public):
                self.assertIn(f'see {public} here', self.written(f'see {public} here'))

    def test_a_path_without_a_clear_end_is_refused(self):
        for unclear in ('/home/jo/My Client/a.txt', '/home/jo/client the secret one', '-I/tmp/x', '"/home/jo/My Client', '/home/jo/a(client)/x', '/home/jo/a,client/x',
                        r'C:\Users\Jo Client\a.txt', '-I/tmp/My Client/x', 'file:///home/jo/My Client/x', '/home/jo/a.b client/x',
                        '"cat /home/jo/My Client/x"', 'http://localhost:3000/a,client', '/srv/me/My Client/x', '/home/jo/My Client/.sdlc/x/a.log'):
            with self.subTest(unclear=unclear):
                self.refused('path_unclear', require_publishable, 'T', self.written(f'see {unclear} here'))
        title, body = leftover_text(entry(title='word ' * 38 + '/home/jo/My Client/x'), 'DEM-1', {}, [], [], '/srv/me')
        self.refused('path_unclear', require_publishable, title, body)

    def test_a_review_before_the_change_names_no_commit_of_it(self):
        for inputs, says in ((dict(revision='abc', baseline_revision='base'), 'at `abc`'),
                             (dict(baseline_revision='base'), 'before the change, on `base`'), ({}, 'before anything was built')):
            self.assertIn(f'The tests review of ticket, {says}', leftover_text(entry(), 'DEM-1', inputs, [], [], '/me')[1])

    def test_the_public_text_waits_for_the_owner_to_choose_an_issue(self):
        for item in (entry(state='UNPROVEN'), entry(data_risk=True)):
            for goes in (None, 'the vault'):
                self.refused('owner_answer_required', require_issue_chosen, dict(item, goes=goes))
            require_issue_chosen(dict(item, goes='issue'))
        require_issue_chosen(dict(entry(), goes=None))


class OwnerAnswerDecisionTest(Refusing):
    def test_rounds_are_granted_only_at_the_limit_of_the_latest_round(self):
        """O6: the latest round's one answer says so, also for a round from before the rule."""
        at, limit = dict(count=5, allowed=5), dict(answer='limit')
        self.assertEqual(rounds_subject(limit, at, 'r5', 'r5', 2)['rounds'], 2)
        for args in ((None, at, 'r5', 'r5', 2), (dict(answer='check'), at, 'r5', 'r5', 2), (limit, at, 'r5', 'r4', 2)):
            self.refused('answer_not_due', rounds_subject, *args)
        self.refused('invalid_answer', rounds_subject, limit, at, 'r5', 'r5', 0)

    def test_a_decision_answers_only_what_is_the_factorys_to_decide(self):
        """N5: with an ADR recorded after the question was raised, and never for a data risk."""
        def found(**changes):
            return dict(answer='ask', round='r1', unanswered=['T1'], row=dict(rulings=[
                dict(sha256='s', decisions_before=known, items=[entry(**changes)['item']])]))
        known, decision = 1, dict(number=2, question='Zero?', adr='docs/ADR-1.md')
        event = decided_item(found(state='OWNER'), 'r1', 'T1', decision, 'Text')
        self.assertEqual((event['ruling'], event['decision']), ('s', 2))
        self.refused('invalid_answer', decided_item, found(state='OWNER'), 'r1', 'T1', None, '')
        self.refused('owner_answer_required', decided_item, found(state='OWNER', data_risk=True), 'r1', 'T1', decision, 'Text')
        for known in (2, None):  # Recorded before the ruling, or a ruling that kept no count.
            self.refused('invalid_answer', decided_item, found(state='OWNER'), 'r1', 'T1', decision, 'Text')
        self.refused('answer_not_due', item_subject, found(state='OWNER'), 'r1', 'T2', 'Yes')
        self.refused('answer_not_due', item_subject, None, 'r1', 'T1', 'Yes')
        request = dict(item_subject(found(state='OWNER'), 'r1', 'T1', 'Yes'), gate='tests', scope='ticket', round='r1')
        self.assertEqual(owner_answer(request, 1, 'k', {})['answer'], 'Yes')


if __name__ == '__main__':
    unittest.main()
