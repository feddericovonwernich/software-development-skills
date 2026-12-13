import json
import tempfile
import unittest
from pathlib import Path

from verification.core import event, events
from verification.report import report


class ReportTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.run_dir = Path(temporary.name).resolve() / "run"
        self.run_dir.mkdir()
        self.manifest = {
            "id": "0" * 32, "project": str(self.run_dir.parent / "candidate"),
            "candidate": "a" * 40, "scenario": "wordcount", "version": 1,
            "mode": "qualification", "model": "provider/model", "created": "2026-01-01T00:00:00Z",
            "limit_seconds": 60, "tool_revision": "b" * 40,
        }
        self.assessment = dict(
            verdict="PASS", summary="Independent observations support the qualification.",
            environment="PASS", process="PASS", integrity="PASS", recovery="NOT_EXERCISED",
            evidence=[self.retain("assessment.txt")],
        )

    def retain(self, name, text="independent evidence\n"):
        (self.run_dir / name).write_text(text, encoding="utf-8")
        return name

    def read_json(self, name):
        return json.loads((self.run_dir / name).read_text(encoding="utf-8"))

    def launch(self):
        event(self.run_dir, "launch", project=self.manifest["project"], session="launched-session")

    def accept(self, passed=True, reference=None):
        event(self.run_dir, "acceptance", passed=passed, revision="c" * 40,
              evidence=reference if reference is not None else self.retain("acceptance.txt"))

    def write_report(self, **overrides):
        return report(self.run_dir, self.manifest, self.assessment | overrides)

    def snapshot(self, name, session, project, *usages):
        entries = [{"type": "session", "id": session, "cwd": project}]
        entries += [{"type": "message", "message": {"role": "assistant", "usage": usage}}
                    for usage in usages]
        return self.retain(name, "".join(json.dumps(entry) + "\n" for entry in entries))

    def test_pass_retains_independent_acceptance_and_observation_references(self):
        event(self.run_dir, "installed", build="candidate-build")
        self.launch()
        event(self.run_dir, "customer_intent")
        event(self.run_dir, "customer")
        event(self.run_dir, "started")
        event(self.run_dir, "observation", identity_verified=True, evidence=self.retain("observation.json", "{}"))
        self.accept()
        result = self.write_report(findings=["Retained a predefined customer answer."])
        metrics = self.read_json(result["metrics_path"])
        self.assertEqual(self.read_json(result["path"]), result)
        self.assertEqual(result["installed_build"], "candidate-build")
        self.assertEqual(result["dimensions"]["product"], "PASS")
        self.assertEqual(result["dimensions"]["autonomy"], "PASS")
        self.assertEqual(result["acceptance"]["revision"], "c" * 40)
        self.assertEqual(result["evidence"], ["assessment.txt", "acceptance.txt", "observation.json"])
        self.assertGreaterEqual(metrics["launch_to_acceptance_seconds"], 0)
        self.assertEqual(metrics["customer_messages"], 1)
        self.assertIsNone(metrics["omp_session_tokens"])
        final = events(self.run_dir)[-1]
        self.assertEqual((final["kind"], final["verdict"], final["path"]), ("report", "PASS", result["path"]))

    def test_coordinator_metrics_ignore_title_and_never_export_content(self):
        self.launch()
        folder = Path(self.manifest["project"]) / ".software-factory/verification-sessions" / self.manifest["id"]
        folder.mkdir(parents=True)
        rows = [{"type": "title", "title": "private title"},
                {"type": "session", "id": "launched-session", "cwd": self.manifest["project"]},
                {"type": "message", "message": {"role": "assistant", "content": [{"type": "toolCall"}],
                 "usage": {"input": 12, "cacheRead": 4, "output": 2, "cost": {"total": 0.01}}}}]
        (folder / "session.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows))
        report_data = self.write_report(verdict="BLOCKED")
        self.assertEqual(report_data["dimensions"]["autonomy"], "INCONCLUSIVE")
        metrics = self.read_json(report_data["metrics_path"])
        self.assertEqual([metrics["coordinator_" + key] for key in ("turns", "tool_calls", "input", "cache_read", "output", "cost_usd")],
                         [1, 1, 12, 4, 2, 0.01])
        self.assertNotIn("private title", json.dumps(metrics))

    def test_pass_requires_acceptance_and_each_applicable_judgment(self):
        self.launch()
        with self.assertRaisesRegex(ValueError, "product"):
            self.write_report()
        self.accept(reference="missing.txt")
        with self.assertRaisesRegex(ValueError, "product"):
            self.write_report()
        self.accept(passed=False)
        with self.assertRaisesRegex(ValueError, "product"):
            self.write_report()
        self.assertEqual(self.write_report(verdict="FAIL")["dimensions"]["product"], "FAIL")
        self.accept()
        for dimension in ("environment", "process", "integrity", "recovery"):
            with self.subTest(dimension=dimension), self.assertRaisesRegex(ValueError, dimension):
                self.write_report(**{dimension: "BLOCKED"})
        self.assertEqual([entry["verdict"] for entry in events(self.run_dir)
                          if entry["kind"] == "report"], ["FAIL"])

    def test_refuses_missing_and_escaping_assessment_evidence(self):
        outside = self.run_dir.parent / "outside.txt"
        outside.write_text("not retained", encoding="utf-8")
        (self.run_dir / "link.txt").symlink_to(outside)
        for references in ([], ["missing.txt"], ["../outside.txt"], [str(outside)], ["link.txt"], ["."]):
            with self.subTest(references=references), self.assertRaisesRegex(ValueError, "evidence"):
                self.write_report(verdict="INCONCLUSIVE", evidence=references)
        self.assertFalse((self.run_dir / "reports").exists())

    def test_intent_blocks_qualification_promotion_and_reports_keep_history(self):
        original = self.write_report(verdict="INCONCLUSIVE")
        partial = self.run_dir / "reports/0002"
        partial.mkdir()
        (partial / "metrics.json").write_text("interrupted write", encoding="utf-8")
        self.launch()
        event(self.run_dir, "intervention_intent")
        self.accept()
        with self.assertRaisesRegex(ValueError, "autonomy"):
            self.write_report()
        later = self.write_report(verdict="INVALID")
        self.assertEqual(later["dimensions"]["autonomy"], "FAIL")
        self.assertEqual(later["dimensions"]["product"], "PASS")
        metrics = self.read_json(later["metrics_path"])
        self.assertEqual((metrics["intervention_intents"], metrics["interventions"]), (1, 0))
        self.assertIsNone(self.read_json(original["metrics_path"])["launch_to_acceptance_seconds"])
        self.assertEqual(self.read_json(original["path"])["verdict"], "INCONCLUSIVE")
        self.assertEqual((partial / "metrics.json").read_text(encoding="utf-8"), "interrupted write")
        self.assertEqual(later["version"], 3)

    def test_omp_usage_requires_one_retained_snapshot_bound_to_launch(self):
        self.launch()
        event(self.run_dir, "customer")
        event(self.run_dir, "started")
        event(self.run_dir, "observation", identity_verified=True)
        self.accept()
        project = self.manifest["project"]
        usage = {"totalTokens": 4, "cost": {"total": 0.125}}
        wrong_session = self.snapshot("unrelated.jsonl", "another-session", project, usage)
        wrong_project = self.snapshot("wrong-project.jsonl", "launched-session", "/other", usage)
        matched = self.snapshot("matched.jsonl", "launched-session", project, usage, usage)
        partial = self.snapshot("partial.jsonl", "launched-session", project, usage, {"totalTokens": 3})
        references = self.assessment["evidence"] + [wrong_session, wrong_project]
        for additional, expected in (
            ([], (None, None, None)),
            ([matched], (8, 0.25, matched)),
            ([partial], (7, None, partial)),
            ([matched, partial], (None, None, None)),
        ):
            with self.subTest(additional=additional):
                result = self.write_report(evidence=references + additional)
                metrics = self.read_json(result["metrics_path"])
                self.assertEqual((metrics["omp_session_tokens"], metrics["omp_session_cost_usd"],
                                  metrics["omp_session_evidence"]), expected)


if __name__ == "__main__":
    unittest.main()
