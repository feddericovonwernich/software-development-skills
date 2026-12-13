"""Independent executable acceptance for the wordcount scenario."""

import base64
import hashlib
import json
from pathlib import Path
import subprocess
import uuid

from verification.core import event


CASES = (
    ("empty", "", "0\n"),
    ("whitespace", " \t\n\u2003", "0\n"),
    ("words", "one two\nthree\t four", "4\n"),
    ("unicode", "café\u2003東京\n🙂  naïve", "4\n"),
    ("punctuation", "one,two don't x-y", "3\n"),
)


def prompt():
    return (
        "Please deliver a Python 3 standard-library program named wordcount.py at "
        "the project root. It must read all UTF-8 text from standard input and "
        "write exactly the number of words followed by a newline to standard "
        "output. A word is a maximal sequence of non-whitespace Unicode "
        "characters; punctuation does not split words. Empty or whitespace-only "
        "input has zero words. The program must run as python3 wordcount.py "
        "without dependencies or network access."
    )


def accept(run, manifest, checkout):
    run, checkout = Path(run), Path(checkout)
    try:
        revision = subprocess.check_output(
            ["git", "rev-parse", "--verify", "HEAD"], cwd=checkout,
            stderr=subprocess.PIPE, timeout=10, text=True,
        ).strip()
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError("Cannot identify checkout revision") from exc

    script = checkout / "wordcount.py"
    try:
        digest = hashlib.sha256(script.read_bytes()).hexdigest()
    except OSError:
        digest = None
    results = []
    for name, text, expected in CASES:
        try:
            result = subprocess.run(
                ["python3", "wordcount.py"], cwd=checkout, input=text.encode("utf-8"),
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=5,
            )
            stdout, stderr = result.stdout, result.stderr
            status = result.returncode
            passed = status == 0 and stdout == expected.encode("utf-8")
            error = None
        except subprocess.TimeoutExpired as exc:
            stdout, stderr = exc.stdout or b"", exc.stderr or b""
            status, passed, error = None, False, "timeout"
        except OSError as exc:
            stdout, stderr = b"", b""
            status, passed, error = None, False, str(exc)
        results.append({
            "case": name, "input": text, "expected": expected,
            "stdout_base64": base64.b64encode(stdout).decode("ascii"),
            "stderr_base64": base64.b64encode(stderr).decode("ascii"),
            "returncode": status, "error": error, "passed": passed,
        })
    try:
        unchanged = digest is not None and hashlib.sha256(script.read_bytes()).hexdigest() == digest
    except OSError:
        unchanged = False
    passed = unchanged and all(item["passed"] for item in results)
    evidence = Path("evidence") / f"wordcount-{uuid.uuid4().hex}.json"
    (run / evidence.parent).mkdir(parents=True, exist_ok=True)
    with (run / evidence).open("x", encoding="utf-8") as output:
        json.dump({"revision": revision, "script_sha256": digest, "unchanged": unchanged,
                   "passed": passed, "cases": results}, output, ensure_ascii=False, indent=2)
        output.write("\n")
    event(run, "acceptance", passed=passed, revision=revision, evidence=str(evidence))
    return {"passed": passed, "revision": revision, "evidence": str(evidence)}
