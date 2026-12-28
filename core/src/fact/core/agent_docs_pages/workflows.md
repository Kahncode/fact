# Workflows

A project on `extends: stock` has fact's workflows already and writes none. Write one only when the project's process
differs in a way its prompts and settings cannot express. [Examples](examples.md) has a whole one, and
[the SDK reference](sdk.md) every name a workflow may import. What the rules call the SDK snapshot is that page.

## The rules

- A workflow is `.fact/workflows/<name>.py`, its settings beside it in `.fact/workflows/<name>.yaml` (`stages`: per stage id its `prompt` and `max_fixes`; nothing else); which workflow a task's run takes is the `route` hook's code, `.fact/hooks/route.py` (one `@route` function, `def route(task: TaskInfo) -> type[Workflow]`, importing the workflows relatively, `from ..workflows.standard import Standard`), never a setting; an agent step's harness and model are set in the code (`fact.sdk.claude_code`, `fact.sdk.harness`), never in the YAML. Files starting with `_` are not loaded.
- A workflow imports only `fact.sdk`, and of it only the names its `__all__` lists (the `sdk` section of the SDK snapshot): never `temporalio`, `fact.core` or a `fact.sdk.<module>`, never `from fact.sdk.types import ...`. Its own modules it may import relatively. It never calls `execute_activity`, `start_activity` or their local variants: steps run activities, workflows never do.
- A workflow subclasses `Workflow` and is decorated with `@workflow("<name>")`. It writes only `async def steps(self)` (returning `RunResult | None`), never `@workflow.run`, and needs no `__init__`.
- Stages are declared once, as class attributes: `Stage(label, executor)` or a step type (`Agent`, `Checks`, `Script`, `ChangeSet`, `Interactive`, ...); a stage's id is its attribute name. There is no `@stages` decorator. Give each a `description`: one sentence, in the present, saying what the step does and, when it does not always run, when it does; `Checks` and `ChangeSet` describe their own stages, which `descriptions={"<stage id>": "..."}` replaces. A step is called as `await self.<stage>(...)`.
- Workflow code is deterministic: no file, network or clock access, no randomness or threads in it. Every side effect is a step.
- Every relative path a `Script` step runs in the checkout exists.
- The check reads the types of every workflow, scorer and hook file with ty: a field or a step option that does not exist, a missing or wrong argument, a wrong return and a value used without ruling out `None` (an `Agent`'s `answer` may be one) refuse the version. Correct the line it names. Only where ty is wrong about it, end the line with `# ty: ignore[<rule>]`, the rule the error names; `# type: ignore` has no effect.
