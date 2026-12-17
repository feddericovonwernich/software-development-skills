"""The extension's vocabulary.json is the output of `factory vocabulary` (ADR-007)."""
import importlib
import importlib.util
import itertools
import json
import sys

from .._rule import Rule
from .boundaries import EXTENSION

VOCABULARY = f'{EXTENSION}/vocabulary.json'
REGENERATE = f'src/bin/factory vocabulary | jq .data > {VOCABULARY}'
_loads = itertools.count()


def generated(root):
    """What `factory vocabulary` prints as data for the factorylib under root, as the committed file holds it."""
    # Load that factorylib under a name of its own, so a copy never reuses the modules of another.
    name = f'_vocabulary_factorylib_{next(_loads)}'
    lib = root / 'src/bin/factorylib'
    spec = importlib.util.spec_from_file_location(name, lib / '__init__.py', submodule_search_locations=[str(lib)])
    package = importlib.util.module_from_spec(spec)
    sys.modules[name] = package
    dont_write = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        spec.loader.exec_module(package)
        data = importlib.import_module(f'{name}.cli.vocabulary').vocabulary()
    finally:
        sys.dont_write_bytecode = dont_write
        for module in [m for m in sys.modules if m == name or m.startswith(name + '.')]:
            del sys.modules[module]
    return json.dumps(data, indent=2) + '\n'


def vocabulary_generated(context):
    path = context.root / VOCABULARY
    if not path.is_file() or path.read_text() != generated(context.root):
        yield path, 1, ("differs from what its owners in factorylib say: regenerate it with "
                        f"`{REGENERATE}` and commit it, never edit it by hand")


RULES = (
    Rule('native-vocabulary-generated', 'code',
         "a factory-trace vocabulary.json that differs from the output of `factory vocabulary`",
         vocabulary_generated),
)
