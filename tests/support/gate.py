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


class FailureCase(unittest.TestCase):
    def refuses(self, code, function, *args, **kwargs):
        with self.assertRaises(Failure) as caught:
            function(*args, **kwargs)
        self.assertEqual(caught.exception.code, code)
        return caught.exception
