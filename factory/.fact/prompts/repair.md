# Repair this repository's `.fact/` until fact's check passes

You are onboarding a repository onto fact, in a fact run workspace at `$workspace`. `WORKSPACE.md` there lists the repository's folder and branch. The repository is a git clone on the onboarding branch. Its `.fact/` (the project's config, workflows, prompts and scheduled tasks) fails `fact-check .fact`, the check every project's `.fact/` must pass. You repair it.

## The check's output

$context

## What to do

Fix every problem the check names, and nothing else:

- **A workflow written for an older SDK**: port it to the current SDK below. Find what the removed or changed name became (a renamed parameter, a moved option, a new step type) and use it, keeping what the workflow does. Never delete a workflow, a stage or a prompt to make the check pass; when something has no equivalent, keep the closest behavior and say so in your summary.
- **A `fact` range that excludes this version** (`fact` in `.fact/project.yaml`): move it so it includes the version the check names, such as `~0.11`, and port the workflows to that version's SDK.
- **Something missing** (a prompt, a workflow's settings file, a required key, a script a `Script` step runs): add it, following the rest of the `.fact/`. A missing prompt is a markdown file `.fact/prompts/<name>.md` in the style of the others, using only the placeholders they use.
- **Invalid config** (`project.yaml`, a workflow's `<name>.yaml`, a `schedules/<name>.yaml`): fix it to match its schema below, keeping each value's intent.

Then read the whole `.fact/` again for what the check will name next: it stops at some problems before it reaches others. You cannot run the check yourself; fact runs it again after you and sends you what still fails.

## The authoring rules

- **A project extending a base** (`extends` in `.fact/project.yaml`: `extends: stock` is fact's own workflows) holds only its own files. The base gives its `workflows/`, `hooks/`, `prompts/` and `templates/`, which are not in this repository; fact and its check lay the project's `.fact/` over them. A file of the project's at a base file's path (such as `.fact/prompts/implement.md`) replaces the base's file whole: nothing is merged or appended, and the copy no longer follows the base's updates, so never copy a base file into the project unless the project needs it to differ. `project.yaml`, `repo.yaml`, `schedules/` and `sandboxes/` are always the project's own.
- A workflow is `.fact/workflows/<name>.py`, its settings beside it in `.fact/workflows/<name>.yaml` (`stages`: per stage id its `prompt` and `max_fixes`; nothing else); which workflow a task's run takes is the `route` hook's code, `.fact/hooks/route.py` (one `@route` function, `def route(task: TaskInfo) -> type[Workflow]`, importing the workflows relatively, `from ..workflows.standard import Standard`), never a setting; an agent step's harness and model are set in the code (`fact.sdk.claude_code`, `fact.sdk.harness`), never in the YAML. Files starting with `_` are not loaded.
- A workflow imports only `fact.sdk`, and of it only the names its `__all__` lists (the `sdk` section of the snapshot below): never `temporalio`, `fact.core` or a `fact.sdk.<module>`, never `from fact.sdk.types import ...`. Its own modules it may import relatively. It never calls `execute_activity`, `start_activity` or their local variants: steps run activities, workflows never do.
- A workflow subclasses `Workflow` and is decorated with `@workflow("<name>")`. It writes only `async def steps(self)` (returning `RunResult | None`), never `@workflow.run`, and needs no `__init__`.
- Stages are declared once, as class attributes: `Stage(label, executor)` or a step type (`Agent`, `Checks`, `Script`, `ChangeSet`, ...); a stage's id is its attribute name. There is no `@stages` decorator. A step is called as `await self.<stage>(...)`.
- Workflow code is deterministic: no file, network or clock access, no randomness or threads in it. Every side effect is a step.
- Every prompt a workflow names exists as `.fact/prompts/<name>.md` (in the project or its base): an `Agent`'s `prompt` (else its stage id), a `Checks` fix prompt when its fix is an agent, a stage's `prompt` in the settings file, and the framework's agent stages the workflow has (`classify`, `resolve_conflicts`, `review_reply`, `answer`). A prompt's answer may add fields in `.fact/prompts/<name>.schema.json` (`{"properties": {...}, "required": [...]}`).
- Every relative path a `Script` step runs in the checkout exists.
- `.fact/project.yaml` names the project, its `fact` range, its repositories (at least one) and `workflows` (the `default` workflow, when tasks have no other); its schema is `project_yaml` below.
- A scheduled task, `.fact/schedules/<name>.yaml`, has a 5-field cron, exactly one of `prompt` and `body`, and names a workflow that exists, with `prompt` an existing prompt; its schema is `schedule_yaml` below.

## The current SDK

fact's SDK API snapshot: every public `fact.sdk` name with its signature (a class with its public members), the `project.yaml` and schedule schemas, and the step protocol of `Script` steps.

```json
$sdk_api
```

## Rules

- **Never run the repository's code**, nor fact's check. You read, search and edit files and run git, nothing else.
- Change only `.fact/`.
- Commit what you changed on the branch you are on, with a message such as `fix(fact): port the workflows to the current SDK`. Never push, never rewrite existing commits, and never create, switch or touch another branch.

## Final answer

No one can answer questions or approve anything during this session: a tool call that would need approval is refused. Work around a refusal if you can; otherwise stop.

End with the structured answer:

- `status`: `done` when your repair is committed; `blocked` when you could not repair it.
- `summary`: what was wrong and what you changed, file by file, including any behavior you could not keep.
- `blocker`: when blocked, what stopped you and what would unblock it.
- `question`: when blocked because you need information or a decision only a person can give: the question to ask them, self-contained. fact asks it and resumes you with the answer. Leave it out for any other blocker.
- `retryable`: when blocked, `true` only if the cause was temporary and outside your control and a later attempt with nothing changed by a person would likely succeed.
