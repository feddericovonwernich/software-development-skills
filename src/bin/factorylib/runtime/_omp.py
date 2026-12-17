"""OMP session transcripts: their header and their entries, as OMP wrote them."""
import json


def session_header(path, *, limit=65536):
    """The session header of a transcript, after an optional title line. Raises ValueError,
    AttributeError or OSError when the file has none."""
    with path.open('rb') as stream:
        header = json.loads(stream.readline(limit))
        if header.get('type') == 'title':
            header = json.loads(stream.readline(limit))
    return header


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
