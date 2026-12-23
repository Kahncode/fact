# The check

The check reads a `.fact/` the way fact does before it runs anything of it: the config files against their schemas,
the `fact` range against this version, the workflows' imports, stages, prompts and scripts, the hooks and the
schedules. It needs only `uv`, which fetches Python and fact's SDK itself. Run it from the repository's root:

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
