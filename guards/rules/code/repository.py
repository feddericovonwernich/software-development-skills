"""Rules that keep the repository's top-level folders to the one thing each is for."""
import ast
import os

from .._rule import Rule

# Data the installed CLI reads from beside itself, with the reason it lives in bin/.
BIN_DATA = {
    'factory-models.json': 'startup and retry models, read at .software-factory/bin/ by installed factories',
}


def bin_holds_programs(context):
    """bin/ holds executables, factorylib and listed runtime data; configuration goes to deploy/."""
    folder = context.root / 'bin'
    if not folder.is_dir():
        return
    for path in sorted(folder.iterdir()):
        if path.name in BIN_DATA or path.name == '__pycache__':
            continue
        if path.is_dir():
            if path.name != 'factorylib':
                yield path, 1, 'bin/ holds programs: put code in bin/factorylib/ and configuration in deploy/'
        elif not os.access(path, os.X_OK):
            yield path, 1, ('bin/ holds executables: put configuration in deploy/, or list runtime data the '
                            'installed CLI reads from bin/ in BIN_DATA with its reason')


def _guides(installer):
    for node in ast.walk(ast.parse(installer.read_text())):
        if isinstance(node, ast.Assign) and any(getattr(target, 'id', None) == 'GUIDES' for target in node.targets):
            return node.lineno, ast.literal_eval(node.value)
    return 1, None


def docs_are_installed_guides(context):
    """docs/ holds only the guides the installer ships; plans and audits do not belong in the repository."""
    installer = context.root / 'bin/install-software-factory'
    docs = context.root / 'docs'
    if not installer.is_file() or not docs.is_dir():
        return
    line, guides = _guides(installer)
    if guides is None:
        yield installer, line, 'the installer no longer defines GUIDES; update docs-are-installed-guides'
        return
    for path in sorted(docs.rglob('*')):
        if path.is_file() and path.relative_to(context.root).as_posix() not in guides:
            yield path, 1, ('docs/ holds only guides the installer ships (GUIDES in bin/install-software-factory). '
                            'Add it to GUIDES if installed factories need it; put contributor guidance in '
                            'AGENTS.md or a skill; keep plans and audits in the PR or issue that uses them')


RULES = (
    Rule('bin-holds-programs', 'code', 'configuration and other non-executable files in bin/', bin_holds_programs),
    Rule('docs-are-installed-guides', 'code', 'documents in docs/ that the installer does not ship',
         docs_are_installed_guides),
)
