"""Planning records: the vault notes (projects, intakes, tickets, questions, docs and templates).

A vault note is Markdown with a YAML frontmatter mapping. For now the readers return what their
callers parsed before; typed records come with the Planning aggregates.
"""
import yaml

from ..core import UniqueSafeLoader, load_note


def read_note(path, *, raw=None):
    """A vault note: (frontmatter, body)."""
    return load_note(path, raw=raw)


def parse_metadata(source):
    """Frontmatter YAML of a vault note being patched, parsed leniently (yaml.safe_load)."""
    return yaml.safe_load(source)


def parse_unique_metadata(source):
    """Frontmatter YAML of a vault note being patched, refusing duplicate keys."""
    return yaml.load(source, Loader=UniqueSafeLoader)
