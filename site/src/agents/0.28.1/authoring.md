# The authoring rules

What fact's check and its workers require of a project's `.fact/`, at fact 0.28.1. The schemas these rules name
(`project_yaml`, `schedule_yaml`) and the SDK snapshot are in [the SDK reference](https://sofact.dev/docs/agents/0.28.1/sdk.md).

- **A project extending a base** (`extends` in `.fact/project.yaml`: `extends: stock` is fact's own workflows) holds only its own files. The base gives its `workflows/`, `hooks/`, `prompts/` and `templates/`, which are not in this repository; fact and its check lay the project's `.fact/` over them. A file of the project's at a base file's path (such as `.fact/prompts/implement.md`) replaces the base's file whole: nothing is merged or appended, and the copy no longer follows the base's updates, so never copy a base file into the project unless the project needs it to differ. `project.yaml`, `repo.yaml`, `schedules/` and `sandboxes/` are always the project's own.
- **The sandbox.** The project's runs run in a container. When no workflow names a `sandbox` and `.fact/project.yaml` has no `default_sandbox`, it is fact's stock image: Ubuntu 24.04 with `git`, `git-lfs` and a compiler toolchain (`build-essential`), Python 3.15 and uv, Node 22 with npm, and the CLIs of Claude Code, Codex and Pi, run as the user `fact` (uid 1000) in `/workspace`. It is enough for most repositories, and then nothing is added. Only when a command of `.fact/repo.yaml` needs something it lacks (a database, a browser, another language such as Go, Rust or Java, a system library, pnpm or Yarn), add a sandbox of the project's own built on the stock image, `.fact/sandboxes/<name>/Dockerfile`, and name it with `default_sandbox: <name>` in `.fact/project.yaml`. Keep its first two lines, which fact fills with its stock image; install as root and end as `fact`:

  ```dockerfile
  ARG FACT_STOCK_IMAGE
  FROM ${FACT_STOCK_IMAGE}
  USER root
  RUN apt-get update \
      && apt-get install --yes --no-install-recommends postgresql \
      && rm -rf /var/lib/apt/lists/*
  USER fact
  ```

  pnpm and Yarn come with Node: `RUN corepack enable` as root is all they need. The check fails on a sandbox named without its folder and `Dockerfile`.
- A workflow is `.fact/workflows/<name>.py`, its settings beside it in `.fact/workflows/<name>.yaml` (`stages`: per stage id its `prompt` and `max_fixes`; nothing else); which workflow a task's run takes is the `route` hook's code, `.fact/hooks/route.py` (one `@route` function, `def route(task: TaskInfo) -> type[Workflow]`, importing the workflows relatively, `from ..workflows.standard import Standard`), never a setting; an agent step's harness and model are set in the code (`fact.sdk.claude_code`, `fact.sdk.harness`), never in the YAML. Files starting with `_` are not loaded.
- **Experiments** are the project's own: declared under `experiments` in its `.fact/project.yaml` (variants with probabilities, a prose `description`, the `scorers` of its exposed runs, an optional `analyze` cron) and branched on in its own files with `await self.experiment("<name>")`, which returns the variant or None for the default. A base's files may call it too: in a project that does not declare that experiment it returns None and records nothing, and one that declares it (with its own probabilities) takes part without copying the file. To experiment on a base's workflow in a way the base does not offer, override that file in the project's `.fact/`. A variant's probability may be 0: no run is assigned it, and a person can still force it. Shipping an experiment keeps the variant's branch as the only path and removes the declaration; stopping it removes the branch and the declaration, and an override that no longer differs from the base's file.
- A workflow imports only `fact.sdk`, and of it only the names its `__all__` lists (the `sdk` section of the SDK snapshot): never `temporalio`, `fact.core` or a `fact.sdk.<module>`, never `from fact.sdk.types import ...`. Its own modules it may import relatively. It never calls `execute_activity`, `start_activity` or their local variants: steps run activities, workflows never do.
- A workflow subclasses `Workflow` and is decorated with `@workflow("<name>")`. It writes only `async def steps(self)` (returning `RunResult | None`), never `@workflow.run`, and needs no `__init__`.
- Stages are declared once, as class attributes: `Stage(label, executor)` or a step type (`Agent`, `Checks`, `Script`, `ChangeSet`, `Interactive`, ...); a stage's id is its attribute name. There is no `@stages` decorator. A step is called as `await self.<stage>(...)`.
- Workflow code is deterministic: no file, network or clock access, no randomness or threads in it. Every side effect is a step.
- Every prompt a workflow names exists as `.fact/prompts/<name>.md` (in the project or its base): an `Agent`'s `prompt` (else its stage id), a `Checks` fix prompt when its fix is an agent, a stage's `prompt` in the settings file, and the framework's agent stages the workflow has (`classify`, `resolve_conflicts`, `review_reply`, `answer`). A prompt's answer may add fields in `.fact/prompts/<name>.schema.json` (`{"properties": {...}, "required": [...]}`).
- Every relative path a `Script` step runs in the checkout exists.
- `.fact/project.yaml` names the project, its `fact` range, its repositories (at least one) and `workflows` (the `default` workflow, when tasks have no other); its schema is `project_yaml` in the SDK snapshot.
- A scheduled task, `.fact/schedules/<name>.yaml`, has a 5-field cron, exactly one of `prompt` and `body`, and names a workflow that exists, with `prompt` an existing prompt; its schema is `schedule_yaml` in the SDK snapshot.
