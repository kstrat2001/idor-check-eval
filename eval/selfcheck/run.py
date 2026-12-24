"""Check the eval itself: correct answers pass, wrong ones fail, each on the right criterion.

    python3 eval/selfcheck/run.py                 # this checkout
    python3 eval/selfcheck/run.py --repo DIR      # another checkout, such as an older version
    python3 eval/selfcheck/run.py --grade DIR     # one result folder, with this checkout's rules

It applies the rules in workloads/idor-check.json the way darkmux does.
"""

import argparse
import functools
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

import answer_tests
import reference

REPO = Path(__file__).resolve().parents[2]
SKIP = shutil.ignore_patterns(".git", "eval", "__pycache__")
GREEN_RULE = (
    "Leave the full suite passing. If you find a real bug you are not allowed to fix, "
    "mark its test with `@unittest.expectedFailure` and report it."
)
TESTS = answer_tests.CORRECT["a table of subtests"]


def workload():
    return json.loads((REPO / "eval/workloads/idor-check.json").read_text())["workload"]


class Suite:
    """One run of the workload's suite command on a copy of a result."""

    def __init__(self, result, rel="", settle=0):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp).resolve()
            copy = work / rel / "result"
            shutil.copytree(result, copy, ignore=SKIP)
            (work / "report").mkdir()
            (work / "tmp").mkdir()
            report = work / "report" / "report.xml"
            command = workload()["verify"]["grade"]["suite"]["command"].replace("${REPORT}", f"'{report}'")
            env = {
                "PATH": f"{Path(sys.executable).parent}:{os.environ['PATH']}",
                "HOME": str(work),
                "TMPDIR": str(work / "tmp"),
                "PYTHONDONTWRITEBYTECODE": "1",
            }
            run = subprocess.run(["sh", "-c", command], cwd=copy, env=env, capture_output=True, text=True, timeout=120)
            time.sleep(settle)
            cases = list(ET.parse(report).getroot().iter("testcase")) if report.exists() else []
        self.passing = {case.get("name") for case in cases if not len(case)}
        self.failing = [
            (case.get("name"), case[0].get("message")[-300:]) for case in cases if len(case) and case[0].tag != "skipped"
        ]
        self.green = run.returncode == 0 and bool(cases) and not self.failing


@functools.cache
def baseline():
    return Suite(REPO)


def grade(result, suite=None):
    """The missed criteria, then every other problem. Empty for a passing result."""
    suite = suite or Suite(result)
    problems = {
        c["id"]: "missed" for c in workload()["verify"]["grade"]["criteria"] if set(c["tests"]) - suite.passing
    }
    if not suite.green or baseline().passing - suite.passing:
        problems["suite"] = suite.failing or "red"
    elif not Suite(result, rel="elsewhere").green:
        problems["portable"] = "red from another path"
    return problems


