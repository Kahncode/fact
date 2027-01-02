# fact $version

> fact is a software factory: it turns a project's tasks into reviewed GitHub pull requests, running coding agents
> through workflows written in Python. These pages are for a person's own coding agent working for a project that uses
> fact, in the project's repositories, with nothing of fact installed.

Everything here is for fact $version. A prompt that names one of these pages links the copy of the factory the project
runs on: read that copy, never another's, as an SDK name or a field may differ between versions. Each page is plain
Markdown, and its links are relative to it.

## What fact is

- [fact and its terms](fact.md): what fact does with a task, and the words these pages use

## A project's `.fact/`

- [The folder](project-folder.md): every file and folder, and which ones a project on fact's stock workflows needs
- [The config](config.md): `project.yaml`, scheduled tasks, experiments and prompts: their rules and their schemas
- [Workflows](workflows.md): how a workflow, its settings and the `route` hook are written
- [Sandboxes](sandboxes.md): what fact's stock image holds, and how to build one of the project's own
- [The check](check.md): the command that says whether fact can read the folder, and the Markdown limits check
- [Examples](examples.md): whole `.fact/` folders, each passing the check at this version

## The SDK

- [The SDK reference](sdk.md): every public name of `fact.sdk`, with its signature and docstring

## The API

- [The API and its tokens](api.md): how to call a factory as the person, and its routes

## Planning

- [Specs and tasks](planning.md): how a plan is written so that fact can run it
