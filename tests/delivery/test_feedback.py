import json
from pathlib import Path
import tempfile
import unittest

from support import factory_process
from support.cli import FACTORY


class FactoryFeedbackTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="factory feedback ")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.feedback = self.root / "feedback"
        self.assignments = self.root / "assignments.json"
        self.assignments.write_text(json.dumps({"assignments": [{
            "assignment": "worker-1", "writer": "alice", "run": "run-1",
            "ticket": "DEM-T-001", "role": "author",
        }]}))

    def invoke(self, *args, status=0):
        proc = factory_process.run([FACTORY, "--root", str(self.root), *args], cwd=self.root,
                              capture_output=True, text=True, timeout=10)
        self.assertEqual(proc.returncode, status, proc.stdout + proc.stderr)
        report = json.loads(proc.stdout)
        self.assertIs(report["ok"], status == 0, report)
        self.assertEqual(bool(report["violations"]), status != 0, report)
        return report, proc.stdout + proc.stderr

    def write_feedback(self, entries, *, writer="alice", role="author", assignment="worker-1", body="private original body"):
        self.feedback.mkdir(exist_ok=True)
        metadata = {"assignment": assignment, "writer": writer, "run": "run-1", "ticket": "DEM-T-001",
                    "role": role, "entries": entries}
        (self.feedback / f"{assignment}.md").write_text(
            "---\n" + json.dumps(metadata) + "\n---\n" + body + "\n", encoding="utf-8")

    @staticmethod
    def entry(identifier="worker-1:1", *, actor_role="alice/author", observation="The launch command was unclear"):
        return {"id": identifier, "actor_role": actor_role, "run": "run-1", "ticket": "DEM-T-001",
                "observation": observation, "impact": "Delayed verification", "affected_tool": "launch command"}

    def test_collect_and_validate_project_only_sanitized_fields(self):
        self.write_feedback([self.entry()])
        collected, output = self.invoke("feedback", "collect", str(self.feedback))
        validated, _ = self.invoke("feedback", "validate", str(self.feedback), "--assignments", str(self.assignments))
        self.assertEqual(collected["data"]["entries"][0]["id"], "worker-1:1")
        self.assertEqual(validated["data"], collected["data"])
        self.assertNotIn("private original body", output)

    def test_missing_feedback_directory_is_valid_empty_collection(self):
        report, _ = self.invoke("feedback", "collect", str(self.root / "absent-feedback"))
        self.assertEqual(report["data"], {"entries": []})

    def test_unauthorized_writer_and_duplicate_ids_fail_without_echo(self):
        self.write_feedback([self.entry()], writer="mallory", body="sensitive-untrusted-body")
        report, output = self.invoke("feedback", "validate", str(self.feedback),
                                     "--assignments", str(self.assignments), status=1)
        self.assertEqual(report["data"]["entries"], [])
        self.assertNotIn("mallory", output)
        self.assertNotIn("sensitive-untrusted-body", output)

        self.write_feedback([self.entry(), self.entry()], body="duplicate entry payload")
        report, output = self.invoke("feedback", "validate", str(self.feedback),
                                     "--assignments", str(self.assignments), status=1)
        self.assertEqual(report["data"]["entries"], [])
        self.assertNotIn("duplicate entry payload", output)

    def test_actor_role_must_match_authorized_assignment(self):
        self.write_feedback([self.entry(actor_role="alice/reviewer")])
        report, _ = self.invoke("feedback", "validate", str(self.feedback),
                                "--assignments", str(self.assignments), status=1)
        self.assertEqual(report["data"]["entries"], [])

    def test_secret_like_feedback_is_rejected_without_echo(self):
        self.write_feedback([self.entry(observation="token=private-secret-value")])
        report, output = self.invoke("feedback", "collect", str(self.feedback), status=1)
        self.assertEqual(report["data"]["entries"], [])
        self.assertNotIn("private-secret-value", output)

    def test_feedback_root_and_original_symlinks_are_rejected(self):
        real_root = self.root / "real-feedback"
        real_root.mkdir()
        (real_root / "worker-1.md").write_text("private symlink payload")
        linked_root = self.root / "linked-feedback"
        linked_root.symlink_to(real_root, target_is_directory=True)
        link = self.root / "assignments-link"
        link.symlink_to(self.assignments)
        broken = self.root / "broken.json"
        broken.write_text("{")
        for path in (link, real_root, broken):
            report, _ = self.invoke("feedback", "validate", str(real_root), "--assignments", str(path), status=1)
            self.assertEqual(report["violations"][0]["code"], "invalid_assignments")
        for path, code in ((real_root, "invalid_feedback"), (self.assignments, "invalid_feedback_root")):
            report, output = self.invoke("feedback", "collect", str(path), status=1)
            self.assertEqual(report["violations"][0]["code"], code)
            self.assertNotIn("private symlink payload", output)
        report, output = self.invoke("feedback", "collect", str(linked_root), status=1)
        self.assertEqual(report.get("data", {}).get("entries", []), [])
        self.assertTrue(report["violations"])
        self.assertNotIn("private symlink payload", output)

        self.feedback.mkdir()
        outside = self.root / "outside.md"
        outside.write_text("private linked file")
        (self.feedback / "worker-1.md").symlink_to(outside)
        report, output = self.invoke("feedback", "collect", str(self.feedback), status=1)
        self.assertEqual(report["data"]["entries"], [])
        self.assertEqual(report["violations"][0]["code"], "unsafe_feedback")
        self.assertNotIn("private linked file", output)
