"""Planning records: the vault notes (projects, intakes, tickets, questions, docs and templates).

A vault note is Markdown with a YAML frontmatter mapping. For now the readers return what their
callers parsed before; typed records come with the Planning aggregates.
"""
import yaml

from ..core import Failure, UniqueSafeLoader, load_note


def read_note(path, *, raw=None):
    """A vault note: (frontmatter, body)."""
    return load_note(path, raw=raw)


def parse_metadata(source):
    """Frontmatter YAML of a vault note being patched, parsed leniently (yaml.safe_load)."""
    return yaml.safe_load(source)


def parse_unique_metadata(source):
    """Frontmatter YAML of a vault note being patched, refusing duplicate keys."""
    return yaml.load(source, Loader=UniqueSafeLoader)


def read_policies(folder, names, code):
    """The texts of the vault's governing policy files in folder, in the order named.

    A file that cannot be opened or is not UTF-8 is a Failure(code): the vault's policies are
    unavailable, so nothing governed by them may proceed (ADR-010).
    """
    try:
        return tuple((folder / name).read_text(encoding='utf-8') for name in names)
    except (OSError, UnicodeError) as exc:
        raise Failure(code, f'Cannot read governing policies: {exc}') from exc
