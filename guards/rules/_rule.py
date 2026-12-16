"""What every guard rule declares, so the registry and guards/HISTORY.md stay in step."""
import ast
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable, Optional

ROOT = Path(__file__).resolve().parents[2]
SCOPES = {
    'tests': 'test sources, before any test runs',
    'code': 'factory sources, before any test runs',
    'runtime': 'each test, while it runs',
}


@dataclass(frozen=True)
class Context:
    """What static rules inspect: the repository and the test suites of this run."""
    root: Path = ROOT
    suites: tuple = ()

    def test_sources(self):
        for suite in self.suites:
            for path in sorted(Path(suite).rglob('*.py')):
                yield path, ast.parse(path.read_text(), filename=str(path))

    @property
    def factorylib(self):
        return self.root / 'src/bin/factorylib'

    def factory_sources(self):
        for path in sorted(self.factorylib.rglob('*.py')):
            yield path, ast.parse(path.read_text(), filename=str(path))


Breach = tuple  # (path, line, message)


@dataclass(frozen=True)
class Rule:
    id: str
    scope: str
    forbids: str
    # Static rules yield breaches; runtime rules are enforced by guards/run.py while each test runs.
    check: Optional[Callable[[Context], Iterable[Breach]]] = field(default=None, compare=False)

    def __post_init__(self):
        if self.scope not in SCOPES:
            raise ValueError(f'Unknown scope {self.scope!r}')
        if (self.check is None) != (self.scope == 'runtime'):
            raise ValueError('Static rules need a check; runtime rules are enforced by the runner')


def per_file(sources, function):
    """Adapt a rule over one parsed file to a static check over a set of sources."""
    def check(context):
        for path, tree in sources(context):
            for line, message in function(tree):
                yield path, line, message
    return check
