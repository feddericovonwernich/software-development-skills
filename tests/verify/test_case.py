import base64
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from verification import acceptance
from verification.scenarios import wordcount


class WordcountAcceptanceTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.checkout = self.root / "checkout"
        self.checkout.mkdir()
        self.run = self.root / "run"
        self.run.mkdir()
        subprocess.run(["git", "init", "-q", str(self.checkout)], check=True)
        subprocess.run(["git", "-C", str(self.checkout), "-c", "user.name=Test",
                        "-c", "user.email=test@example.invalid", "commit", "-q",
                        "--allow-empty", "-m", "initial"], check=True)

    def accept(self, source):
        (self.checkout / "wordcount.py").write_text(source, encoding="utf-8")
        with patch.object(acceptance, "event") as record:
            result = acceptance.accept(self.run, wordcount, self.checkout)
        record.assert_called_once_with(self.run, "acceptance", **result)
        evidence = json.loads((self.run / result["evidence"]).read_text(encoding="utf-8"))
        self.assertEqual(evidence["revision"], result["revision"])
        self.assertEqual(evidence["passed"], result["passed"])
        return result, evidence

    def test_valid_program_and_retained_unicode_evidence(self):
        result, evidence = self.accept('import sys\nprint(len(sys.stdin.read().split()))\n')
        self.assertTrue(result["passed"])
        self.assertTrue(all(case["passed"] for case in evidence["cases"]))
        unicode_case = next(case for case in evidence["cases"] if case["case"] == "unicode")
        self.assertEqual(base64.b64decode(unicode_case["stdout_base64"]), b"4\n")
        self.assertIn("東京", unicode_case["input"])

    def test_wrong_output_or_exit_status_fails(self):
        for source in ('print("0 ")', 'import sys\nprint(len(sys.stdin.read().split()))\nsys.exit(1)'):
            with self.subTest(source=source):
                result, evidence = self.accept(source)
                self.assertFalse(result["passed"])
                self.assertTrue(any(not case["passed"] for case in evidence["cases"]))

    def test_missing_program_fails_and_preserves_evidence(self):
        with patch.object(acceptance, "event"):
            result = acceptance.accept(self.run, wordcount, self.checkout)
        self.assertFalse(result["passed"])
        evidence = json.loads((self.run / result["evidence"]).read_text())
        self.assertIsNone(evidence["script_sha256"])
        self.assertTrue(all(not case["passed"] for case in evidence["cases"]))

    def test_timeout_fails(self):
        run = subprocess.run

        def timeout_candidate(args, **kwargs):
            if args[0] == "python3":
                raise subprocess.TimeoutExpired(args, 5)
            return run(args, **kwargs)

        with patch.object(acceptance.subprocess, "run", side_effect=timeout_candidate):
            result, evidence = self.accept('print(0)')
        self.assertFalse(result["passed"])
        self.assertTrue(all(case["error"] == "timeout" for case in evidence["cases"]))

    def test_invalid_checkout_is_refused(self):
        with self.assertRaises(ValueError):
            acceptance.accept(self.run, wordcount, self.run)

    def test_prompt_is_customer_delivery_request(self):
        prompt = wordcount.prompt()
        self.assertIn("wordcount.py", prompt)
        self.assertIn("standard input", prompt)
        self.assertNotIn("bootstrap", prompt.lower())


if __name__ == "__main__":
    unittest.main()
