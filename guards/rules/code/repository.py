"""Rules that keep the repository's folders to the one thing each is for."""
import ast
import os
import re

from .._rule import Rule

INSTALLER = 'src/bin/install-software-factory'
# Everything at the top level besides dot-folders such as .agent/ and .github/, with what it holds.
TOP_LEVEL = {
    'src': 'code: the factory programs and factorylib, the trace extension and the external verifier',
    'resources': 'what installations receive besides code: skills, guides, deployment configuration, '
                 'vault policies and models',
    'tests': 'the tests of the factory itself',
    'guards': 'deterministic rules, their runner, tests and history',
    'README.md': 'installation and use',
    'AGENTS.md': 'the guide for agents working in this repository',
    'CLAUDE.md': 'imports AGENTS.md for Claude Code, which reads only CLAUDE.md',
    'handbook': 'documentation for people installing, operating and checking the factory; never installed. Not '
                'docs/: installers refuse a source with both docs/ and resources/docs/',
    'decisions': 'the architecture decision records, for anyone changing the factory; never installed',
}
# Code in src/ that installations never receive, with the reason.
UNSHIPPED_CODE = {'verification': 'the external verifier drives installed factories from a development checkout',
                  'sandbox': "what a factory's container image holds; the factory itself is installed in the project (ADR-042)"}
# Skill collections in resources/skills/, all installed. Skills only for agents working on this
# repository live in .agent/skills/.
SHIPPED_SKILLS = {'software-development'}
# Where each harness discovers the skills of a session started in this repository.
AGENT_SKILL_LINKS = {'OMP': '.omp/skills', 'Claude Code': '.claude/skills'}


def _literals(installer, *names):
    found = {}
    for node in ast.walk(ast.parse(installer.read_text())):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if getattr(target, 'id', None) in names:
                    found[target.id] = (node.lineno, ast.literal_eval(node.value))
    return found


def source_layout(context):
    """Code in src/, shipped resources in resources/, repository-only skills in .agent/skills/."""
    root = context.root
    for path in sorted(root.iterdir()):
        if not path.name.startswith('.') and path.name not in TOP_LEVEL and path.name != '__pycache__':
            yield path, 1, ('the top level holds only ' + ', '.join(sorted(TOP_LEVEL)) + ' and dot-folders: put code '
                            'in src/, what installations receive in resources/ (mapped by SOURCES in '
                            f'{INSTALLER}), and skills for agents working on this repository in .agent/skills/')
    installer = root / INSTALLER
    if not installer.is_file():
        return
    tables = _literals(installer, 'SOURCES', 'SOURCE_FILES')
    if set(tables) != {'SOURCES', 'SOURCE_FILES'}:
        yield installer, 1, 'the installer no longer defines SOURCES and SOURCE_FILES; update source-layout'
        return
    shipped = {*tables['SOURCES'][1].values(), *tables['SOURCE_FILES'][1]}
    for folder, unshipped in (('src', UNSHIPPED_CODE), ('resources', {})):
        if not (root / folder).is_dir():
            continue
        for path in sorted((root / folder).iterdir()):
            name = f'{folder}/{path.name}'
            if name not in shipped and path.name not in unshipped and path.name != '__pycache__':
                yield path, 1, (f'{folder}/ holds only what SOURCES and SOURCE_FILES in {INSTALLER} ship'
                                + (' and UNSHIPPED_CODE' if unshipped else '') + ': map it in the installer, or '
                                'move it; repository-only agent skills go in .agent/skills/')
    skills = root / 'resources/skills'
    if skills.is_dir():
        for path in sorted(skills.iterdir()):
            if path.name not in SHIPPED_SKILLS:
                yield path, 1, ('every installation receives resources/skills/: put skills for agents working on '
                                'this repository in .agent/skills/, or add a shipped collection to SHIPPED_SKILLS')


