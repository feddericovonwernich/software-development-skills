import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


HELPER = Path(__file__).resolve().parents[1] / "bin/factory-run-layout"
RUN = "r-test"
TICKET = "PAY-1"
RUNS = Path(".sdlc/orchestrations")


class FactoryRunLayoutTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="factory-layout-")
        self.addCleanup(directory.cleanup)
        self.base = Path(directory.name)
        self.planning = self.base / "planning checkout"
        self.worktree = self.base / "delivery checkout"
        self.root = self.worktree / RUNS / RUN
        self.git("init", "-q", self.planning, cwd=self.base)
        (self.planning / ".gitignore").write_text("/.sdlc/orchestrations/\n")
        self.git("add", ".gitignore")
        self.git("-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "-qm", "ignore local runs")
        self.git("worktree", "add", "-qb", "delivery", self.worktree)
        self.factory = self.planning / RUNS / RUN / "factory/factory-run.md"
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

    def test_validation_pass_rechecks_git_tracking_and_never_caches_originals(self):
        import runpy
        helper = runpy.run_path(str(HELPER))
        record = Path(self.layout("pin", RUN, TICKET, self.worktree, "--factory-run", self.factory)["record"])
        with helper["validation_pass"]():
            helper["open_run"](record)
            original = self.factory.read_bytes()
            self.factory.unlink()
            with self.assertRaises((ValueError, OSError)):
                helper["open_run"](record)
            self.factory.write_bytes(original)
        self.git('add', '-f', self.factory)
        with helper["validation_pass"](), self.assertRaisesRegex(ValueError, 'untracked'):
            helper["open_run"](record)

    def test_factory_to_round_originals_without_search(self):
        ticket = self.layout("factory", RUN, TICKET, self.factory)
        record = Path(ticket["record"])
        self.assertEqual(record, self.factory.parent / TICKET / "delivery.json")
        self.assertEqual(Path(ticket["dispatch"]), record.parent / "ticket-dispatch.md")
        self.assertEqual(Path(ticket["outcome"]), record.parent / "outcome-01.md")
        self.assertEqual(Path(ticket["feedback"]), self.planning / RUNS / RUN / "feedback")
        pinned = self.layout("pin", RUN, TICKET, self.worktree, "--factory-run", self.factory)
        self.assertEqual(self.layout("open", record, cwd=self.base), pinned)
        self.assertEqual(Path(pinned["delivery_root"]), self.root)
        self.assertEqual(Path(pinned["factory_run"]), self.factory)
        self.assertEqual(Path(pinned["ticket_run"]), self.root / "ticket-run.md")
        self.assertNotIn("ledger", pinned)
        self.assertEqual(Path(pinned["verification"]), self.root / "final-verification-report.md")
        self.layout("open", record, "--worktree", self.planning, failure="does not match")
        self.layout("pin", RUN, TICKET, self.worktree, "--factory-run", self.factory, failure="File exists")

        plan = self.layout("paths", record, "tests", "1", "--scope", "plan")
        self.assertEqual(Path(plan["round"]), self.root / "tests/plan/round-01/round.md")
        lane = ("paths", record, "tests", "3", "--scope", "slice-02", "--role", "fresh-b")
        first = self.layout(*lane, "--attempt", "1")
        round_root = self.root / "tests/slice-02/round-03"
        self.assertEqual(Path(first["round"]), round_root / "round.md")
        self.assertEqual(Path(first["artifact"]), round_root / "artifact")
        verdict = Path(first["outcome"])
        self.assertEqual(verdict, round_root / "review/fresh-b/attempt-01/verdict.md")
        self.assertFalse(round_root.exists(), "path resolution must not allocate unused directories")
        expected = {verdict: b"original verdict", Path(first["evidence"]) / "red.txt": b"observed RED"}
        round_index = Path(first["round"])
        round_root.mkdir(parents=True)
        round_index.write_text(f"Dispatched: {first['dispatch']}\n")
        for path, content in expected.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
            sha = hashlib.sha256(content).hexdigest()
            self.assertEqual(self.layout("verify", self.root, path, sha), {"path": str(path), "sha256": sha})
        # Resume from the pinned attempt when the verdict landed but its round link did not.
        resumed = self.layout(*lane, "--attempt", "1", cwd=self.base)
        self.assertEqual(Path(resumed["outcome"]), verdict)
        digest = hashlib.sha256(expected[verdict]).hexdigest()
        self.layout("verify", self.root, resumed["outcome"], digest, cwd=self.base)
        self.assertNotIn(str(verdict), round_index.read_text())
        second = self.layout(*lane, "--attempt", "2")
        self.assertEqual(Path(second["outcome"]), round_root / "review/fresh-b/attempt-02/verdict.md")
        self.assertEqual(verdict.read_bytes(), expected[verdict])
        author = self.layout("paths", record, "final", "1", "--role", "author", "--attempt", "1")
        self.assertEqual(Path(author["outcome"]), self.root / "final/round-01/author/attempt-01/outcome.md")
        self.assertEqual(self.git("status", "--porcelain").stdout, b"")
        self.assertEqual(self.git("status", "--porcelain", cwd=self.worktree).stdout, b"")

    def test_missing_changed_and_redirected_originals_fail_closed(self):
        record = self.layout("pin", RUN, TICKET, self.worktree, "--factory-run", self.factory)["record"]
        root = self.root / "code/round-01/evidence"
        root.mkdir(parents=True)
        proof = root / "check.txt"
        sha = hashlib.sha256(b"original").hexdigest()
        self.layout("verify", self.root, proof, sha, failure="No such file")
        proof.write_text("changed")
        self.layout("verify", self.root, proof, sha, failure="Digest mismatch")
        other = self.base / "other.txt"
        other.write_text("original")
        proof.unlink()
        proof.symlink_to(other)
        self.layout("verify", self.root, proof, sha, failure="Not a canonical absolute path")
        self.layout("verify", self.root, other, sha, failure="Expected a retained file")
        self.root.rename(self.root.with_name("disconnected"))
        self.layout("open", record, failure="Recorded delivery root is missing")

    def test_existing_and_unignored_runs_are_not_migrated(self):
        standalone = self.layout("pin", "standalone", TICKET, self.worktree)
        self.assertIsNone(standalone["factory_run"])
        self.assertEqual(self.layout("open", standalone["record"], "--worktree", self.worktree), standalone)
        self.root.mkdir(parents=True)
        prior = self.root / "review-ledger.md"
        prior.write_bytes(b"historical evidence")
        self.layout("pin", RUN, TICKET, self.worktree, "--factory-run", self.factory, failure="Delivery run already exists")
        self.assertEqual(list(self.root.iterdir()), [prior])
        self.assertEqual(prior.read_bytes(), b"historical evidence")
        self.assertFalse((self.factory.parent / TICKET / "delivery.json").exists())
        (self.worktree / ".gitignore").write_text("")
        self.layout("pin", "unignored", TICKET, self.worktree, failure="must be Git-ignored")
        self.assertFalse((self.worktree / RUNS / "unignored").exists())

    def test_pin_producer_is_preserved_on_resume(self):
        origin = {"SOFTWARE_FACTORY_BUILD": "sha256:" + "a" * 64,
                  "SOFTWARE_FACTORY_SOURCE_REVISION": "b" * 40}
        later = {"SOFTWARE_FACTORY_BUILD": "sha256:" + "c" * 64,
                 "SOFTWARE_FACTORY_SOURCE_REVISION": "d" * 40}
        for run, flags, name in ((RUN, ("--factory-run", self.factory), "delivery.json"),
                                 ("standalone", (), "layout.json")):
            with self.subTest(name=name):
                pinned = self.layout("pin", run, TICKET, self.worktree, *flags, env=origin)
                record = Path(pinned["record"])
                self.assertEqual(record.name, name)
                original = record.read_bytes()
                fields = json.loads(original)
                self.assertEqual(fields["factory_build"], origin["SOFTWARE_FACTORY_BUILD"])
                self.assertEqual(fields["factory_source_revision"], origin["SOFTWARE_FACTORY_SOURCE_REVISION"])
                self.assertEqual(self.layout("open", record, "--worktree", self.worktree, env=later), pinned)
                self.assertEqual(record.read_bytes(), original)

                del fields["factory_build"], fields["factory_source_revision"]
                record.write_text(json.dumps(fields))
                legacy = record.read_bytes()
                self.assertEqual(self.layout("open", record, env=later), pinned)
                self.assertEqual(record.read_bytes(), legacy)

    def test_pin_without_verified_session_does_not_invent_source(self):
        pinned = self.layout("pin", RUN, TICKET, self.worktree, env={
            "SOFTWARE_FACTORY_BUILD": "",
            "SOFTWARE_FACTORY_SOURCE_REVISION": "b" * 40,
        })
        record = json.loads(Path(pinned["record"]).read_bytes())
        self.assertEqual((record["factory_build"], record["factory_source_revision"]), ("unknown", "unknown"))


if __name__ == "__main__":
    unittest.main()
