"""Every factory command a shipped guide shows takes the options it shows. A guide that keeps an option the CLI
dropped teaches lanes a command that fails (ADR-044 removed `dispatch prepare --writer`; two guides still showed it)."""
import argparse
import importlib
import re

from .._rule import Rule
from ._loaded import loaded_factorylib

# What lanes and people read: the shipped skills and guides, the handbook and the repository's own guides. Decision
# records and guards/HISTORY.md describe options as they were, so they are not read.
GUIDES = ('resources/**/*.md', 'handbook/**/*.md', '.agent/skills/**/*.md', 'src/**/README.md', 'README.md',
          'AGENTS.md', 'tests/README.md')
SPAN = re.compile(r'```[^\n]*\n(.*?)```|`([^`\n]+)`', re.S)
# Where a shell command ends: what follows belongs to another program. A | inside [..] separates alternatives.
ENDS = ('|', ';', '&&', '||', '>', '<', '2>&1')


def command_options(root):
    """{(domain, action): options} for every `factory DOMAIN ACTION` command of the factorylib under root."""
    with loaded_factorylib(root) as name:
        commands = importlib.import_module(f'{name}.commands').COMMANDS
        found = {}
        for word, module in commands.items():
            parser = argparse.ArgumentParser(allow_abbrev=False)
            importlib.import_module(f'{name}.{module}').register(parser)
            for action in parser._actions:
                if isinstance(action, argparse._SubParsersAction):
                    for verb, command in action.choices.items():
                        found[(word, verb)] = {flag for item in command._actions for flag in item.option_strings}
        return found


def _unknown_options(line, commands):
    """(command, option) for each option the line shows for a factory command that the command does not take."""
    tokens = line.replace('"', ' ').replace("'", ' ').split()
    command, depth = None, 0
    for index, token in enumerate(tokens):
        if index + 1 < len(tokens) and (token, tokens[index + 1]) in commands:
            command, depth = (token, tokens[index + 1]), 0
            continue
        if command is None:
            continue
        depth += token.count('[') - token.count(']')
        if depth <= 0 and (token in ENDS or token.startswith(('>', '|'))):
            command = None
            continue
        option = token.lstrip('[(').split('=')[0].rstrip('])|,.;:')
        if option.startswith('--') and len(option) > 2 and option not in commands[command]:
            yield command, option


def documented_commands_take_real_options(context):
    commands = command_options(context.root)
    for path in sorted({path for pattern in GUIDES for path in context.root.glob(pattern) if path.is_file()}):
        text = path.read_text(encoding='utf-8')
        for match in SPAN.finditer(text):
            fenced = match.group(1) is not None
            start = match.start(1 if fenced else 2)
            for offset, line in enumerate(match.group(1 if fenced else 2).split('\n')):
                for (domain, action), option in _unknown_options(line, commands):
                    yield path, text.count('\n', 0, start) + 1 + offset, (
                        f'`factory {domain} {action}` takes no {option}: show the command as its parser defines it '
                        f'(`factory {domain} {action} --help`), or say in prose why the guide names the option')


RULES = (
    Rule('documented-commands-take-real-options', 'code',
         'a shipped guide showing a factory command with an option that command does not take',
         documented_commands_take_real_options),
)
