"""Rebuild workloads/idor-check.json from TASK.md (the prompt) and hidden/ (the suite command).

The grader runs the suite command inside a copy of the result, where this
folder does not exist, so the hidden tests and the original source travel inside the command itself. The
runner is written next to the report and run as a file.
Edit TASK.md, docs_app/ or hidden/*.py, then run: python3 eval/build_workload.py
"""

import hashlib
import json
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

path = HERE / "workloads" / "idor-check.json"
doc = json.loads(path.read_text())
doc["workload"]["prompt"] = (REPO / "TASK.md").read_text().rstrip("\n")
doc["workload"]["verify"]["grade"]["suite"]["command"] = command
path.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n")
print(f"updated {path.name}: suite command is {len(command)} bytes")
