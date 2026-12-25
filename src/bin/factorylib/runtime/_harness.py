"""The agent harness port (ADR-027): which harness runs a native session, and its adapter.

A session reference is harness-qualified: `Reference(harness, kind, value)`, where kind is `id` or `path`.
Records name a session by a mapping of its known references, `{'id': ..., 'path': ..., 'harness': ...}`;
a mapping without `harness` is an OMP session, as every record before the port is.
"""
import json
from pathlib import Path
from typing import NamedTuple

from ..core import Failure
from . import _claude, _omp

ADAPTERS = {adapter.NAME: adapter for adapter in (_omp, _claude)}
HARNESSES = tuple(ADAPTERS)
DEFAULT = _omp.NAME
KINDS = ('id', 'path')


class Reference(NamedTuple):
    harness: str
    kind: str
    value: str


def launched(environ):
    """The harness this factory process runs on, as its launcher names it; None for the default harness."""
    name = environ.get('SOFTWARE_FACTORY_HARNESS') or DEFAULT
    if name not in ADAPTERS:
        raise Failure('runtime_identity', f'Unknown agent harness: {name}')
    return None if name == DEFAULT else name


def seat_lane(seat):
    """A model map seat as (harness, model). A string is an OMP provider/model, as every map before harnesses;
    an object `{"harness", "model"}` names its harness. Raises ValueError for any other value."""
    if isinstance(seat, str):
        name, model = DEFAULT, seat
    elif isinstance(seat, dict) and set(seat) == {'harness', 'model'}:
        name, model = seat['harness'], seat['model']
    else:
        raise ValueError('A seat is an OMP provider/model or {"harness": ..., "model": ...}')
    if not isinstance(name, str) or name not in ADAPTERS:
        raise ValueError(f'Unknown agent harness: {name!r}')
    if not isinstance(model, str) or not adapter(name).MODEL.fullmatch(model):
        raise ValueError(f'Invalid {name} model: {model!r}')
    return name, model


def model_harness(model):
    """The harness whose exact model ids include `model`, or None. The id patterns do not overlap: an OMP id is
    `provider/model`, and a Claude Code id never has a slash."""
    names = [name for name, adapter in ADAPTERS.items() if isinstance(model, str) and adapter.MODEL.fullmatch(model)]
    return names[0] if len(names) == 1 else None


def harness(refs):
    """The harness of a session's references, or None for one the factory does not know."""
    name = (refs or {}).get('harness', DEFAULT)
    return name if isinstance(name, str) and name in ADAPTERS else None


def adapter(name):
    return ADAPTERS[name]


def qualified(refs, kind):
    """One of a session's references, qualified by the session's harness."""
    return Reference(harness(refs), kind, refs[kind])


def only(refs, kind):
    """The session's references narrowed to one kind, keeping its harness."""
    return {kind: refs[kind], **({'harness': refs['harness']} if 'harness' in refs else {})}


def reference(agent):
    """The session reference Herdr reports for an agent row, from its own integration for that harness."""
    ref = agent.get('agent_session')
    if isinstance(ref, dict):
        for name in HARNESSES:
            if ref.get('source') == 'herdr:' + name and ref.get('agent') == name:
                kind, value = ref.get('kind'), ref.get('value')
                if kind in KINDS and isinstance(value, str) and value:
                    return Reference(name, kind, value)
    return None


def session_header(path, name=DEFAULT, *, limit=65536):
    """A transcript's session identity, `{type: 'session', id, cwd, ...}`, as its harness records it."""
    return adapter(name).session_header(path, limit=limit)


def session_matches(ref, expected, *, cwd=None):
    """Whether a reference names the session `expected` names: equal when both have its kind, otherwise
    when the transcript of the one names the session of the other (and runs in `cwd`, when given)."""
    if not ref or ref.harness != harness(expected):
        return False
    kind, value = ref.kind, ref.value
    if kind in expected:
        return expected[kind] == value
    # A harness reports a session ID at start and its absolute transcript path later.
    path, session = (value, expected['id']) if kind == 'path' else (expected['path'], value)
    file = Path(path)
    if not file.is_absolute() or file.resolve() != file or file.suffix != '.jsonl' or not file.is_file():
        return False
    try:
        header = session_header(file, ref.harness)
        return (header.get('type') == 'session' and header.get('id') == session
                and (cwd is None or header.get('cwd') == str(cwd)))
    except (ValueError, AttributeError, OSError):
        return False


def transcript(ref, cwd):
    """The transcript file a session reference names for a session launched in `cwd`, or None."""
    return adapter(ref.harness).transcript(ref, cwd)


def transcript_harness(path):
    """The harness whose transcript store holds a transcript: Claude Code's projects directory, else OMP."""
    return _claude.NAME if _claude.holds(Path(path)) else DEFAULT


def session_entries(path, offset):
    """(raw line, decoded entry or None when the line is not JSON) for each line from offset."""
    with path.open('rb') as source:
        source.seek(offset)
        for raw in source:
            try:
                entry = json.loads(raw)
            except ValueError:
                entry = None
            yield raw, entry


def approval_entries(path, offset, name=DEFAULT):
    """(raw line, entry) for each transcript line from offset, the entry as the owner-approval decision reads it:
    None for a line that is not an entry, otherwise `{'asks': [(call, form)], 'results': [result]}` with each
    result `{'call', 'ok', 'answers': [(question, label)], 'confirmed': {question}, 'delegated':
    {question}}`: what the harness says was approved, and by which choice. Claude Code reports the label alone, so there both hold
    its question. Only the harness's native ask and its answer are carried; a chat message is not a decision."""
    convert = adapter(name).approval_entry
    for raw, entry in session_entries(path, offset):
        yield raw, convert(entry)
