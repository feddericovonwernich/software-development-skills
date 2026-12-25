"""The OMP harness adapter: OMP session transcripts and how Herdr and the process table show an OMP session.

Behaviour here is the factory's OMP behaviour before the harness port (ADR-027), unchanged.
"""
import json
import os
from pathlib import Path
import re
import subprocess

NAME = 'omp'
# An exact OMP model: provider/model, as the launcher passes it with --model.
MODEL = re.compile(r'[a-zA-Z0-9_.-]+/[^\s\x00-\x1f\x7f\ufeff]+')
# OMP's ask tool answers with this text; the factory trusts it only beside the structured answers.
_ANSWER = re.compile(r'User answers:\s*\{\s*"([^"]*)"\s*:\s*"(approve|delegate)"\s*\}\s*')


def session_header(path, *, limit=65536):
    """The session header of a transcript, after an optional title line. Raises ValueError,
    AttributeError or OSError when the file has none."""
    with path.open('rb') as stream:
        header = json.loads(stream.readline(limit))
        if header.get('type') == 'title':
            header = json.loads(stream.readline(limit))
    return header


def identified(row, ref):
    """Whether a Herdr agent row is an OMP session: Herdr reports its OMP session reference."""
    return ref is not None and ref.harness == NAME


def corroborate(pane, row, ref, refs, process_info):
    """Whether an OMP pane whose reference does not match is still the session `refs` names.

    An empty OMP session advertises its future transcript before the first prompt. Only the foreground
    launch argument can corroborate that pending identity: True, False, or None when it is uncertain.
    `process_info()` is Herdr's process information of the pane.
    """
    if not ref or ref.kind != 'path' or 'path' in refs or 'id' not in refs:
        return False
    path = Path(ref.value)
    if not path.name.endswith('_' + refs['id'] + '.jsonl'):
        return False
    if path.resolve() != path or os.path.lexists(path):
        return None
    try:
        info = process_info()
        foreground, = info['foreground_processes']
        if (info['pane_id'] == pane and foreground['name'] == 'omp' and foreground['cwd'] == row['cwd']
                and [arg for arg in foreground['argv'] if arg.startswith('--session-id')]
                == ['--session-id=' + refs['id']]):
            return True
    except (KeyError, TypeError, ValueError, AttributeError, OSError, subprocess.SubprocessError):
        return None
    return None


def transcript(ref, cwd):
    """The transcript path a reference names, or None when only the launch environment knows it."""
    return Path(ref.value) if ref.kind == 'path' else None


def approval_entry(entry):
    """An OMP transcript entry as the owner-approval decision reads it (see runtime.approval_entries).

    The OMP native ask is an assistant `toolCall` named `ask` with the form as its `html`, answered by a
    `toolResult` with structured answers and the `User answers: {...}` text. Chat messages carry nothing.
    """
    if not isinstance(entry, dict):
        return None
    message = entry.get('message', {})
    asks, results = [], []
    if message.get('role') == 'assistant':
        for part in message.get('content', []):
            if part.get('type') == 'toolCall' and part.get('name') == 'ask':
                given = part.get('arguments', {})
                asks.append((part.get('id'), given['html'] if isinstance(given.get('html'), str) else str(given)))
    if message.get('role') == 'toolResult':
        # Read totally: the decision looks at a result only once it answers the form's call.
        details = message.get('details')
        answers = details.get('answers') if isinstance(details, dict) else None
        content = message.get('content', [])
        said = [match.groups() for part in (content if isinstance(content, list) else [])
                if isinstance(part, dict) and part.get('type') == 'text'
                for match in [_ANSWER.fullmatch(part.get('text', '')) if isinstance(part.get('text', ''), str) else None] if match]
        results.append(dict(
            call=message.get('toolCallId'),
            ok=message.get('toolName') == 'ask' and message.get('isError') is False,
            answers=[(answer.get('name'), answer.get('answer')) if isinstance(answer, dict) else (None, None)
                     for answer in (answers if isinstance(answers, list) else [])],
            confirmed={name for name, value in said if value == 'approve'},
            delegated={name for name, value in said if value == 'delegate'}))
    return dict(asks=asks, results=results)
