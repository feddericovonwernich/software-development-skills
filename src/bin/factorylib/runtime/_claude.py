"""The Claude Code harness adapter: Claude Code session transcripts and how Herdr and the process table show one.

A Claude Code transcript is `<projects>/<slug of the launch directory>/<session id>.jsonl`, where the slug
replaces every character but ASCII letters and digits with `-`. It has no header line: every entry is a
JSON object with a `type`, most carry the `sessionId`, and conversational entries also carry the `cwd`.
Only identity fields and the owner's answers are read; prompts and tool output are never copied.

Herdr detects `agent: claude` in a pane but reports no session reference unless its Claude integration is
installed, which the factory does not require. The launcher names the session with `--session-id`, so the
foreground process's launch argument identifies it (ADR-027).
"""
import contextlib
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import tempfile
import time

from ..core import Failure

NAME = 'claude'
# An exact Claude Code model id, as Claude Code reports it to its hooks. Aliases (`sonnet`, `opus`) are refused:
# the launcher pins the startup model before Claude Code resolves an alias, so only an exact id can match.
MODEL = re.compile(r'claude-[a-z0-9]+(?:[-.][a-z0-9]+)*')
# Claude Code shortens longer slugs with a hash of the path; such a directory is not derived here.
_SLUG_LIMIT = 200
# The entries before the first one with a cwd are a handful of bookkeeping lines.
_HEADER_LINES = 64
_LAUNCH = ('--session-id', '--resume')
_LOCK_SECONDS = 30


# A Claude Code lane (ADR-029): the MCP server Claude Code starts once per session hosts the native core, and
# each hook event runs the hook client, which forwards it to that host on the lane's socket.
LANE_SERVER = 'factory'
# Claude Code honours this many consecutive Stop blocks before it lets the agent stop anyway.
_STOP_BLOCKS = 8
# The hook events a lane subscribes to: the hook client's deadline (ms), within Claude Code's timeout (s). A
# hook that Claude Code times out does not refuse, so the client answers first, with a refusal if it must.
_HOOKS = (('SessionStart', 50_000, 60), ('UserPromptSubmit', 50_000, 60), ('PreToolUse', 90_000, 100),
          ('PostToolUse', 20_000, 30), ('Stop', 90_000, 100), ('SessionEnd', 1_000, 2))
# The longest Unix socket path every platform accepts.
SOCKET_LIMIT = 103


# The Claude Code built-ins a lane may use: those the registration maps onto the core (claude/tools.ts).
# `ToolSearch` is left out: the launcher turns tool search off so the factory's MCP tools load directly.
LANE_TOOLS = ('Read', 'Write', 'Edit', 'MultiEdit', 'NotebookEdit', 'Bash', 'Glob', 'Grep', 'AskUserQuestion',
              'TodoWrite', 'Agent', 'Task', 'WebSearch', 'WebFetch', 'Skill')
# A fresh reviewer's capabilities, as on OMP: read and todo, and the factory's three review tools.
FRESH_TOOLS = ('Read', 'TodoWrite')
FRESH_FACTORY_TOOLS = ('factory_assignment_context', 'factory_review_source', 'factory_submit_verdict')
# A lane is unattended, so it never asks for a permission: what its allow rules name runs, anything else is
# refused, and the factory's PreToolUse guard still denies within that.
PERMISSION_MODE = 'dontAsk'
# Claude Code's built-in plugins load under every setting source. The one that brings tools of its own is turned
# off, as is Claude in Chrome (`--no-chrome`), so a lane sees only its built-ins and the factory's tools.
DISABLED_PLUGINS = ('cc-plugin-easel@builtin',)


