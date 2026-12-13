"""Private, per-exercise records. The CLI holds the exercise lock during writes."""
import json
import os
from datetime import datetime, timezone


def now():
    return datetime.now(timezone.utc).isoformat()


def events(run):
    path = run / 'events.jsonl'
    if not path.exists():
        return []
    with path.open() as stream:
        return [json.loads(line) for line in stream]


def event(run, kind, **fields):
    record = dict(fields, kind=kind, time=now())
    with (run / 'events.jsonl').open('a') as stream:
        stream.write(json.dumps(record, allow_nan=False) + '\n')
        stream.flush()
        os.fsync(stream.fileno())
    return record
