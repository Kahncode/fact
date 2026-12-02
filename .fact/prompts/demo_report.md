Find dead code in the `sdk/` package (`sdk/src/fact/sdk/`): functions, classes, constants, exports in `__all__` and modules that nothing outside their own definition uses (check `api/`, `worker/`, `cli/`, `core/`, `.fact/`, the tests and `sdk/api-snapshot.json`).

Split the work in two, one subagent per half of the package (by module), run in parallel. For each candidate, give the evidence: what you searched for and where you found no use. Drop a candidate you cannot show unused (a public name that projects import counts as used). A name only a test uses is not dead when the test guards a documented rule.

File each worthwhile finding as one task, priority `low`, with the evidence in its body and, as acceptance criteria, that the code is removed and the checks pass.