# A shipped resource reached from the runtime root: right in an installation, wrong in a checkout.
ROOT_RESOURCE = re.compile(r'''(HOME\s*/\s*['"]|\$root/|\$\{root\}/?)(skills|deploy|docs|bin/factory-models\.json)\b''')
# The resolvers' own definitions: the installed branch of each names the runtime root.
RESOLVER_DEFINITION = re.compile(r'^\s*(const\s+)?(resources|models)\s*=')
RESOLVERS = 'core.resource() in factorylib, $resources or $models in src/bin/ scripts, resources or models in the extension'


def resources_through_resolver(context):
    """Code reaches shipped resources through the one resolver of its language, never the runtime root."""
    src = context.root / 'src'
    files = [path for path in sorted((src / 'bin').rglob('*')) if path.is_file() and path.suffix in ('', '.py')]
    files += [path for path in sorted((src / 'extensions').rglob('*.ts'))
              if not path.name.endswith('.test.ts') and 'node_modules' not in path.parts]
    for path in files:
        if path.name == 'install-software-factory' or '__pycache__' in path.parts:
            continue
        for number, line in enumerate(path.read_text(errors='replace').splitlines(), 1):
            if ROOT_RESOURCE.search(line) and not RESOLVER_DEFINITION.match(line):
                yield path, number, ('installations keep resources beside the code, a checkout keeps them in '
                                     f'resources/: reach them through {RESOLVERS}')


SOURCED_FILE = re.compile(r'^\s*(source|\.)\s+"?\$')


def sourced_files_are_silent(context):
    """A script that sources a file named by a variable, which is state and not code, hides all that Bash prints."""
    for path in sorted((context.root / 'src').glob('*/*')):
        if not path.is_file() or path.suffix:
            continue
        for number, line in enumerate(path.read_text(errors='replace').splitlines(), 1):
            if SOURCED_FILE.match(line) and '>/dev/null 2>&1' not in line:
                yield path, number, ('a damaged credential file makes Bash print its lines, or every exported variable: '
                                     'source it with >/dev/null 2>&1 and refuse with a message of your own')


def bin_holds_programs(context):
    """src/bin/ holds executables and factorylib; data and configuration go to resources/."""
    folder = context.root / 'src/bin'
    if not folder.is_dir():
        return
    for path in sorted(folder.iterdir()):
        if path.name == '__pycache__':
            continue
        if path.is_dir():
            if path.name != 'factorylib':
                yield path, 1, 'src/bin/ holds programs: put code in src/bin/factorylib/ and configuration in resources/deploy/'
        elif not os.access(path, os.X_OK):
            yield path, 1, ('src/bin/ holds executables: put configuration in resources/deploy/ and other data '
                            f'in resources/, mapped to its installed path by SOURCE_FILES in {INSTALLER}')


def docs_are_installed_guides(context):
    """resources/docs/ holds only the guides the installer ships; plans and audits do not belong in the repository."""
    installer = context.root / INSTALLER
    docs = context.root / 'resources/docs'
    if not installer.is_file() or not docs.is_dir():
        return
    guides = _literals(installer, 'GUIDES').get('GUIDES')
    if guides is None:
        yield installer, 1, 'the installer no longer defines GUIDES; update docs-are-installed-guides'
        return
    for path in sorted(docs.rglob('*')):
        if path.is_file() and 'docs/' + path.relative_to(docs).as_posix() not in guides[1]:
            yield path, 1, (f'resources/docs/ holds only guides the installer ships (GUIDES in {INSTALLER}). '
                            'Add it to GUIDES if installed factories need it; put contributor guidance in '
                            'AGENTS.md or a skill; keep plans and audits in the PR or issue that uses them')


