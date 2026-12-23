# Workflow routing

How a task gets the workflow its run takes, and what happens when that fails.

## Choosing a workflow

A task runs one workflow, chosen at each start by the project's own code. Why: [Workflow routing is a project hook](../adr/2026-12-10-workflow-routing-is-a-project-hook.md).

The workflow's code names each agent step's harness and model, so a `complex` task can run a workflow whose `implement` uses a stronger model or another harness.

The planner gives each task its complexity (`trivial`, `standard` or `complex`). The run stores it and the UI shows it.

Every step records the harness and model it used, so their cost and success can be compared later.

## The `route` hook

`.fact/hooks/route.py` is required, in the project or its base. It holds one pure function:

```python
from fact.sdk import TaskInfo, route
from .workflows.standard import Standard


@route
def route(task: TaskInfo) -> type:
    # if "complexity:complex" in task.labels:
    #     return Strong
    return Standard
```

- **Input** (`TaskInfo`, frozen): the task's key, source, title, body, labels, work type, complexity, priority, state and parent, and what started the run: the scheduler, a person, planning or a restart. The body is trusted: every start checks the issue's trust first, except a planning session's, which never routes.
- **Output**: one workflow class of the same version. There is no "don't run": whether a task is ready is the scheduler's to say.
- **When**: at every start, so a label changed between two runs moves the next one. A task restarted by fact routes again too.
- **Never routed**: scheduled tasks, planning and the [built-in workflows](project-config.md#built-in-workflows), which name their workflow.

fact's stock hook sends every task to `standard`, and a project replaces it with a file of its own.

The [check](workflow-versions.md) wants exactly one `@route` function that imports only `fact.sdk` and the project's own modules. It calls it over sample tasks (every work type and complexity, no labels, an idea, a child) and refuses a version that does not return one of its workflows for each.

## Project hooks

A project hook is project code the factory calls outside a run: a typed decorator of `fact.sdk` over a pure function in `.fact/hooks/<hook>.py`. `route` is the first.

- The project's own worker runs it, through Temporal, and the API waits at most 10 s for its answer. The worker already polls, so a call usually takes tens of milliseconds, and seconds on a busy runner.
- It runs on the project's current config version, and the run it routed starts pinned to that version, so routing and running read the same `.fact/`.
- Hooks are pure, and Temporal's workflow sandbox holds them to it. A hook that needs I/O would run as an activity on the same runner, once one needs it.

## When routing fails

Routing fails when the hook raises or returns something that is not a workflow of its version. There is no fallback workflow, because a silent default would hide a bug in the project's code.

A hook that a worker took and did not answer in time is not a failure of the project's: the start is put off. A scheduled start leaves the task in the queue and tries it again on the scheduler's next pass, nothing held; a person's start says the runner was too slow to answer and to try again. Why: the [check](workflow-versions.md) already called the hook over sample tasks and got a workflow for each, and a hook is pure, so a late answer is the runner's load, not the code. Holding the task sends a person to fix code that works.

- **At a scheduled start**: no run is made. The task is held with `routing failed: <error>`, once per error message, and the scheduler takes its next candidate. A new config version made current releases these holds by itself.
- **When a person starts the task**: the form shows the error, and nothing is held.
- **With nothing running the project**: it is never the project's error, so nothing is held for a person. Either no runner is connected, or one is and does not run the project yet. A scheduled start waits for a runner that does, and a person is told which runner is not ready and why.

Why: a connected runner may still be loading the project, or have failed to. Blaming the hook then sends people to fix code that works.
