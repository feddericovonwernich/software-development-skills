"""An assignment's private scratch directory, under its delivery root."""

from ..core import Failure
from .evidence import _reject_symlinks


def path(root, assignment):
    return root / 'scratch' / assignment


def create(root, assignment):
    """The scratch directory, made when it is missing and never cleared. Refuses anything there that is not a directory."""
    directory = path(root, assignment)
    _reject_symlinks(directory, 'Scratch path contains a symlink')
    try:
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    except (FileExistsError, NotADirectoryError):
        raise Failure('unsafe_path', f'{directory} is not a directory; move it away, then retry') from None
    return directory
