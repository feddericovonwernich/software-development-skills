"""Deliveries reviewed through every gate up to closure."""
from support.cli import FACTORY
from support.closure_corrections import ClosureCorrections
from support.closure_dispatch import ClosureDispatch
from support.closure_ownership import ClosureOwnership

__all__ = ['ClosureFixture', 'FACTORY']


class ClosureFixture(ClosureOwnership, ClosureCorrections, ClosureDispatch):
    """Bound reviews and closure checks, with the replay-owner, test-correction and dispatch scenarios."""
