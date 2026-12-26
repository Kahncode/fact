# fact and its terms

fact is a software factory. A project connects its GitHub repositories to it and keeps writing its tasks where it
does already, such as GitHub issues. fact picks the ready ones, runs each through a workflow, and opens pull requests
that people review on GitHub.

## What happens to a task

1. A person, or a planning session, writes the task and marks it ready (the label `fact:ready` on GitHub).
2. fact starts a *run* of it once everything it depends on is done and a runner has a free slot. The project's
   `route` hook picks the workflow.
3. The workflow works in fresh clones of the project's repositories: an agent implements the task, the project's own
   lint and test commands check it, another agent reviews it. The steps are the workflow's code, so a project's own
   may differ.
4. fact opens the pull requests, follows their CI, and fixes what fails or what a reviewer asks for.
5. The pull requests merge, by fact or by a person as the project decides, and the task closes.

When something needs a person, the run waits and the question reaches the project's Inbox.

fact runs nothing of a project on its own machines. Every run is on a *runner* the project connects.

## Terms

- **Factory**: one running fact, with its UI and its API at one address. `app.sofact.dev` is the hosted one; a person
  can also run one on their own machine.
- **Project**: one product fact works on, with its repositories, workflows and config.
- **Home repository**: the repository that holds the project's `.fact/` folder.
- **Project config**: what the project decides about how its tasks run, in `.fact/`.
- **Stock**: fact's own `.fact/`, which a project builds on with `extends: stock`.
- **Task**: a unit of work fact may run: an issue of the project's tracker, or an internal task such as a scheduled
  one.
- **Task key**: a task's name: `gh:<owner>/<repo>#<n>` for a GitHub issue, `fact:<project>/<name>` for an internal
  task.
- **Idea**: a task not planned yet. fact never runs it until it is planned or marked ready.
- **Human task**: a task only a person can do. fact never runs it.
- **Workflow**: the code a run follows, a Python class made of steps.
- **Stage**: a named place in a workflow, such as `implement`.
- **Step**: one execution of a stage in a run.
- **Hook**: project code fact calls outside a run to ask a decision. `route` picks a task's workflow.
- **Run**: one execution of a workflow for one task. A task has at most one open run.
- **Outcome**: how a step or a run ended.
- **Change set**: the pull requests of a run, one for each repository it changed.
- **Gate**: a question a run waits on a person to answer.
- **Runner**: the program that runs the project's work on a machine the project connects.
- **Runner pool**: the runners a project's runs may use, under one name in `project.yaml`.
- **Sandbox**: the container a run works in.
- **Harness**: the coding agent program a step runs, such as Claude Code or Codex.
- **Experiment**: variants of a workflow's behavior that the project compares by the scores of its runs.
- **Scorer**: project code that gives a run a score.
- **API token**: the secret a person's program calls the factory's API with, as that person.

A person's role on a project comes from their GitHub permission on its home repository: a *viewer* reads, a *member*
also starts runs and answers gates, an *admin* also changes the project.
