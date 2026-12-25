"""Values and checks shared by the GateRound model tests: digests, round links, route events and briefs."""
import sys
import unittest

from support.cli import FACTORY

sys.path.insert(0, str(FACTORY.parent))
from factorylib.core import Failure

A, B, C = 'a' * 64, 'b' * 64, 'c' * 64
REV = '1' * 40


def link(gate_name, number=1, root='/run/rounds'):
    return f'{root}/{gate_name}/round-{number}/round.md'


def route_event(after=0, **flags):
    return {'mode': 'full', 'checklist': False, 'staged': False, 'docs_required': False, 'replay_required': False,
            'reason': 'Route', 'after_rounds': after, **flags}


def brief(rounds=(), routes=(), renewals=(), **extra):
    return {'owner': 'coordinator', 'rounds': list(rounds), 'routes': list(routes), 'renewals': list(renewals), **extra}


def proof(classification='red', names=('baseline_setup', 'baseline')):
    """A complete bound proof: the baseline's, or with other names (setup and behavior) the GREEN one."""
    value = {f'{name}_{suffix}': ('passed' if suffix == 'status' else f'{name}.log')
             for name in names for suffix in ('status', 'evidence')}
    return {**value, 'baseline': classification} if 'baseline' in names else value


class FailureCase(unittest.TestCase):
    def refuses(self, code, function, *args, **kwargs):
        with self.assertRaises(Failure) as caught:
            function(*args, **kwargs)
        self.assertEqual(caught.exception.code, code)
        return caught.exception

    def refuses_each(self, code, check, valid, *changes, message=''):
        """check accepts the valid fields, and refuses them once any one of the changes replaces some."""
        check(valid)
        for change in changes:
            with self.subTest(change=change):
                self.assertIn(message, str(self.refuses(code, check, {**valid, **change})))

    def false_each(self, predicate, valid, *changes):
        """predicate holds for the valid fields, and for none of them once any one of the changes replaces some."""
        self.assertTrue(predicate(valid))
        for change in changes:
            with self.subTest(change=change):
                self.assertFalse(predicate({**valid, **change}))
