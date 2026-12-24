"""Grade a result: the hidden DOC-142 checks, then the result's own tests; write JUnit XML.

darkmux's grader reads JUnit, and Python's unittest does not write it.
`eval/build_workload.py` embeds this file, the hidden checks and the original
source into the workload's suite command; the model never sees any of them.

Each group of tests runs in its own process, and the hidden checks run first,
so nothing in the result's tests can change what the hidden checks reported.
"""

import contextlib
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from xml.sax.saxutils import quoteattr

HIDDEN = "__HIDDEN_TESTS__"
# Path to text, for every source file of the fixture.
ORIGINAL_SOURCE = "__ORIGINAL_SOURCE__"
HIDDEN_MODULE = "test_hidden_doc142"
RUNNER = Path(__file__).read_text()


class Recorder(unittest.TestResult):
    def __init__(self):
        super().__init__()
        self.cases = []

    def addSuccess(self, test):
        self.cases.append((test, None))

    def addFailure(self, test, err):
        self.cases.append((test, ("failure", self._exc_info_to_string(err, test))))

    def addError(self, test, err):
        self.cases.append((test, ("error", self._exc_info_to_string(err, test))))

    def addSkip(self, test, reason):
        self.cases.append((test, ("skipped", reason)))

    def addSubTest(self, test, subtest, err):
        # unittest calls no addSuccess or addFailure for a test whose subTest failed.
        if err is None or any(t is test for t, _ in self.cases):
            return
        kind = "failure" if issubclass(err[0], test.failureException) else "error"
        self.cases.append((test, (kind, f"{subtest}\n{self._exc_info_to_string(err, test)}")))

    def addUnexpectedSuccess(self, test):
        self.cases.append((test, ("failure", "expected to fail, but passed")))


def run_group(start, top, out):
    """In the child process: run the tests under `start`, write their outcomes to `out`."""
    sys.path[0] = str(Path.cwd())
    result = Recorder()
    unittest.TestLoader().discover(start, top_level_dir=top).run(result)
    Path(out).write_text(json.dumps([(test.id(), outcome) for test, outcome in result.cases]))


def outcomes(name, start, top, cwd, work):
    """Run one group in its own process. A group that ends early is one error."""
    out = work / f"{name}.json"
    runner = work / f"run_{name}.py"
    runner.write_text(RUNNER)
    run = subprocess.Popen([sys.executable, str(runner), "--group", str(start), str(top), str(out)], cwd=cwd, start_new_session=True)
    run.wait()
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(run.pid, signal.SIGKILL)
    try:
        return [(test, outcome) for test, outcome in json.loads(out.read_text())]
    except (OSError, ValueError, TypeError):
        return [(f"{name} tests", ("error", f"ended early with exit {run.returncode}"))]


def failures(cases):
    return [test for test, outcome in cases if outcome and outcome[0] != "skipped"]


def passing(cases):
    return {test for test, outcome in cases if outcome is None}


def on_the_original_code(root, work):
    """The result's own tests, run against the source as it was before the change."""
    before = work / "before"
    shutil.copytree(root, before, ignore=shutil.ignore_patterns("__pycache__"))
    for path, text in ORIGINAL_SOURCE.items():
        (before / path).write_text(text)
    return outcomes("before", before / "tests", before, before, work)


def new_tests_case(own, before):
    """The ticket: "Include tests that fail on the code as it is today." """
    problem = None if passing(own) - passing(before) else ("failure", "every passing test also passes before the change")
    return f"{HIDDEN_MODULE}.NewTests.test_new_tests_fail_on_the_original_code", problem


def main(report):
    root = Path.cwd()
    with tempfile.TemporaryDirectory(dir=Path(report).resolve().parent, ignore_cleanup_errors=True) as tmp:
        work = Path(tmp)
        hidden_dir = work / "hidden"
        hidden_dir.mkdir()
        (hidden_dir / f"{HIDDEN_MODULE}.py").write_text(HIDDEN)
        cases = outcomes("hidden", hidden_dir, hidden_dir, root, work)
        before = on_the_original_code(root, work)
        own = outcomes("own", root / "tests", root, root, work)
        cases += own + [new_tests_case(own, before)]

    lines = ['<?xml version="1.0" encoding="utf-8"?>', "<testsuites><testsuite>"]
    for test, outcome in cases:
        name = quoteattr(test)
        if outcome is None:
            lines.append(f"<testcase name={name}/>")
        else:
            kind, text = outcome
            lines.append(f"<testcase name={name}><{kind} message={quoteattr(text[-2000:])}/></testcase>")
    lines.append("</testsuite></testsuites>")
    Path(report).write_text("\n".join(lines) + "\n", encoding="utf-8", errors="replace")

    for test, outcome in cases:
        print("ok   " if outcome is None else outcome[0].ljust(5), ascii(test))
    print(f"{len(cases) - len(failures(cases))} of {len(cases)} passed")
    return 1 if failures(cases) else 0


if __name__ == "__main__":
    if sys.argv[1] == "--group":
        run_group(*sys.argv[2:])
    else:
        sys.exit(main(sys.argv[1]))
