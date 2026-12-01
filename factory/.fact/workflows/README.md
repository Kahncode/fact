The factory project's workflows (`*.py`, loaded like any project's, each with its settings in `<name>.yaml`):

- `onboard.py`: a project's onboarding (`docs/spec/12-integrations.md`, Onboarding a project), from a repository in
  any state to the project active. Its sandbox is `../sandboxes/onboard/`; the prompts in `../prompts/` are those of
  the change set's and the `needs_human` gate's own sessions (`answer`, `resolve_conflicts`, `review_reply`).