def agent_skills_discoverable(context):
    """Every skill in .agent/skills/ has a SKILL.md and a link in each harness's skills folder; every link resolves
    to one."""
    skills = context.root / '.agent/skills'
    names = {path.name for path in skills.iterdir() if path.is_dir()} if skills.is_dir() else set()
    for name in sorted(names):
        if not (skills / name / 'SKILL.md').is_file():
            yield skills / name, 1, 'a skill folder in .agent/skills/ needs a SKILL.md'
    for harness, folder in AGENT_SKILL_LINKS.items():
        links = context.root / folder
        for name in sorted(names):
            link = links / name
            if not link.is_symlink() or os.readlink(link) != f'../../.agent/skills/{name}':
                yield link, 1, (f'agents working on this repository discover .agent/skills/{name} through {harness}: '
                                f'link it with `ln -s ../../.agent/skills/{name} {folder}/{name}`')
        if links.is_dir():
            for link in sorted(links.iterdir()):
                if link.name not in names:
                    yield link, 1, (f'{folder}/ links only to skills in .agent/skills/; this one is stale or points '
                                    'elsewhere: remove it, or move its skill to .agent/skills/')

# An inline link or image destination, optionally in angle brackets and followed by a title.
LINK = re.compile(r'\]\(\s*<?([^)\s>]+)>?(?:\s+(?:"[^"]*"|\'[^\']*\'|\([^)]*\)))?\s*\)')
FENCE = re.compile(r' {0,3}(`{3,}|~{3,})(.*)$')
HEADING_LINE = re.compile(r' {0,3}#{1,6}(?:\s|$)')
BLOCK_START = re.compile(r' {0,3}(?:#{1,6}(?:\s|$)|[-*+][ \t]|\d+[.)][ \t])')
QUOTE = re.compile(r' {0,3}>')
CODE_SPAN = re.compile(r'(`+)(?!`)(?:.|\n)+?(?<!`)\1(?!`)')
# Dot-folders that hold documentation; the rest hold tool state and local evidence.
DOCUMENTED_DOT_FOLDERS = {'.agent', '.github'}


def _documents(context):
    """The repository's Markdown documentation, without dependencies, tool state or local evidence."""
    for path in sorted(context.root.rglob('*.md')):
        parts = path.relative_to(context.root).parts
        if 'node_modules' in parts or any(p.startswith('.') and p not in DOCUMENTED_DOT_FOLDERS for p in parts[:-1]):
            continue
        yield path


def _prose(path):
    """(line number, line) for each line of Markdown outside YAML frontmatter and code blocks.

    A fence opens with three or more backticks or tildes, indented at most three spaces, and closes on a line of
    at least as many of the same character and nothing else. An indented code block is four spaces in, after a
    blank line and outside a list. Skipped code is reported as one blank line, so blocks stay apart.
    """
    lines = path.read_text(errors='replace').splitlines()
    start = 0
    if lines and lines[0].strip() == '---':
        start = next((n + 1 for n in range(1, len(lines)) if lines[n].strip() in ('---', '...')), 0)
    fence, blank, listed = None, True, False
    for number, line in enumerate(lines[start:], start + 1):
        opened = FENCE.match(line)
        if fence:
            if opened and opened.group(1)[0] == fence[0] and len(opened.group(1)) >= len(fence) \
                    and not opened.group(2).strip():
                fence = None
                yield number, ''
                blank = True
            continue
        if opened and not (opened.group(1)[0] == '`' and '`' in opened.group(2)):
            fence = opened.group(1)
            continue
        if not line.strip():
            blank = True
            yield number, line
            continue
        if blank and not listed and re.match(r'(?: {4}|\t)', line):
            yield number, ''
            continue
        if not line[:1].isspace():
            listed = bool(re.match(r'(?:[-*+]|\d+[.)])[ \t]', line))
        blank = False
        yield number, line


def _links(path):
    """(line number, destination) for each inline link outside code, with code spans that cross lines."""
    paragraph = []

    def flush():
        text = '\n'.join(line for _, line in paragraph)
        text = CODE_SPAN.sub(lambda m: re.sub(r'[^\n]', ' ', m.group(0)), text)
        for match in LINK.finditer(text):
            yield paragraph[0][0] + text.count('\n', 0, match.start()), match.group(1)

    quoted = False
    for number, line in _prose(path):
        # A code span crosses lines only within one paragraph: a blank line, a heading, a list item or the
        # start of a quote ends it, and a heading is a block of its own.
        quote = bool(QUOTE.match(line))
        if paragraph and (not line.strip() or BLOCK_START.match(line) or quote and not quoted):
            yield from flush()
            paragraph = []
        quoted = quote
        if line.strip():
            paragraph.append((number, line))
        if HEADING_LINE.match(line):
            yield from flush()
            paragraph = []
    if paragraph:
        yield from flush()


