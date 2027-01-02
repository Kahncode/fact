- **A project extending a base** (`extends` in `.fact/project.yaml`: `extends: stock` is fact's own workflows) holds
  only its own files. The base gives its `workflows/`, `hooks/`, `prompts/` and `templates/`, which are not in this
  repository; fact and its check lay the project's `.fact/` over them. A file of the project's at a base file's path
  (such as `.fact/prompts/implement.md`) replaces the base's file whole: nothing is merged or appended, and the copy no
  longer follows the base's updates, so never copy a base file into the project unless the project needs it to differ.
  `project.yaml`, `repo.yaml`, `schedules/` and `sandboxes/` are always the project's own.
- `.fact/project.yaml` names the project, its `fact` range, its repositories (at least one) and, when it has chats,
  their workflow (`workflows.chat`); its schema is `project_yaml` in the SDK snapshot.
- A scheduled task, `.fact/schedules/<name>.yaml`, has a 5-field cron, exactly one of `prompt` and `body`, and names a
  workflow that exists, with `prompt` an existing prompt; its schema is `schedule_yaml` in the SDK snapshot.
- **Experiments** are the project's own: declared under `experiments` in its `.fact/project.yaml` (variants with
  probabilities, a prose `description`, the `scorers` of its exposed runs, an optional `analyze` cron) and branched on
  in its own files with `await self.experiment("<name>")`, which returns the variant or None for the default. A base's
  files may call it too: in a project that does not declare that experiment it returns None and records nothing, and one
  that declares it (with its own probabilities) takes part without copying the file. To experiment on a base's workflow
  in a way the base does not offer, override that file in the project's `.fact/`. A variant's probability may be 0: no
  run is assigned it, and a person can still force it. Shipping an experiment keeps the variant's branch as the only
  path and removes the declaration; dropping it removes the branch and the declaration, and an override that no longer
  differs from the base's file.
- Every prompt a workflow names exists as `.fact/prompts/<name>.md` (in the project or its base): an `Agent`'s `prompt`
  (else its stage id), a `Checks` fix prompt when its fix is an agent, a stage's `prompt` in the settings file, and the
  framework's agent stages the workflow has (`classify`, `resolve_conflicts`, `review_reply`, `answer`). A prompt's
  answer may add fields in `.fact/prompts/<name>.schema.json` (`{"properties": {...}, "required": [...]}`).