def lane(directory, session, extension, bun, *, fresh_review=False, trace=None):
    """The paths, launch options and file contents of a Claude Code lane, for the session the launcher names.

    `directory` is the lane's private directory, `extension` the factory-trace package and `bun` the runtime.
    Returns `{socket, receipt, settings, mcp_config, tools, allowed_tools, permission_mode}` and the
    `{settings, mcp_config}` JSON documents: the settings hold only the factory's hooks, turn auto-memory
    off and turn off the built-in plugin that brings tools, and the MCP configuration holds only its lane host. A fresh reviewer's host registers only its
    three factory tools, so the startup check sees exactly what the lane can call. With `trace`
    (`{endpoint, headers, resource}`), the lane host exports the factory's spans there (ADR-031): Claude Code gives
    its MCP servers no OTEL_* variable, so they reach it in the server's own environment.
    """
    base = Path(directory) / session
    builtins = FRESH_TOOLS if fresh_review else LANE_TOOLS
    paths = dict(socket=f'{base}.sock', receipt=f'{base}.session.json', settings=f'{base}.settings.json',
                 mcp_config=f'{base}.mcp.json', tools=','.join(builtins),
                 allowed_tools=','.join((*builtins, f'mcp__{LANE_SERVER}')), permission_mode=PERMISSION_MODE)
    client = str(Path(extension) / 'claude/hook.ts')
    hooks = {event: [{**({'matcher': '*'} if event.endswith('ToolUse') else {}), 'hooks': [{
        'type': 'command', 'command': shlex.join([bun, client, event, paths['socket'], str(deadline)]),
        'timeout': timeout}]}] for event, deadline, timeout in _HOOKS}
    exposed = ['--tools', ','.join(FRESH_FACTORY_TOOLS)] if fresh_review else []
    server = {'type': 'stdio', 'command': bun, 'args': [
        str(Path(extension) / 'claude/mcp.ts'), '--socket', paths['socket'], '--receipt', paths['receipt'],
        '--server', LANE_SERVER, '--stop-blocks', str(_STOP_BLOCKS), '--wake', 'pane', *exposed],
        'env': {f'SOFTWARE_FACTORY_TRACE_{key.upper()}': value for key, value in (trace or {}).items()}}
    plugins = {name: False for name in DISABLED_PLUGINS}
    documents = dict(settings={'hooks': hooks, 'autoMemoryEnabled': False, 'enabledPlugins': plugins},
                     mcp_config={'mcpServers': {LANE_SERVER: server}})
    return paths, {name: json.dumps(document, indent=2, sort_keys=True) + '\n' for name, document in documents.items()}


def projects():
    """Where Claude Code keeps its transcripts: `$CLAUDE_CONFIG_DIR/projects`, by default `~/.claude/projects`."""
    base = os.environ.get('CLAUDE_CONFIG_DIR')
    return (Path(base) if base else Path.home() / '.claude') / 'projects'


def holds(path):
    """Whether a transcript path lies in Claude Code's projects directory."""
    return path.is_absolute() and path.is_relative_to(projects())


def slug(cwd):
    """The transcript directory name of a launch directory, or None when Claude Code would shorten it."""
    name = re.sub(r'[^A-Za-z0-9]', '-', str(cwd))
    return name if len(name) <= _SLUG_LIMIT else None


def session_header(path, *, limit=65536):
    """The session's identity, `{type: 'session', id, cwd}`, from its first entry with a cwd.

    Entries carry prompts, so `limit` bounds the lines read rather than their length. Raises ValueError,
    AttributeError or OSError when the transcript names no single session before a cwd.
    """
    del limit
    session = None
    with path.open('rb') as stream:
        for _ in range(_HEADER_LINES):
            raw = stream.readline()
            if not raw:
                break
            entry = json.loads(raw)
            if not isinstance(entry, dict):
                raise ValueError('Transcript entry is not an object')
            current = entry.get('sessionId')
            if current is not None:
                if not isinstance(current, str) or not current or session not in (None, current):
                    raise ValueError('Transcript names more than one session')
                session = current
            if 'cwd' in entry:
                if session is None or not isinstance(entry['cwd'], str):
                    raise ValueError('Transcript entry has a cwd but no session')
                return dict(type='session', id=session, cwd=entry['cwd'])
    raise ValueError('Transcript has no session entry')


def identified(row, ref):
    """Whether a Herdr agent row is a Claude Code session: Herdr detects the agent, with or without a reference."""
    return row.get('agent') == NAME and (ref is None or ref.harness == NAME)


def launched(argv, session):
    """Whether a Claude Code command line starts or resumes exactly this session, and does not fork it."""
    named = []
    for index, arg in enumerate(argv):
        option, equals, value = arg.partition('=')
        if option == '--fork-session':
            return False
        if option in _LAUNCH:
            named.append(value if equals else argv[index + 1] if index + 1 < len(argv) else None)
    return named == [session]


def corroborate(pane, row, ref, refs, process_info):
    """Whether a Claude Code pane is the session `refs` names, by its foreground launch argument.

    True, False, or None when it is uncertain. `process_info()` is Herdr's process information of the pane.
    A Herdr reference, when present, has already been compared; this reads the process only without one.
    """
    if ref is not None or row.get('agent') != NAME or 'id' not in refs:
        return False
    try:
        info = process_info()
        leader = info['foreground_process_group_id']
        # Claude Code's MCP servers share its foreground process group; the group leader is Claude Code.
        foreground, = (process for process in info['foreground_processes'] if process['pid'] == leader)
        if info['pane_id'] != pane or foreground['name'] != NAME:
            return None
        return foreground['cwd'] == row['cwd'] and launched(foreground['argv'], refs['id'])
    except (KeyError, TypeError, ValueError, AttributeError, OSError, subprocess.SubprocessError):
        return None


