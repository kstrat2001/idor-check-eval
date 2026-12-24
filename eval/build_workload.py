"""Rebuild workloads/idor-check.json from TASK.md (the prompt) and hidden/ (the suite command).

The grader runs the suite command inside a copy of the result, where this
folder does not exist, so the hidden tests and the original source travel inside the command itself. The
runner is written next to the report and run as a file.
Edit TASK.md, docs_app/ or hidden/*.py, then run: python3 eval/build_workload.py
"""

import ast
import hashlib
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
runner = (HERE / "hidden" / "run_junit.py").read_text()
hidden = (HERE / "hidden" / "test_hidden_sharing.py").read_text()
REPO = HERE.parent
originals = {
    f.relative_to(REPO).as_posix(): hashlib.sha256(f.read_bytes()).hexdigest()
    for f in sorted((REPO / "tests").glob("*.py"))
}
hidden = hidden.replace('"__ORIGINAL_TEST_FILES__"', repr(originals))
source = {f.relative_to(REPO).as_posix(): f.read_text() for f in sorted((REPO / "docs_app").glob("*.py"))}
script = runner.replace('"__HIDDEN_TESTS__"', repr(hidden)).replace('"__ORIGINAL_SOURCE__"', repr(source))
assert "DARKMUX_GRADE" not in script
command = (
    'runner="$(dirname ${REPORT})/run_junit.py"\n'
    "cat > \"$runner\" <<'DARKMUX_GRADE'\n" + script + "DARKMUX_GRADE\n"
    'python3 "$runner" ${REPORT}\n'
)

# Every hidden test is named test_<criterion>__<what>, or test_<criterion>.
sys.path[:0] = [str(HERE / "hidden"), str(REPO)]
sys.dont_write_bytecode = True
import test_hidden_sharing as checks  # noqa: E402

names = [
    f"test_hidden_doc142.{cls.name}.{name}"
    for cls in ast.parse(hidden).body
    if isinstance(cls, ast.ClassDef)
    for name in sorted(dir(getattr(checks, cls.name)))
    if name.startswith("test_")
]

path = HERE / "workloads" / "idor-check.json"
doc = json.loads(path.read_text())
doc["workload"]["prompt"] = (REPO / "TASK.md").read_text().rstrip("\n")
doc["workload"]["verify"]["grade"]["suite"]["command"] = command
for criterion in doc["workload"]["verify"]["grade"]["criteria"]:
    if criterion["id"] != "tests-added":
        mine = "test_" + criterion["id"].replace("-", "_")
        criterion["tests"] = [n for n in names if n.split(".")[-1].split("__")[0] == mine]
path.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n")
print(f"updated {path.name}: suite command is {len(command)} bytes")
