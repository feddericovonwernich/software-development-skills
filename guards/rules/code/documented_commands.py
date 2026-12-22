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
# A shell word: unquoted characters and quoted strings, so a quoted value such as --reason 'drop --writer' is one word.
WORD = re.compile(r'''(?:[^\s"']+|"[^"]*"|'[^']*')+''')
# Where a shell command ends: what follows belongs to another program. A | inside [..] separates alternatives.
ENDS = ('|', ';', '&', '>', '<')


def _joins(char):
    return not char.isspace() and char not in '"\'|'


# A placeholder the guides may write in angle brackets, which is a word rather than two redirections.
PLACEHOLDER = re.compile(r'<[A-Za-z][A-Za-z0-9_-]*>')


def _words(text):
    """The shell words of text. A quoted string and a <PLACEHOLDER> stay whole; otherwise ; & < > always stand apart,
    and so does | unless it joins two unquoted words, as the guides write alternatives (plan|slice-NN)."""
    spaced, quote, index = [], None, 0
    while index < len(text):
        char = text[index]
        placeholder = None if quote or char != '<' else PLACEHOLDER.match(text, index)
        if placeholder:
            spaced.append(placeholder.group())
            index = placeholder.end()
            continue
        if quote:
            quote = None if char == quote else quote
        elif char in '"\'':
            quote = char
        elif char in ';&<>' or char == '|' and not (0 < index < len(text) - 1 and _joins(text[index - 1])
                                                     and _joins(text[index + 1])):
            char = f' {char} '
        spaced.append(char)
        index += 1
    return WORD.findall(''.join(spaced))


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


def _shell_lines(lines):
    """Each shell line in lines as [(word, offset)]: a line that ends in a backslash continues onto the next."""
    words = []
    for offset, line in enumerate(lines):
        text = line.rstrip()
        continued = text.endswith('\\')
        words += [(word, offset) for word in _words(text[:-1] if continued else text)]
        if not continued:
            yield words
            words = []
    if words:
        yield words


def _unknown_options(words, commands):
    """(command, option, offset) for each option a shell line shows for a factory command that it does not take."""
    command, depth = None, 0
    for index, (word, offset) in enumerate(words):
        if word[0] in '"\'':
            continue  # A quoted value is never a command or an option.
        if index + 1 < len(words) and (word, words[index + 1][0]) in commands:
            command, depth = (word, words[index + 1][0]), 0
            continue
        if command is None:
            continue
        depth += word.count('[') - word.count(']')
        if depth <= 0 and word in ENDS:
            command = None
            continue
        option = word.lstrip('[(').split('=')[0].rstrip('])|,.;:')
        if option.startswith('--') and len(option) > 2 and option not in commands[command]:
            yield command, option, offset


def documented_commands_take_real_options(context):
    commands = command_options(context.root)
    for path in sorted({path for pattern in GUIDES for path in context.root.glob(pattern) if path.is_file()}):
        text = path.read_text(encoding='utf-8')
        for match in SPAN.finditer(text):
            fenced = match.group(1) is not None
            start = match.start(1 if fenced else 2)
            for words in _shell_lines(match.group(1 if fenced else 2).split('\n')):
                for (domain, action), option, offset in _unknown_options(words, commands):
                    yield path, text.count('\n', 0, start) + 1 + offset, (
                        f'`factory {domain} {action}` takes no {option}: show the command as its parser defines it '
                        f'(`factory {domain} {action} --help`), or say in prose why the guide names the option')


RULES = (
    Rule('documented-commands-take-real-options', 'code',
         'a shipped guide showing a factory command with an option that command does not take',
         documented_commands_take_real_options),
)
