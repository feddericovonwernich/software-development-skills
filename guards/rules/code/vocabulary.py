"""The extension's vocabulary.json is the output of `factory vocabulary` (ADR-007)."""
import importlib
import json

from .._rule import Rule
from ._loaded import loaded_factorylib
from .boundaries import CORE, EXTENSION, native_sources

VOCABULARY = f'{EXTENSION}/vocabulary.json'
# The one native module that reads it; the core, and every registration through the core, use this module.
READER = f'{EXTENSION}/{CORE}/vocabulary.ts'
REGENERATE = f'src/bin/factory vocabulary | jq .data > {VOCABULARY}'


def generated(root):
    """What `factory vocabulary` prints as data for the factorylib under root, as the committed file holds it."""
    with loaded_factorylib(root) as name:
        data = importlib.import_module(f'{name}.cli.vocabulary').vocabulary()
    return json.dumps(data, indent=2) + '\n'


def vocabulary_generated(context):
    root = context.root
    path = root / VOCABULARY
    if not path.is_file() or path.read_text() != generated(root):
        yield path, 1, ("differs from what its owners in factorylib say: regenerate it with "
                        f"`{REGENERATE}` and commit it, never edit it by hand")
    # A registration, or a later part of the core, never ships or reads a copy of its own.
    for copy in sorted((root / EXTENSION).rglob('vocabulary.json')):
        if 'node_modules' not in copy.parts and copy != path:
            yield copy, 1, f'a second vocabulary.json: read {VOCABULARY} through {READER}'
    for source in native_sources(root):
        if source == root / READER:
            continue
        for number, line in enumerate(source.read_text().splitlines(), 1):
            if 'vocabulary.json' in line and ('import' in line or 'require(' in line or 'Bun.file' in line):
                yield source, number, f'reads vocabulary.json directly: import the names from {READER}'


RULES = (
    Rule('native-vocabulary-generated', 'code',
         "a factory-trace vocabulary.json that differs from the output of `factory vocabulary`, a second copy, "
         "or native code that reads it outside core/vocabulary.ts",
         vocabulary_generated),
)
