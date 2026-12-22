"""A factorylib loaded from its own sources, for rules that ask it rather than parse it."""
from contextlib import contextmanager
import importlib.util
import itertools
import sys

_loads = itertools.count()


@contextmanager
def loaded_factorylib(root):
    """The name of the factorylib under root, imported under a name of its own so a copy never reuses the modules
    of another; its modules are dropped again on exit."""
    name = f'_guard_factorylib_{next(_loads)}'
    lib = root / 'src/bin/factorylib'
    spec = importlib.util.spec_from_file_location(name, lib / '__init__.py', submodule_search_locations=[str(lib)])
    package = importlib.util.module_from_spec(spec)
    sys.modules[name] = package
    dont_write = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        spec.loader.exec_module(package)
        yield name
    finally:
        sys.dont_write_bytecode = dont_write
        for module in [m for m in sys.modules if m == name or m.startswith(name + '.')]:
            del sys.modules[module]
