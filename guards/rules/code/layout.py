"""Rules that keep src/bin/factorylib navigable and its modules relocatable."""
import ast

from .._rule import Rule
from .boundaries import MODEL_MODULE, RECORD_MODULE

# Shared foundations live at the top of factorylib; commands live in domain packages.
FOUNDATIONS = {'__init__', 'commands', 'core', '_layout', '_records'}


def _commands(context):
    """COMMANDS from factorylib/commands.py, read from its source: {name: 'package.module'}."""
    path = context.factorylib / 'commands.py'
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, (ast.Assign, ast.AnnAssign)) and 'COMMANDS' in ast.unparse(node).split('=')[0]:
            return path, node.lineno, ast.literal_eval(node.value)
    return path, 1, None


def foundations_only_at_top(context):
    for path in sorted(context.factorylib.glob('*.py')):
        if path.stem not in FOUNDATIONS:
            yield path, 1, ('only shared foundations live at the top of factorylib; '
                            'move this module into its domain package (planning, delivery, ...)')


def public_modules_are_commands(context):
    path, line, commands = _commands(context)
    if commands is None:
        yield path, line, 'COMMANDS must be a literal dict of command name to package.module'
        return
    # A package's record repository is not a command: records-through-repositories requires the name records.py.
    modules = {f'{module.parent.name}.{module.stem}' for module in context.factorylib.glob('*/*.py')
               if not module.stem.startswith('_') and module.name not in (RECORD_MODULE, MODEL_MODULE)}
    for module in sorted(modules - set(commands.values())):
        yield context.factorylib / (module.replace('.', '/') + '.py'), 1, (
            'a public domain module is a command: register it in COMMANDS, or prefix it with _ if it is a helper')
    for name, module in sorted(commands.items()):
        if module not in modules:
            yield path, line, f'COMMANDS[{name!r}] names {module}, which is not a public domain module'
        elif module.rpartition('.')[2] != name:
            yield path, line, f'command {name!r} must live in a module named {name}.py, not {module}'


def home_from_core(context):
    for path, tree in context.factory_sources():
        if path.name == 'core.py':
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Name) and node.id == '__file__':
                yield path, node.lineno, ('resolve factory files from core.HOME; __file__ depth changes '
                                          'whenever a module moves between packages')
                break


def authority_handlers_resolve(context):
    """cli/_authority.py names handlers as strings; each must exist in the module it names."""
    path = context.factorylib / 'cli/_authority.py'
    calls = [node for node in ast.walk(ast.parse(path.read_text()))
             if isinstance(node, ast.Call) and getattr(node.func, 'id', None) == '_is']
    if not calls:
        yield path, 1, 'expected _is(handler, module, *names) calls naming the authority handlers'
    for call in calls:
        module, *names = (arg.value for arg in call.args[1:])
        target = context.factorylib / (module.replace('.', '/') + '.py')
        if not target.is_file():
            yield path, call.lineno, f'_is names module {module}, which does not exist'
            continue
        defined = set()
        for node in ast.parse(target.read_text()).body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                defined.add(node.name)
            elif isinstance(node, ast.Assign):
                defined |= {target.id for target in node.targets if isinstance(target, ast.Name)}
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                defined |= {alias.asname or alias.name.split('.')[0] for alias in node.names}
        for name in names:
            if name not in defined:
                yield path, call.lineno, f'_is names {module}.{name}, which {module} does not define'


RULES = (
    Rule('factorylib-foundations', 'code', 'non-foundation modules at the top of src/bin/factorylib',
         foundations_only_at_top),
    Rule('factorylib-commands', 'code', 'public domain modules that are not a command of the same name',
         public_modules_are_commands),
    Rule('home-from-core', 'code', '__file__-relative paths outside factorylib/core.py', home_from_core),
    Rule('authority-handlers-resolve', 'code', 'authority checks that name handlers which do not exist',
         authority_handlers_resolve),
)
