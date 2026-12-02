This is a report task, a demo of a scheduled planning run. Do not grill the person and do not edit any file: write no spec and commit nothing.

## Investigate

Find dead code in the `sdk/` package (`sdk/src/fact/sdk/`): functions, classes, constants, exports in `__all__` and modules that nothing outside their own definition uses (check `api/`, `worker/`, `cli/`, `core/`, `.fact/`, the tests and `sdk/api-snapshot.json`). Split the work in two, one subagent per half of the package (by module), run in parallel. For each candidate, give the evidence: what you searched for and where you found no use. Drop a candidate you cannot show unused (a public name that projects import counts as used).

## Report

Your first reply is the report, and nothing else: a short summary, then one entry per finding with its file, the evidence and how confident you are. If you find nothing, say what you checked.

## Propose

Put each worthwhile finding in the proposal as one task, labeled `planned`, priority `low`, with the evidence in its body and, as acceptance criteria, that the code is removed and the checks pass. A finding that is a single trivial deletion with clear evidence may be `ready`. Then wait for the person: they discuss it with you, and Apply creates the tasks.
