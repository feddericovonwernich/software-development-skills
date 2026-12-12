"""Use the canonical factory-run-layout helper."""

import json
from pathlib import Path
import subprocess

from .core import Failure


_HELPER = Path(__file__).resolve().parents[1] / "factory-run-layout"


def layout(*args):
    try:
        output = subprocess.run([str(_HELPER), *(str(arg) for arg in args)],
                                capture_output=True, text=True, check=True)
        result = json.loads(output.stdout)
        if not isinstance(result, dict):
            raise ValueError
        return result
    except (OSError, subprocess.CalledProcessError, ValueError):
        raise Failure("invalid_layout", "Factory delivery layout is invalid") from None
