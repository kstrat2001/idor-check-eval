"""Check that run_junit.py fails exactly when Python's own unittest runner does.

Run from the repo root: python3 eval/hidden/check_run_junit.py
"""

import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

RUNNER = Path(__file__).with_name("run_junit.py").read_text().replace('"__HIDDEN_TESTS__"', '""')
SUITE = """import unittest
class T(unittest.TestCase):
    def test_plain(self): pass
    {body}
"""
# What a test does, and the outcomes the report must hold (None is a pass).
CASES = {
    "a failing subTest": ("def test_x(self):\n        for i in range(3):\n            with self.subTest(i): self.assertEqual(i, 0)", [None, "failure"]),
    "an error in a subTest": ("def test_x(self):\n        with self.subTest(1): raise ValueError('x')", [None, "error"]),
    "passing subTests": ("def test_x(self):\n        for i in range(3):\n            with self.subTest(i): pass", [None, None]),
    "a plain failure": ("def test_x(self): self.fail()", [None, "failure"]),
    "a skip": ("@unittest.skip('later')\n    def test_x(self): pass", [None, "skipped"]),
    "an expected failure": ("@unittest.expectedFailure\n    def test_x(self): self.fail()", [None]),
    "an unexpected success": ("@unittest.expectedFailure\n    def test_x(self): pass", [None, "failure"]),
}


class RunJunit(unittest.TestCase):
    def test_agrees_with_unittest(self):
        wrong = []
        for name, (body, outcomes) in CASES.items():
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                (root / "tests").mkdir()
                (root / "tests" / "__init__.py").touch()
                (root / "tests" / "test_t.py").write_text(SUITE.format(body=body))
                own = subprocess.run(
                    [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-t", "."], cwd=tmp, capture_output=True
                )
                run = subprocess.run(
                    [sys.executable, "-", "report.xml"], cwd=tmp, input=RUNNER, text=True, capture_output=True
                )
                cases = ET.parse(root / "report.xml").getroot().iter("testcase")
                got = sorted((c[0].tag if len(c) else None for c in cases), key=str)
                if bool(own.returncode) != bool(run.returncode) or got != sorted(outcomes, key=str):
                    wrong.append(f"{name}: unittest exit {own.returncode}, runner exit {run.returncode}, report {got}")
        self.assertEqual(wrong, [])


if __name__ == "__main__":
    unittest.main()