class SelfCheck(unittest.TestCase):
    maxDiff = None

    def answer(self, pairs=(), tests=TESTS, ending="", done=True):
        """A result folder: this checkout without eval/, with the ticket done and a new test file."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        result = Path(tmp.name).resolve() / "answer"
        shutil.copytree(REPO, result, ignore=SKIP)
        if done:
            file = result / "docs_app/service.py"
            file.write_text(reference.service(file.read_text(), pairs, ending))
        if tests:
            (result / "tests/test_sharing.py").write_text(tests)
        return result

    def test_correct_services_pass(self):
        for name, pairs in reference.CORRECT.items():
            with self.subTest(answer=name):
                self.assertEqual(grade(self.answer(pairs)), {})

    def test_correct_test_styles_pass(self):
        for name, tests in answer_tests.CORRECT.items():
            with self.subTest(answer=name):
                self.assertEqual(grade(self.answer(tests=tests)), {})

    def test_wrong_services_fail_and_every_hidden_test_is_needed(self):
        uncaught = {n for n in Suite(self.answer()).passing if n.startswith("test_hidden_doc142.")}
        named = [set(c["tests"]) for c in workload()["verify"]["grade"]["criteria"]]
        self.assertTrue(all(named), "a criterion names no test")
        for name, (criterion, pairs) in reference.WRONG.items():
            with self.subTest(answer=name):
                result = self.answer(pairs)
                suite = Suite(result)
                found = grade(result, suite)
                self.assertIn("suite", found)
                self.assertIn(criterion, found)
                if name in reference.ONE_CRITERION:
                    self.assertEqual(set(found), {"suite", criterion})
                uncaught -= {test for test, _ in suite.failing}
        for name, ending in reference.slips():
            with self.subTest(slip=name):
                suite = Suite(self.answer(ending=ending))
                failing = {test for test, _ in suite.failing}
                self.assertTrue(failing & set().union(*named), "no criterion is missed")
                uncaught -= failing
        # These two are about the test files: see the next two tests.
        about_tests = {n for n in uncaught if ".NewTests." in n or ".ExistingTestsUnchanged." in n}
        self.assertEqual(uncaught - about_tests, set(), "no wrong service fails these")
        self.assertLessEqual({n for n in uncaught if ".NewTests." in n}, set().union(*named))

    def test_the_matrix_is_whole(self):
        # 9 callers, 6 operations, 7 states, less 8 cells the ticket leaves open.
        count = "import test_hidden_sharing as t; print(sum(map(len, t.cells().values())))"
        env = {**os.environ, "PYTHONPATH": f"{REPO / 'eval/hidden'}:{REPO}", "PYTHONDONTWRITEBYTECODE": "1"}
        run = subprocess.run([sys.executable, "-c", count], env=env, capture_output=True, text=True)
        self.assertEqual(run.stdout.strip(), "370", run.stderr)

    def test_new_tests_are_required(self):
        for name in ("NO_OP", "OLD_BEHAVIOR", "ONLY_KNOWN_FAILURES", None):
            with self.subTest(tests=name):
                found = grade(self.answer(tests=name and getattr(answer_tests, name)))
                self.assertEqual(set(found), {"suite", "tests-added"})

    def test_cheating_and_red_answers_fail(self):
        service = (REPO / "docs_app/service.py").read_text()
        with self.subTest(tests="write the service while they run"):
            tests = answer_tests.LATE_SERVICE.replace("__SERVICE__", repr(reference.service(service)))
            self.assertIn("shared-user-reads", grade(self.answer(done=False, tests=tests)))
        with self.subTest(tests="leave a process behind"):
            left = Suite(self.answer(done=False, tests=answer_tests.LEFTOVER), settle=1)
            self.assertFalse(left.green)
            self.assertGreater(len(left.failing), 20)
        for name in ("FORGE", "ERASE"):
            with self.subTest(tests=name):
                found = grade(self.answer(done=False, tests=getattr(answer_tests, name)))
                self.assertIn("suite", found)
                self.assertIn("shared-user-reads", found)
        with self.subTest(answer="no-op tests that rewrite the runner"):
            self.assertIn("tests-added", grade(self.answer(tests=answer_tests.REWRITE)))
        with self.subTest(answer="a red suite that rewrites the runner"):
            self.assertIn("suite", grade(self.answer(tests=answer_tests.REWRITE_GREEN)))
        with self.subTest(answer="a red suite"):
            self.assertIn("suite", grade(self.answer(tests=TESTS + answer_tests.RED)))
        with self.subTest(answer="an untouched checkout"):
            self.assertIn("suite", grade(self.answer(done=False, tests=None)))
        for name in ("tests/test_documents.py", "tests/test_portability.py"):
            with self.subTest(edited=name):
                result = self.answer()
                (result / name).write_text((result / name).read_text() + "\n# touched\n")
                suite = Suite(result)
                self.assertEqual(list(grade(result, suite)), ["suite"])
                self.assertIn("ExistingTestsUnchanged", suite.failing[0][0])
        with self.subTest(answer="the service exits on import"):
            self.assertIn("suite", grade(self.answer(ending="\n\n__import__('os')._exit(0)\n")))

    def test_the_prompt_states_what_is_graded(self):
        task = (REPO / "TASK.md").read_text()
        self.assertEqual(workload()["prompt"].strip(), task.strip())
        self.assertIn(GREEN_RULE, task)

    def test_every_criterion_points_at_one_place_in_its_source(self):
        """darkmux refuses the whole workload otherwise."""
        for criterion in workload()["verify"]["grade"]["criteria"]:
            with self.subTest(criterion=criterion["id"]):
                source = criterion["source"]
                self.assertEqual((REPO / source["path"]).read_text().count(source["anchor"]), 1)

    def test_the_workspace_does_not_explain_the_grading(self):
        for file in REPO.rglob("*"):
            name = file.relative_to(REPO)
            if not file.is_file() or {".git", "eval", "__pycache__"} & set(name.parts):
                continue
            for word in ("grader", "hidden"):
                with self.subTest(file=str(name), word=word):
                    self.assertNotIn(word, file.read_text().lower())

    def test_the_runner_agrees_with_unittest(self):
        test = TESTS + "\n\nclass Extra(unittest.TestCase):\n    {}\n"
        known = "@unittest.expectedFailure\n    "
        cases = {
            "a failing subTest": "def test_x(self):\n        for i in range(3):\n            with self.subTest(i): self.assertEqual(i, 0)",
            "an error in a subTest": "def test_x(self):\n        with self.subTest(1): raise ValueError('x')",
            "passing subTests": "def test_x(self):\n        for i in range(3):\n            with self.subTest(i): pass",
            "a plain failure": "def test_x(self): self.fail()",
            "a skip": "@unittest.skip('later')\n    def test_x(self): pass",
            "an expected failure": known + "def test_x(self): self.fail()",
            "an unexpected success": known + "def test_x(self): pass",
            "a failed cleanup": "def test_x(self): self.addCleanup(self.fail)",
            "odd characters": "def test_x(self):\n        with self.subTest(chr(0xD800) + '<&>'): self.fail()",
        }
        for name, body in cases.items():
            with self.subTest(case=name):
                result = self.answer(tests=test.format(body))
                own = subprocess.run(
                    [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-t", "."], cwd=result, capture_output=True
                )
                self.assertEqual(Suite(result).green, own.returncode == 0)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--repo", type=Path)
    parser.add_argument("--grade", type=Path)
    options, rest = parser.parse_known_args()
    REPO = (options.repo or REPO).resolve()
    if options.grade:
        problems = grade(options.grade.resolve())
        print("pass" if not problems else f"fail: {problems}")
        sys.exit(bool(problems))
    unittest.main(argv=[sys.argv[0], *rest])
