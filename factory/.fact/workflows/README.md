The factory project's workflows (`*.py`, loaded like any project's, each with its settings in `<name>.yaml`):

- `onboard.py`: a project's onboarding (`docs/spec/12-integrations.md`, Onboarding a project), from a repository in
  any state to the project active. Its sandbox is fact's stock light image (`fact.core.sandboxes`, `LIGHT_SANDBOX`), as every light workspace's; the prompts in `../prompts/` are those of
  its agent sessions (`write`, which fills in the config, and `repair`, the check's fix at `write`'s stage, given
  fact's SDK API snapshot as `$sdk_api`) and of the change set's and the `needs_human` gate's own sessions (`answer`, `resolve_conflicts`,
  `review_reply`). A factory run's sessions read them from the worker's own checkout, never from the workspace.
