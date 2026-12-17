"""Paths, as PurePosixPath reads them, without importing pathlib."""


def _split(path):
    if not isinstance(path, str):
        raise TypeError(f'expected a str path, not {type(path).__name__}')
    root = '//' if path.startswith('//') and not path.startswith('///') else '/' if path.startswith('/') else ''
    return root, [part for part in path.split('/') if part and part != '.']


def posix_path(path):
    """The normal form of a POSIX path: two paths name the same file exactly when these are equal."""
    root, parts = _split(path)
    return root + '/'.join(parts) or '.'


def ancestor_name(path, depth):
    """The name of the depth-th parent of a path (Path(path).parent.parent.name for depth 2)."""
    _, parts = _split(path)
    return parts[-depth - 1] if len(parts) > depth else ''


def gate_folder(link):
    """The gate folder a round link sits in."""
    return ancestor_name(link, 2)
