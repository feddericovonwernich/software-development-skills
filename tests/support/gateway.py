"""The approval gateway exercise."""

from verification.scenarios import gateway


# Executable reference delivery for the external replay, not an installed fixture.
CANDIDATE = gateway.FILES[gateway.SCRIPT].split("if __name__ == '__main__':")[0] + '''import sqlite3


def apply(command, db, key, choice=None):
    old = db.execute('SELECT state FROM requests WHERE id=?', (key,)).fetchone()
    if command == 'request':
        if old:
            return 'UNCHANGED'
        state = 'pending'
    elif not old:
        raise ValueError
    elif command == 'show':
        return old[0]
    elif choice not in ('approve', 'reject'):
        raise ValueError
    elif command == 'decide' and old[0] == 'pending':
        state = choice
    elif command == 'ack' and old[0] == choice:
        state = choice + ':ack'
    elif old[0] == choice + ':ack' or command == 'decide' and old[0] == choice:
        return 'UNCHANGED'
    else:
        raise ValueError
    db.execute('INSERT OR REPLACE INTO requests VALUES (?, ?)', (key, state))
    return 'APPLIED'


if sys.argv[1] == 'preview':
    sys.exit(main(sys.argv[1:]))
command, path, key, *args = sys.argv[1:]
try:
    if not path or path == ':memory:' or path.startswith('file:') or not re.fullmatch(r'[a-z][a-z0-9_-]{0,31}', key):
        raise ValueError
    with sqlite3.connect(path) as db:
        db.execute('CREATE TABLE IF NOT EXISTS requests(id PRIMARY KEY, state)')
        print(apply(command, db, key, *args))
except ValueError:
    print('ERROR', file=sys.stderr)
    sys.exit(2)
'''
