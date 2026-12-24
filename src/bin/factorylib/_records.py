"""Structured delivery records and atomic publication of retained originals."""

import os
from pathlib import Path
import re
import tempfile

import yaml


def producer():
    build = os.environ.get("SOFTWARE_FACTORY_BUILD", "")
    revision = os.environ.get("SOFTWARE_FACTORY_SOURCE_REVISION", "")
    return {
        "factoryBuild": build if re.fullmatch(r"sha256:[0-9a-f]{64}", build) else "unknown",
        "factorySourceRevision": revision if re.fullmatch(r"[0-9a-f]{40}", revision) else "unknown",
    }


def render(fields: dict, body: str) -> str:
    metadata = {**fields, **producer()}
    return "---\n" + yaml.safe_dump(metadata, allow_unicode=True, sort_keys=False) + "---\n" + body


class _NoteDumper(yaml.SafeDumper):
    """YAML in the style Markdown formatters such as Prettier write: double quotes where a string needs quotes,
    and a list under a key indented below it."""

    def choose_scalar_style(self):
        style = super().choose_scalar_style()
        return '"' if style == "'" else style

    def increase_indent(self, flow=False, indentless=False):
        return super().increase_indent(flow, False)


def render_note(fields: dict, body: str) -> str:
    """A new vault note, as render writes a record, with its frontmatter in _NoteDumper's style (#183).

    Each value stays on one line: a formatter rewrites a scalar folded at PyYAML's default width.

    The project commits its vault notes, and its formatter checks them; delivery records stay out of commits
    and keep render's style, so a record replayed by a newer build still has the bytes it was published with.
    """
    return note_text({**fields, **producer()}, body)


def note_text(metadata, body):
    """A vault note with exactly this frontmatter, in _NoteDumper's style."""
    return "---\n" + yaml.dump(metadata, Dumper=_NoteDumper, allow_unicode=True, sort_keys=False,
                                width=float("inf")) + "---\n" + body


def unpublished(entry):
    """Whether a file is what a publication that was cut leaves behind: its temporary file, which nobody reads."""
    return entry.name.startswith(tempfile.gettempprefix()) and entry.is_file()


def publish(path: Path, text: str):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as output:
            temporary = Path(output.name)
            output.write(text)
        os.link(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink()
