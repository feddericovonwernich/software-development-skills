"""The factory names every session it starts; a command never takes a name from its caller (ADR-044)."""
import argparse
import importlib

from .._rule import ROOT, Rule
from ._loaded import loaded_factorylib

# Options that would let a caller name a session. (`project init --name` names a project, not a session.)
NAMING = ('--writer', '--orchestrator', '--owner')
# Commands that take one of them only to check it against the name the factory already gave, and why it holds.
ATTESTING = {
    ('handoff', 'accept', '--writer'): 'the writer the coordinator observed, checked against the dispatch',
    ('question', 'create', '--writer'): 'the ticket owner, checked against the ticket dispatch',
    ('question', 'answer', '--writer'): 'the coordinator, checked against the ticket dispatch',
    ('run', 'init', '--owner'): "the ticket owner, checked against a factory run's dispatch; a standalone run's "
                                'owner is a session the factory did not start',
    ('run', 'handover', '--owner'): "the new owner, checked against the replacement dispatch",
}


def _options(parser, path=()):
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for word, command in action.choices.items():
                yield from _options(command, (*path, word))
        else:
            for flag in action.option_strings:
                yield path, flag


def commands_take_no_session_name(context):
    root = context.root
    with loaded_factorylib(root) as name:
        commands = importlib.import_module(f'{name}.commands').COMMANDS
        parser = argparse.ArgumentParser(allow_abbrev=False)
        domains = parser.add_subparsers()
        for word, module in commands.items():
            importlib.import_module(f'{name}.{module}').register(domains.add_parser(word, allow_abbrev=False))
        found = {(*path, flag) for path, flag in _options(parser) if flag in NAMING}
    for key in sorted(found - set(ATTESTING)):
        source = context.factorylib / (commands[key[0]].replace('.', '/') + '.py')
        lines = source.read_text().splitlines()
        line = next((n for n, text in enumerate(lines, 1) if repr(key[-1]) in text), 1)
        yield source, line, (f"`factory {' '.join(key[:-1])}` takes {key[-1]}: the factory names every session it "
                             'starts (ADR-044). Name it in the Assignment\'s naming and return the name; a command '
                             'that only checks a name the factory gave belongs in ATTESTING with the check')
    here = ROOT / 'guards/rules/code/naming.py'  # ATTESTING lives in this rule, never in the checked copy.
    for key in sorted(set(ATTESTING) - found):
        line = next((n for n, text in enumerate(here.read_text().splitlines(), 1) if repr(key) in text), 1)
        yield here, line, f"`factory {' '.join(key[:-1])}` no longer takes {key[-1]}: remove it from ATTESTING"


RULES = (
    Rule('commands-take-no-session-name', 'code',
         'a factory command option that lets its caller name a session (--writer, --orchestrator, --owner), '
         'except one that checks a name the factory already gave',
         commands_take_no_session_name),
)
