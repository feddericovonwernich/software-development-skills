"""A checked ticket whose reviews left something open, its last look, and the filing of what stays (ADR-052)."""
from pathlib import Path

from support.checked import CheckedFixture, finding, item, ref
from support.handoff import digest, metadata


def issue(*items, **changes):
    """One entry of the issues a last look writes."""
    return dict(dict(title=f"Summary is wrong for {' and '.join(items)}", items=list(items), what='summary counts an empty run twice.',
                     steps='Give summary an empty list.', expected='It says 0.', actual='It says 1.', impact='Every reader of the count.',
                     done_when='summary([]) is 0.'), **changes)


class LookFixture(CheckedFixture):
    def left_open(self, **states):
        """Approved reviews that leave these items open: left_open(T1='LATER', T2=('GAP', dict(...)))."""
        tests = self.round_of_tests()
        a, _ = self.both(tests, a='REQUEST_CHANGES', found_a=[finding(f'F{name}') for name in states])
        self.items = {name: state if isinstance(state, tuple) else (state, {}) for name, state in states.items()}
        gaps = dict(untestable=True, fix='No test can show this: the clock decides it.')
        self.rule(tests, [item(name, state, ref(a, f'F{name}'), **dict(gaps if state == 'GAP' else {}, **changes))
                          for name, (state, changes) in self.items.items()])
        code = self.round_of_code()
        self.both(code)
        self.rule(code, [item(name, 'CLOSED') for name, (state, _) in self.items.items() if state == 'GAP'])
        self.gate(code)
        self.rounds = tests, code
        return self.rounds

    def open_look(self, **expected):
        return self.call('leftover', 'look', self.record, **expected)

    def looked(self, name, state='LATER', **changes):
        fix = dict(LATER='', GAP='Add a test for an empty list.', UNPROVEN='Run it once.').get(state, '')
        return item(name, state, **dict(dict(fix=fix, serious=False), **changes))

    def look(self, items, issues, **expected):
        """One last look, from its round to its accepted ruling."""
        self.link = Path(self.open_look()['round'])
        self.evidence = None
        self.ruling = self.rule(self.link, items, issues=issues, **expected)
        return self.ruling

    def close_looked(self, **expected):
        """Close the ticket on the last look that was accepted."""
        return self.close_checked(*self.rounds, last_look=dict(round=str(self.link), sha256=digest(self.ruling)), **expected)

    def done(self):
        """Close the ticket, hand it over and let the coordinator accept it."""
        self.close_looked()
        self.transition('Done', '--manifest', self.reviews.root / 'closure.json')
        self.hand_over()

    def hand_over(self, **expected):
        handoff = self.reviews.root / 'handoff.md'
        handoff.write_text('Verified summary counts, including zero.\n')
        with self.as_owner():
            self.call('assignment', 'submit-ticket', self.record, '--body', handoff, **expected)
        if expected:
            return
        self.save(self.inspection, *self.inspect)
        self.cli(*self.accept)

    def another_ticket(self, text, status='Draft', identity='DEM-T-009'):
        """A ticket of the project that holds this text: its ID."""
        note = self.note.read_text().replace(self.ticket, identity).replace(f'status: {metadata(self.note)["status"]}', f'status: {status}')
        self.note.with_name(f'{identity}-follow-up.md').write_text(f'{note}\n- Work Type: Tech Debt\n\n{text}')
        return identity

    def merged(self, *permissions):
        """The closed ticket, merged on GitHub."""
        self.done()
        self.grant('push', 'pull-request', 'merge', tickets=[self.ticket])
        self.open_pull_request()
        self.publish('merge')
        if permissions:
            self.grant(*permissions, tickets=[self.ticket])

    def leftovers(self):
        return {found['id']: found for found in self.call('leftover', 'list', self.record)['leftovers']}

    def read(self):
        """What the coordinator reads before it files."""
        return self.cli('leftover', 'file', self.record, '--check')

    def file(self, *flags, read=None, **expected):
        return self.cli('leftover', 'file', self.record, '--read', read or self.read()['digest'], *flags, **expected)

    def issues(self):
        return self.github().get('issues', [])

    def goes(self, name, where, **expected):
        """The owner says where a leftover goes."""
        return self.owner_says(self.ask_owner('--leftover', name, '--goes', where), **expected)
