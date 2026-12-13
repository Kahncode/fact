The factory project's workflows (`*.py`, loaded like any project's, each with its settings in `<name>.yaml`):

- `onboard.py`: a project's onboarding (`docs/spec/12-integrations.md`, Onboarding a project), from a repository in
  any state to the project active. Its sandbox is fact's stock light image (`fact.core.sandboxes`, `LIGHT_SANDBOX`), as every light workspace's; the prompts in `../prompts/` are those of
  its agent sessions (`write`, which fills in the config, and `repair`, the check's fix at `write`'s stage, given
  fact's SDK API snapshot as `$sdk_api`) and of the change set's and the `needs_human` gate's own sessions (`answer`, `resolve_conflicts`,
  `review_reply`). A factory run's sessions read them from the worker's own checkout, never from the workspace.
- `edit.py`: AI edit (`docs/spec/16-decisions.md`, AI edit), an interactive session in which a project admin changes a
  project's `.fact/` with an agent, ending with a PR they review and merge on GitHub. Its run works for the subject
  project (its pool, its cost), in a light workspace of its home; its turns may change only `.fact/**`, `fact-check`
  runs after each, and Open PR waits for it to pass. Its prompt is `edit`, given `$sdk_api` and the authoring rules.
- `analyze.py`: an experiment's analysis (`docs/spec/21-experiments-and-benchmarks.md`, Experiments), started by
  Analyze or the experiment's `analyze` cron on its analysis task (`fact:_factory/analyze-<project>.<experiment>`).
  Its run works for the subject project (its pool, its cost), in a light workspace of its home; one read-only agent
  session on `../prompts/analyze.md` reads the experiment's exposed runs per arm and sampled transcripts and answers
  the report (`ExperimentReport`: `continue`, `ship` or `stop`, and how sure), recorded as the run's `report` output.
