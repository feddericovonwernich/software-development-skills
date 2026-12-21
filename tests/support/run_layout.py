"""A Git checkout with a ticket run layout."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from support import ROOT


HELPER = ROOT / 'src/bin/factory-run-layout'


RUN = "r-test"


TICKET = "PAY-1"


RUNS = Path(".sdlc/orchestrations")


class RunLayoutFixture(unittest.TestCase):
    def setUp(self):
        # A fixture may name its run, as one the launcher resumes must: lane launchers accept only 32 hex digits.
        self.run_id = getattr(self, 'run_id', RUN)
        directory = tempfile.TemporaryDirectory(prefix="factory-layout-")
        self.addCleanup(directory.cleanup)
        self.base = Path(directory.name)
        self.planning = self.base / "planning checkout"
        self.worktree = self.base / "delivery checkout"
        self.root = self.worktree / RUNS / self.run_id
        self.git("init", "-q", self.planning, cwd=self.base)
        (self.planning / ".gitignore").write_text("/.sdlc/orchestrations/\n")
        self.git("add", ".gitignore")
        self.git("-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "-qm", "ignore local runs")
        self.git("worktree", "add", "-qb", "delivery", self.worktree)
        self.factory = self.planning / RUNS / self.run_id / "factory/factory-run.md"
        self.factory.parent.mkdir(parents=True)
        self.factory.write_text("# Factory run\nLayout: round-first-v1\n")

    def git(self, *args, cwd=None):
        return subprocess.run(["git", *args], cwd=cwd or self.planning, check=True, capture_output=True)

    def layout(self, *args, failure=None, cwd=None, env=None):
        result = subprocess.run([sys.executable, HELPER, *args], cwd=cwd or self.planning, text=True, capture_output=True,
                                env={**os.environ, **(env or {})})
        if failure is not None:
            self.assertNotEqual(result.returncode, 0, result.stdout)
            self.assertIn(failure, result.stderr)
            return None
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)