def relative_links_resolve(context):
    """Every relative Markdown link in the repository's documentation points at a file or folder that exists."""
    for path in _documents(context):
        for number, link in _links(path):
            target = link.split('#', 1)[0]
            if target and not re.match(r'[a-z][a-z0-9+.-]*:', target) and not target.startswith('/') \
                    and not os.path.lexists(path.parent / target):
                yield path, number, (f'links to {target}, which does not exist: a move left it behind. Point it '
                                     'at the new location, relative to this file')


def _rendered(text):
    """A heading's visible text: code spans keep their content literally, also inside a link's text;
    outside them links and images keep their text, and emphasis and HTML are dropped."""
    spans = []

    def hold(match):
        spans.append(match.group(2))
        return f'\0{len(spans) - 1}\0'
    text = re.sub(r'(`+)(.+?)\1', hold, text)
    text = re.sub(r'!?\[([^\]]*)\]\([^)]*\)', r'\1', text)
    text = re.sub(r'<[^>]+>', '', text).replace('*', '')
    text = re.sub(r'(?<![^\W_])_+|_+(?![^\W_])', '', text)
    return re.sub(r'\0(\d+)\0', lambda m: spans[int(m.group(1))], text)


def anchors(path):
    """The fragment ids GitHub gives a Markdown file's headings: ATX and setext, outside code and frontmatter."""
    found, previous = set(), None
    for _, line in _prose(path):
        atx = re.match(r' {0,3}#{1,6}(?:[ \t]+(.*?))?(?:[ \t]+#+)?[ \t]*$', line)
        setext = previous and re.match(r' {0,3}(=+|-+)[ \t]*$', line)
        text = atx.group(1) or '' if atx else previous if setext else None
        previous = None if atx or setext or not line.strip() or line.lstrip().startswith(('|', '>', '-', '*', '+')) \
            else line.strip()
        if text is None:
            continue
        slug = re.sub(r'[^\w\- ]', '', _rendered(text).strip().lower()).replace(' ', '-')
        name, n = slug, 0
        while name in found:
            n += 1
            name = f'{slug}-{n}'
        found.add(name)
    return found


def link_anchors_resolve(context):
    """Every relative Markdown link to a section names a heading that the linked file still has."""
    cache = {}
    for path in _documents(context):
        for number, link in _links(path):
            target, _, fragment = link.partition('#')
            if not fragment or re.match(r'[a-z][a-z0-9+.-]*:', target) or target.startswith('/'):
                continue
            linked = (path.parent / target).resolve() if target else path
            if linked.suffix != '.md' or not linked.is_file():
                continue
            if linked not in cache:
                cache[linked] = anchors(linked)
            if fragment not in cache[linked]:
                yield path, number, (f'links to section #{fragment} of {target or "this file"}, which has no such '
                                     'heading: a move or rename left it behind. Point it at the section\'s '
                                     'current file and heading')


# The vault notes installations receive, and the line the factory reads as a section label in them
# (planning/model/bodies.py, section): a line at the margin that ends in a colon.
VAULT = 'resources/obsidian-vault'
SECTION_LABEL = re.compile(r'[A-Za-z][^\n]*:[ \t]*')
LIST_ITEM = re.compile(r' {0,3}(?:[-*+]|\d+[.)])[ \t]+(.*)')
ENDS_PARAGRAPH = re.compile(r' {0,3}(?:([-*_])(?:[ \t]*\1){2,}[ \t]*|#{1,6}(?:[ \t].*)?)')  # A break or a heading.


def _opens_paragraph(item):
    """Whether a list item line starts a paragraph: it holds text, not a heading, a break or a fence."""
    while (match := LIST_ITEM.match(item)):
        item = match[1]
    return bool(item.strip()) and not ENDS_PARAGRAPH.fullmatch(item) and not item.lstrip().startswith(('```', '~~~'))