def transcript(ref, cwd):
    """The transcript of a session launched in `cwd`, or None when it cannot be derived."""
    if ref.kind == 'path':
        return Path(ref.value)
    name = slug(cwd)
    if name is None or not re.fullmatch(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}', ref.value):
        return None
    return projects() / name / f'{ref.value}.jsonl'


@contextlib.contextmanager
def _alone(config):
    """Claude Code's own lock on its configuration: a folder beside it. It is never taken from its holder, who may only
    be slow. The start of a container removes one that an earlier start left."""
    lock = config.with_name(f'{config.name}.lock')
    limit = time.monotonic() + _LOCK_SECONDS
    while True:
        try:
            lock.mkdir()
            break
        except FileExistsError:
            if time.monotonic() > limit:
                raise Failure('runtime_identity', f'{lock} has been held for {_LOCK_SECONDS} s. If no Claude Code is changing '
                              'its configuration, remove it and start again') from None
            time.sleep(0.05)
    try:
        yield
    finally:
        lock.rmdir()


def trust(repository):
    """Record that this user trusts a repository, by its root, as Claude Code documents doing by hand
    (https://code.claude.com/docs/en/permissions), and has seen the screens of its first start, which it does not
    document. An unattended lane can answer neither. Whether to do it is the caller's decision."""
    base = os.environ.get('CLAUDE_CONFIG_DIR')
    config = ((Path(base) if base else Path.home()) / '.claude.json').resolve()
    with _alone(config):
        try:
            document = json.loads(config.read_bytes()) if config.exists() else {}
            entry = document.setdefault('projects', {}).setdefault(str(repository), {})
            if entry.get('hasTrustDialogAccepted') is True and document.get('hasCompletedOnboarding') is True:
                return
            entry['hasTrustDialogAccepted'] = document['hasCompletedOnboarding'] = True
        except (AttributeError, TypeError, ValueError) as exc:
            raise Failure('runtime_identity',
                          f'{config} is damaged, so Claude Code cannot be told to trust {repository}') from exc
        with tempfile.NamedTemporaryFile('w', dir=config.parent, prefix=f'{config.name}.', delete=False) as stream:
            try:
                json.dump(document, stream, indent=2)
                stream.flush()
                os.replace(stream.name, config)
            except BaseException:
                os.unlink(stream.name)
                raise


def _asked(call):
    """The one question of a native ask, or all it was given when it is not one question."""
    questions = call.get('input', {}).get('questions') if isinstance(call.get('input'), dict) else None
    if isinstance(questions, list) and len(questions) == 1 and isinstance(questions[0], dict):
        return questions[0]
    return dict(input=call.get('input'))


def _result(entry, part, attributable):
    answered = entry.get('toolUseResult') if attributable else None
    answers = answered.get('answers') if isinstance(answered, dict) else None
    answers = list(answers.items()) if isinstance(answers, dict) else []
    return dict(call=part.get('tool_use_id'), ok=part.get('is_error') in (None, False) and bool(answers),
                answers=answers, confirmed={question for question, _ in answers}, delegated={question for question, _ in answers})


def approval_entry(entry):
    """A Claude Code transcript entry as the owner-approval decision reads it (see runtime.approval_entries).

    The Claude Code native ask is an assistant `tool_use` of `AskUserQuestion` with the form as its one
    question, answered by a user entry's `tool_result` whose `toolUseResult.answers` maps the question to
    the chosen option's label. Typed user messages, meta entries and sidechains (subagents) carry nothing,
    as OMP's chat messages do not.
    """
    if not isinstance(entry, dict):
        return None
    message = entry.get('message')
    content = message.get('content') if isinstance(message, dict) else None
    if entry.get('isSidechain') is not False or entry.get('isMeta') or not isinstance(content, list):
        return dict(asks=[], results=[])
    parts = [part for part in content if isinstance(part, dict)]
    if entry.get('type') == 'assistant' and message.get('role') == 'assistant':
        calls = [(part.get('id'), _asked(part)) for part in parts
                 if part.get('type') == 'tool_use' and part.get('name') == 'AskUserQuestion']
        return dict(asks=[(call, asked.get('question')) for call, asked in calls], asked=[asked for _, asked in calls], results=[])
    if entry.get('type') == 'user' and message.get('role') == 'user':
        results = [part for part in parts if part.get('type') == 'tool_result']
        return dict(asks=[], results=[_result(entry, part, len(results) == 1) for part in results])
    return dict(asks=[], results=[])
