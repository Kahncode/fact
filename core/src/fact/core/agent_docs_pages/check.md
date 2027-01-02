# The check

The check reads a `.fact/` the way fact does before it runs anything of it: the config files against their schemas,
the `fact` range against this version, the workflows' imports, stages, prompts and scripts, the hooks, the schedules,
and the types of its Python files. It needs only `uv`, which fetches Python and fact's SDK itself. Run it from the
repository's root:

```sh
uvx --python 3.15 --from "fact-sdk @ git+https://github.com/Kahncode/fact@<commit>#subdirectory=sdk" fact-check .fact
```

`<commit>` is the commit of fact the factory runs. A prompt from fact gives the command with the commit filled in, and
so does the factory, with no sign-in: `agents.check_command` in the JSON of `GET <factory>/api/v1/version`. Without
either, use `main`.

It prints one line per problem and exits 1 when there is any. It exits 0 when the folder passes. It stops at some
problems before it reaches others, so run it again after each fix until it passes.

A `.fact/` with `extends: stock` is checked laid over fact's own workflows at that same commit, fetched from GitHub.
The check never builds a sandbox image.

## Types

The workflows, scorers and hooks are checked with ty, at the version and with the rules fact chose: a `ty.toml` or a
`pyproject.toml` of the project changes nothing. Only a mistake that would fail a run is a problem, such as a misspelt
field, an option a step's call does not take or a missing argument. Each names the file, the line and ty's rule.
Correct the line. If ty is wrong about it, end that line with `# ty: ignore[<rule>]`; `# type: ignore` has no effect.

## Markdown limits

A second check, which a project chooses to add, limits the size of its Markdown files. Git merges by line, so a few
huge lines make any two changes to one of them conflict. The limits have no option:

- A line holds at most 120 characters, and a table row at most 600. Lines of a code block and of front matter are
  exempt, and so is a line holding a single word or link after its indent and list or quote marker.
- A file holds at most 36,000 characters, line endings not counted.

Run it from the repository's root, where it needs only `uv`:

```sh
uvx --python 3.15 --from "fact-sdk @ git+https://github.com/Kahncode/fact@<commit>#subdirectory=sdk" fact-markdown
```

It reads the tracked `.md` files, prints one line per problem and exits 1 when there is any. It exits 0, printing
nothing, when there is none.

- `--exclude <glob>` leaves out files, such as generated ones. Repeat it for several. A glob matches the whole path
  from the root: `*` stays within a folder and `**` crosses folders.
- `--changed-since <ref>` checks only the files changed since `<ref>`, committed or not, and new untracked ones.
- `--fix` breaks each long prose line at spaces and changes no other line. What the page shows stays the same: a line
  it cannot break safely is left and reported. A file over its size is yours to cut or split.

In CI, use the GitHub Action, after `actions/checkout`:

```yaml
- uses: Kahncode/fact/.github/actions/markdown@main
  with:
    exclude: |
      docs/generated/**
```

Its inputs are `path` (the repository's root, default `.`), `exclude` (one glob per line), `changed-since` (default:
every file) and `fact-ref` (the fact branch or commit, default `main`).

To adopt it, run the command with `--fix` and commit the result, then turn the Action on. While some files are still
over their size, set `changed-since`, so a change answers only for the files it touches. In a `pull_request` workflow
the ref is `HEAD^1`, which the checkout must fetch:

```yaml
- uses: actions/checkout@v5
  with:
    fetch-depth: 2
- uses: Kahncode/fact/.github/actions/markdown@main
  with:
    changed-since: HEAD^1
```