def vault_labels_start_paragraphs(context):
    """A section label in shipped vault Markdown starts a paragraph of its own, never inside a list item's.

    The paragraph a list item opens runs on, through its continuation lines, until a blank line, a thematic
    break or a heading ends it; a label line before that renders inside the item.
    """
    for path in sorted((context.root / VAULT).rglob('*.md')):
        item, previous = False, 0
        for number, line in _prose(path):
            text = line.rstrip()
            if previous != number - 1 or not text or ENDS_PARAGRAPH.fullmatch(text):
                item = False
            elif LIST_ITEM.match(text):
                item = _opens_paragraph(text)
            elif item and SECTION_LABEL.fullmatch(text):
                yield path, number, (f'{text.strip()!r} continues a list item, so Markdown renders it inside that '
                                     'item while the factory reads it as a new section: put a blank line before it')
            previous = number


# The repository's Markdown, where a program is run from its source path (`src/bin/`) or named by its
# installed one (`.software-factory/bin/`): repository docs and the shipped skills and guides alike.
REPOSITORY_DOCS = ('AGENTS.md', 'README.md', 'handbook/*.md', 'decisions/*.md', '.agent/**/*.md',
                   'src/**/README.md', 'tests/README.md',
                   'resources/**/*.md')
PATH_PREFIXES = ('src/', '.software-factory/')


def programs_by_current_path(context):
    """Repository documentation names factory programs as src/bin/<program> or .software-factory/bin/<program>."""
    programs = {path.name for path in (context.root / 'src/bin').iterdir()
                if path.is_file() and os.access(path, os.X_OK)} if (context.root / 'src/bin').is_dir() else set()
    if not programs:
        return
    mention = re.compile(r'(?<![\w-])((?:\S*?/)?)bin/(' + '|'.join(sorted(map(re.escape, programs))) + r')(?![\w-])')
    paths = sorted({path for pattern in REPOSITORY_DOCS for path in context.root.glob(pattern)})
    for path in paths:
        for number, line in enumerate(path.read_text(errors='replace').splitlines(), 1):
            for match in mention.finditer(line):
                if not match.group(1).endswith(PATH_PREFIXES):
                    yield path, number, (f'names bin/{match.group(2)}, which moved: write src/bin/{match.group(2)} to '
                                         f'run it from this checkout, or .software-factory/bin/{match.group(2)} for '
                                         'an installation')


RULES = (
    Rule('source-layout', 'code', 'top-level entries not in TOP_LEVEL; unshipped files in resources/; '
         'repository-only skills among shipped ones', source_layout),
    Rule('resources-through-resolver', 'code', 'shipped resources reached from the runtime root',
         resources_through_resolver),
    Rule('agent-skills-discoverable', 'code', 'repository skills without an OMP or Claude Code link, and stale or '
         'foreign links in .omp/skills/ or .claude/skills/', agent_skills_discoverable),
    Rule('relative-links-resolve', 'code', 'relative Markdown links to files or folders that do not exist',
         relative_links_resolve),
    Rule('link-anchors-resolve', 'code', 'relative Markdown links to a section heading that the linked file does '
         'not have', link_anchors_resolve),
    Rule('programs-by-current-path', 'code', 'factory programs named by their old bin/ path in repository '
         'documentation', programs_by_current_path),
    Rule('sourced-files-are-silent', 'code', 'scripts that source a state file without hiding what Bash prints',
         sourced_files_are_silent),
    Rule('bin-holds-programs', 'code', 'configuration and other non-executable files in src/bin/', bin_holds_programs),
    Rule('docs-are-installed-guides', 'code', 'documents in resources/docs/ that the installer does not ship',
         docs_are_installed_guides),
    Rule('vault-labels-start-paragraphs', 'code', 'a section label in shipped vault Markdown right after a list '
         'item, where it renders inside the item', vault_labels_start_paragraphs),
)
