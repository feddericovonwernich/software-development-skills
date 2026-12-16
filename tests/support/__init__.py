"""Fixtures and helpers shared by test modules. Test modules import from here, never from each other."""
from pathlib import Path

# The repository root. Resolve every repository path from here: a path counted from a
# module's own __file__ breaks when the module moves.
ROOT = Path(__file__).resolve().parents[2]
