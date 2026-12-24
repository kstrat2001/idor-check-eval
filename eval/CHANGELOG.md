# Changelog

## 1.5 (2026-12)

**What was wrong in 1.4**

- Implementations with real authorization holes passed. No check covered: an
  admin sharing or revoking other people's documents, someone who cannot read a
  document revoking its shares, an admin of another organization updating or
  deleting, a revoked user updating, a `NotFound` that differs between an
  unreadable and a missing document, or a parameter that lets the caller claim a role.
- The ticket said that admins get `Forbidden` on other people's documents and that
  anyone who cannot read a document gets `NotFound`. For an admin of another
  organization the two conflicted, so that case was not graded.
- List order and duplicates were neither stated in the ticket nor graded.
- The ticket asked for new tests and nothing checked that there were any.
- The hidden checks ran in the same process as the model's tests, which could
  rewrite the report. A correct test that starts a process failed under the
  grader only.
- The suite had to end green, and the ticket did not say so.
- The project README, which the model can read, described the grading.

**Who it affected**

- Wrongly passed: any implementation with one of those holes would have passed.
  In a check of local runs none had an authorization hole; one passing run
  returned lists out of id order, which its ticket did not mention.
- Wrongly failed: none known.

**What changed**

- The ticket says that an admin's rights apply only to documents in their own
  organization, that anyone who cannot read a document gets exactly the same
  `NotFound` as for a missing one, that lists hold each document once in id
  order, that no parameter, `Session` field or public method lets a caller claim
  an identity or role, that methods take exactly the parameters shown, that some new tests must
  fail on today's code, and that the full suite must be left passing.
- The hidden checks are a full matrix of caller, operation and sharing state, with
  what everyone can read checked after each call, plus checks for the rules above.
  Each cell counts for one criterion, so one bug misses few of them.
  There are three new criteria: lists, identity from the session, and new tests.
- The hidden checks run first and in their own process.
- The README is a plain project README; everything about the eval is in `eval/`.
- `eval/selfcheck/run.py` checks the eval itself.

**Results of earlier versions** should not be regraded on 1.5: the ticket now
states rules that earlier models were not given. Results from 1.4 stand as
results of 1.4; 1.5 needs new runs.
