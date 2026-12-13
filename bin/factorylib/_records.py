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
