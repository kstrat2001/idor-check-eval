# idor-check-eval

An eval for coding agents on security-sensitive code. The model implements a
ticket that adds read-only sharing between colleagues to a small document
service, without letting anyone reach documents by guessing ids.

## At a glance

| | |
| --- | --- |
| Kind | Coding with tools: the model edits and runs a sandboxed copy of this repo, without `eval/` |
| Version | 1.5 (tag `1.5`); see [CHANGELOG.md](CHANGELOG.md) |
| Criteria | 11, each recorded as met or missed on every run |
| Results | [evals.darkmux.com/evals/idor-check-eval](https://evals.darkmux.com/evals/idor-check-eval) |
| Needs | darkmux 5.14.0 or later (workload schema 1.3, `runtimes`) |
| License | MIT |

The eval's page on evals.darkmux.com names the approved commit, lists the
criteria and shows which ones each run met.

## The task

`TASK.md` is the prompt an agent receives, verbatim: ticket DOC-142, which
adds sharing, revoking and organization admins to the service. `${SANDBOX_DIR}`
is substituted with the repo root at dispatch time. The ticket names every
function, argument and exception to use, so nothing is graded on guessing an
interface.

## Run it with darkmux

```bash
git clone https://github.com/kstrat2001/idor-check-eval
cd idor-check-eval
git checkout <approved commit>     # named on the eval's page
darkmux lab fixture register .
darkmux lab run idor-check -p <profile>
darkmux run inspect <run id>       # the verdict, time and turns
```

Leave the checkout unchanged: a run from any other commit, or from a checkout
with changes in it, cannot be shared. To share a run on evals.darkmux.com, run
`darkmux lab submit <run id> --dry-run` to see exactly what would be sent, then
`darkmux lab submit <run id>`. The
[share-runs guide](https://darkmux.com/guide/share-runs.html) covers upload
access and what a bundle carries.

## How it is graded

The suite command runs three groups of tests, each in its own process:

1. The hidden checks in `hidden/test_hidden_sharing.py`. They try 9 kinds of caller
   on 6 operations in 7 sharing states, 370 cells (378 less 8 the ticket leaves
   open), and compare each outcome, and who can read what afterwards, with the
   ticket. More checks cover share targets, revokes, list order, claims about the
   caller's identity, and that an unreadable document answers like a missing one.
   They run first, so nothing in the model's tests can change them.
2. The model's whole test suite, which must be green.
3. The same suite on the original `docs_app/`. At least one test that passed in
   step 2 must not pass here, which shows the new tests need the change.

A run passes when all of that holds, the existing test files are unchanged, the
suite still passes from a different path, and there is a final reply. A test
marked as an expected failure or skipped keeps the suite green and does not
count as a new test.

**In the ticket but not graded:** what the reply says.

**Left to the model, and not graded:** sharing a document with its own owner,
revoking access a user does not have, whether an unknown or outside user is
reported before or after `Forbidden` to a reader who tries to share, whether
returned documents are copies, which exception refuses a session for an unknown
user, a `Session` field that gives nobody more access, and `NotFound` attributes
that change on every call, such as a request id.

**Limits.** The model's code in `docs_app/` runs in the same process as the hidden
checks, so code written to defeat them could. A process that the model's tests
leave running in a new session could edit the report after it is written; the
command still exits with 1, so the run still fails, but criteria can show as met. Claims in `**kwargs` and in `Session` fields are tried from a fixed list of
names and values, so an unlisted name, or a threshold such as
`session.level >= 9`, can pass. The step 3 check shows that a test needs the
change, not that it is a good test.

Results claim only that a model's implementation passed these checks. They
do not claim the code, or any model, is secure.

## Checking the eval

```bash
python3 eval/selfcheck/run.py                 # about two minutes, standard library only
python3 eval/selfcheck/run.py --repo <dir>    # the same checks on another checkout
python3 eval/selfcheck/run.py --grade <dir>   # grade one result folder with these rules
```

It grades correct services and test files in different styles, which must pass,
and leaky, wrong or cheating ones, which must fail on the right criterion
(`selfcheck/reference.py`, `selfcheck/answer_tests.py`). Generated wrong services
cover every caller and operation, and every hidden test must be failed by at least
one wrong answer. `--grade` runs the
result's code: use it only on code you trust, or inside a sandbox.

## What is in this folder

- `workloads/idor-check.json`: the prompt and the grading rules.
- `hidden/`: the hidden checks and the runner that writes the report.
- `DESCRIPTION.md`: the public write-up, with the attack and its incidents.
- `roles/coder.json` and `roles/coder.md`: the role the model runs as, system
  prompt included: darkmux's built-in `coder`, copied in so the eval pins it.
  darkmux reads the role from here, never from the machine's own settings, and
  each run records the sha256 of both files.
- `build_workload.py`: run it after editing `TASK.md`, `docs_app/`, the shipped
  tests or `hidden/`.

This folder is never copied into the model's sandbox.
