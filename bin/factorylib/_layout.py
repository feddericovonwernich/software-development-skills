"""Use the canonical factory-run-layout helper in process."""

import argparse
from pathlib import Path
import runpy
import subprocess

from .core import Failure


_helper = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'factory-run-layout'))
validation_pass = _helper['validation_pass']


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError(message)


_parser = _helper['build_parser'](_Parser)


def layout(*args):
    try:
        parsed = _parser.parse_args([str(arg) for arg in args])
        result = _helper['resolve'](parsed)
        return {key: str(value) if isinstance(value, Path) else value for key, value in result.items()}
    except (OSError, ValueError, TypeError, KeyError, RuntimeError, subprocess.CalledProcessError):
        raise Failure('invalid_layout', 'Factory delivery layout is invalid') from None
