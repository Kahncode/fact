# fact 0.28.0: docs for coding agents

fact is a software factory: it turns a project's tracker issues into reviewed GitHub pull requests, running coding
agents through workflows written in Python. A project tells fact how to work on it in one folder at the root of its
home repository, `.fact/`. These pages are for the coding agent that writes or fixes that folder, in the project's own
repository, with nothing of fact installed.

Everything here is for fact 0.28.0. The prompt that sent you here names the version of the factory the project runs
on: read that version's pages, `https://sofact.dev/docs/agents/0.28.0/`, never another's, as an SDK name or a field may differ between versions.

## What to do

1. Read the layout of `.fact/` and the authoring rules below, then the examples closest to the project.
2. Write or fix the project's `.fact/`. Change nothing outside it.
3. Run the check below until it passes, then open a pull request and say, in plain words, what you chose and why.

## The check

The check reads a `.fact/` the way fact does before it runs anything of it: the config files against their schemas,
the `fact` range against this version, the workflows' imports, stages, prompts and scripts, the hooks and the
schedules. It needs only `uv`, which fetches Python and fact's SDK itself, and runs from the repository's root:

```sh
uvx --python 3.15 --from "fact-sdk @ git+https://github.com/Kahncode/fact@<commit>#subdirectory=sdk" fact-check .fact
```

`<commit>` is the commit of fact the factory runs, which the prompt that sent you here gives; without one, `main`. It
prints one line per problem and exits 1 when there is any, and prints that the folder passes and exits 0 when there is
none. A `.fact/` with `extends: stock` is checked laid over fact's own workflows at that same commit, fetched from
GitHub.

## Pages

- [The `.fact/` layout](https://sofact.dev/docs/agents/0.28.0/layout.md): every file and folder, and which ones a project on fact's stock workflows
  needs.
- [The authoring rules](https://sofact.dev/docs/agents/0.28.0/authoring.md): what fact's check and its workers require of a `.fact/`.
- [The SDK reference](https://sofact.dev/docs/agents/0.28.0/sdk.md): every public name of `fact.sdk`, its signature and docstring, and the schemas of
  `project.yaml` and of a scheduled task.
- [Examples](https://sofact.dev/docs/agents/0.28.0/examples.md): whole `.fact/` folders, each passing the check at this version.
- [Everything in one file](https://sofact.dev/docs/agents/0.28.0/llms-full.txt).
