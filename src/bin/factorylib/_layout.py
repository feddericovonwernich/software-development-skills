"""Use the canonical factory-run-layout helper in process."""

import argparse
import json
from pathlib import Path
import runpy
import subprocess

from .core import HOME, Failure


_helper = runpy.run_path(str(HOME / 'bin/factory-run-layout'))
validation_pass = _helper['validation_pass']
# The run layout's names the application uses: the runs folder, lane directories, a safe path component, ignored paths.
RUNS = _helper['RUNS']
LANE_DIRECTORIES = _helper['LANES']  # Where each lane's attempts live in a round.
layout_component = _helper['component']
ignored = _helper['ignored']



def verify_retained(root, path, sha256):
    """The layout helper's check of a retained file. Raises OSError, CalledProcessError or ValueError."""
    checked = subprocess.run([str(HOME / 'bin/factory-run-layout'), 'verify', str(root), str(path), sha256],
                             capture_output=True, text=True, check=True)
    return json.loads(checked.stdout)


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
