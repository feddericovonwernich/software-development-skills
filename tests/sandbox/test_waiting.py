"""Which factory `factory-sandbox list` shows as waiting for its owner, and for what (ADR-047)."""
import sys
import unittest

from support import ROOT
from support.sandbox_docker import SandboxFixture
from support.unfinished import RUNS, Project

sys.path.insert(0, str(ROOT / 'src/sandbox'))
from sandboxlib import waiting
from sandboxlib.host import Refused, run


def agent(state, pane='w1:p1', **fields):
    return dict(dict(agent='claude', agent_status=state, pane_id=pane, workspace_id='w1', cwd='/factory/work', name='dem-owner'), **fields)


class WaitingTest(SandboxFixture):
    def shows(self, name='one'):
        row, = [line for line in self.sandbox('list').splitlines() if line.startswith(f'{name} ') and not line.endswith(':')]
        return row

    def test_a_question_comes_first_and_shows_its_last_lines(self):
        screen = 'old\n' * 20 + '\x1b[31m¿Publico la versión?\x1b[0m\x07\n\x1b]52;c;c3RvbGVu\x07 1. Sí\n'
        self.factories(one=dict(agents=[agent('working', 'w1:p2'), agent('blocked')], screens={'w1:p1': screen}))
        self.assertIn('waits for you', self.shows())
        said = self.sandbox('list')
        self.assertIn('dem-owner in workspace w1 asks:', said)
        self.assertIn('¿Publico la versión?', said)
        self.assertIn(' 1. Sí', said)
        for hidden in ('\x1b', '\x07', 'c3RvbGVu'):
            self.assertNotIn(hidden, said)
        self.assertLess(said.count('old'), 12)
        brief = self.sandbox('list', '--brief')
        self.assertIn('asks:', brief)
        self.assertNotIn('versión', brief)
        self.assertFalse([call for call in (self.base / 'calls').read_text().splitlines()[-3:] if '"read"' in call])

    def test_a_screen_that_cannot_be_read_still_says_who_waits(self):
        self.factories(one=dict(agents=[agent('blocked')]))
        said = self.sandbox('list')
        self.assertIn('waits for you', said)
        self.assertIn('its screen could not be read', said)

    def test_open_work_without_anybody_working_stands_still(self):
        self.factories(one=dict(agents=[]), two=dict(agents=[agent('idle')]), three=dict(agents=[agent('working')]), four=dict(running=False))
        for name in ('one', 'three'):
            project = Project(self.inside(name, 'work/shop'))
            project.delivery(project.root)
        Project(self.inside('two', 'home/shop'))
        self.assertIn('stands still', self.shows('one'))
        self.assertIn('DEM-T-001', self.sandbox('list'))
        self.assertIn('quiet', self.shows('two'))
        self.assertIn('is idle, and may have asked something', self.sandbox('list'))
        self.assertIn(' works ', self.shows('three'))
        self.assertIn('exited', self.shows('four'))

    def test_what_cannot_be_read_is_unknown_and_not_quiet(self):
        self.factories(one=dict(agents=None), two=dict(agents=[agent('unknown')]), three=dict(agents=[agent('working')]))
        project = Project(self.inside('three', 'work/shop'))
        project.write(f'{RUNS}/old/layout.json', '{')
        for name in ('one', 'two', 'three'):
            self.assertIn('unknown', self.shows(name))
        self.assertIn('its Herdr does not say', self.sandbox('list'))

    def test_a_damaged_repository_is_unknown_and_not_missing(self):
        self.factories(one=dict(agents=[]))
        project = Project(self.inside('one', 'work/shop'))
        self.assertIn('quiet', self.shows())
        (project.root / '.git/HEAD').write_text('')
        self.assertIn('unknown', self.shows())

    def test_a_docker_that_does_not_answer_ends(self):
        with self.assertRaisesRegex(Refused, 'gave no answer in 0.1 seconds'):
            run('sleep', '30', seconds=0.1)
        self.assertEqual(run('echo', 'here', seconds=20), 'here\n')

    def test_the_project_of_an_agent_is_found_wherever_it_works(self):
        project = Project(self.inside('one', 'elsewhere/shop'))
        project.delivery(project.root)
        self.factories(one=dict(agents=[agent('done', cwd=str(project.root))]))
        self.assertIn('stands still', self.shows())

    def test_the_first_state_that_applies_wins(self):
        clean, open_work = {'/p': dict(runs=[], tickets={}, refused=[])}, {'/p': dict(runs=['run x'], tickets={}, refused=[])}
        def states(*names):
            return [dict(state=name, name='a', workspace='w') for name in names]
        for agents, signs, state in (
                (states('blocked', 'unknown'), None, 'waits for you'), (states('working'), None, 'unknown'), (states('working', 'unknown'), clean, 'works'),
                (states('idle', 'unknown'), clean, 'unknown'), (states('idle'), open_work, 'stands still'), (states('idle'), clean, 'quiet'),
                ([], clean, 'quiet'), ([], {}, 'quiet'), (None, clean, 'unknown'), (states('working'), {'/p': dict(error='x')}, 'unknown')):
            with self.subTest(agents=agents, signs=signs):
                self.assertEqual(waiting.judge(agents, signs)[0], state)


if __name__ == '__main__':
    unittest.main()
