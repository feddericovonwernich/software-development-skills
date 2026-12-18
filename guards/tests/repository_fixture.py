"""A minimal repository copy shared by the repository rule tests."""
from pathlib import Path
import shutil
import tempfile

from guards import rules


def repository_copy(test):
    """A minimal repository for the repository rules: the layout and the programs they read."""
    test.root = Path(test.enterContext(tempfile.TemporaryDirectory()))
    test.context = rules.Context(root=test.root)
    (test.root / 'src/bin/factorylib').mkdir(parents=True)
    for name in ('src/bin/factory', 'src/bin/install-software-factory'):
        shutil.copy2(rules.ROOT / name, test.root / name)
    for name in ('src/extensions/factory-trace', 'src/verification', 'resources/skills/software-development',
                 'resources/deploy', 'resources/obsidian-vault', 'resources/docs', 'tests', 'guards', '.agent/skills'):
        (test.root / name).mkdir(parents=True)
    for name in ('resources/factory-models.json', 'README.md', 'AGENTS.md'):
        (test.root / name).write_text('{}')
    for guide in ('factory-closure.md', 'factory-records.md'):
        (test.root / 'resources/docs' / guide).write_text('# Guide\n')


def breaches(test, rule):
    return [Path(path).relative_to(test.root).as_posix() for path, _, _ in rule(test.context)]
