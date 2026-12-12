# tare moves to its own repository, and fact runs its Action from tare's `main`

**What:** tare, the codebase metrics collector built in `tare/`, now lives in its own public repository, https://github.com/Kahncode/tare, with its history (`git filter-repo --subdirectory-filter tare`). fact no longer holds `tare/`: CI's `tare` job and its path filter, the `tare/` exclusions of the uv workspace, ruff, black and pre-commit, and `scripts/check.py`'s tare checks are gone. `.github/workflows/tare.yaml` runs `uses: Kahncode/tare@main`, with no checkout of its own (the action checks the measured repository out itself, with its whole history). The decisions about tare written while it lived here (`tare/...` paths) stay as they are; tare's code is in its repository now.

**Why:** tare was built self-contained so any project could adopt it; it imports nothing of fact and nothing of fact imports it. In fact it only cost a CI job, a second black config and exclusions in every tool.

**Choices:** the Action follows `@main` rather than a pinned SHA or a tag: tare changes often and both repositories belong to the same owner, so fact tracking the latest tare is wanted, and a tag would need moving by hand after every change. The cost: a broken push to tare's `main` breaks fact's next daily dashboard run until tare is fixed. The name stays `tare`.
