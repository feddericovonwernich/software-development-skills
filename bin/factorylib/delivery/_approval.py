"""Verify an exact native decision in the scheduling owner’s original session."""
import hashlib
import json
import os
from pathlib import Path
import re

from ..integrations import _runtime
from ..core import Failure


def session(snapshot, owner, planning):
    status, pane = _runtime.owner(snapshot, owner, planning)
    if status != 'working':
        raise Failure('reset_held', 'Confirm the active scheduling owner in its planning pane')
    kind, name = _runtime.reference(snapshot[1][pane])
    path = Path(name if kind == 'path' else os.environ.get('SOFTWARE_FACTORY_OWNER_SESSION', ''))
    if (not path.is_absolute() or not path.is_file() or path.resolve() != path
            or path.suffix != '.jsonl' or path.is_relative_to(planning)):
        raise Failure('reset_held', 'Expected the scheduling owner’s original OMP session')
    try:
        with path.open('rb') as source:
            header = json.loads(next(source))
            if header.get('type') == 'title':
                header = json.loads(next(source))
    except (StopIteration, ValueError, AttributeError) as exc:
        raise Failure('reset_held', 'Cannot verify owner session header') from exc
    if (not isinstance(header, dict) or header.get('type') != 'session' or header.get('cwd') != str(planning)
            or not header.get('id') or kind == 'id' and header['id'] != name):
        raise Failure('reset_held', 'Owner session identity changed')
    return path


def verify(path, form, offset, *, field, label):
    # Trust only the native ask call and its matching result in Herdr's owner session.
    # A tool argument, chat message, copied response or environment flag is not a decision.
    call = approval = None
    with path.open('rb') as source:
        source.seek(offset)
        for raw in source:
            try:
                message = json.loads(raw).get('message', {})
            except (ValueError, AttributeError) as exc:
                raise Failure('reset_held', 'Reconcile incomplete coordinator session') from exc
            if message.get('role') == 'assistant':
                for part in message.get('content', []):
                    if (part.get('type') == 'toolCall' and part.get('name') == 'ask'
                            and part.get('arguments', {}).get('html') == form):
                        if call:
                            raise Failure('reset_held', 'Multiple approval submissions; request a fresh decision')
                        call = part.get('id')
            if not call or message.get('role') != 'toolResult' or message.get('toolCallId') != call:
                continue
            if approval:
                raise Failure('reset_held', 'Conflicting approval results; request a fresh decision')
            answers = (message.get('details') or {}).get('answers') or []
            if (message.get('toolName') != 'ask' or message.get('isError') is not False or len(answers) != 1
                    or answers[0].get('name') != field or answers[0].get('answer') != label
                    or not any(part.get('type') == 'text' and re.fullmatch(
                        r'User answers:\s*\{\s*"' + field + r'"\s*:\s*"approve"\s*\}\s*', part.get('text', ''))
                               for part in message.get('content', []))):
                raise Failure('reset_denied', 'No affirmative owner decision; keep blocked')
            approval = dict(session=str(path), call=call, result=hashlib.sha256(raw.rstrip(b'\n')).hexdigest())
    if approval is None:
        raise Failure('approval_required', 'Use the exact returned form in the scheduling owner’s native ask tool')
    return approval
