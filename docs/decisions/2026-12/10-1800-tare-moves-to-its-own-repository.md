# tare moves to its own repository, and fact runs its Action pinned to a commit

**What:** tare, the codebase metrics collector built in `tare/`, now lives in its own public repository, https://github.com/Kahncode/tare, with its history (`git filter-repo --subdirectory-filter tare`). fact no longer holds `tare/`: CI's `tare` job and its path filter, the `tare/` exclusions of the uv workspace, ruff, black and pre-commit, and `scripts/check.py`'s tare checks are gone. `.github/workflows/tare.yaml` runs `uses: Kahncode/tare@<commit>`, with no checkout of its own (the action checks the measured repository out itself, with its whole history). The decisions about tare written while it lived here (`tare/...` paths) stay as they are; tare's code is in its repository now.

**Why:** tare was built self-contained so any project could adopt it; it imports nothing of fact and nothing of fact imports it. In fact it only cost a CI job, a second black config and exclusions in every tool.

**Choices:** the Action pinned to the full SHA of tare's `main` (948496a, the same tree as fact's last `tare/`) rather than `@main` or a tag that does not exist yet: it runs today, cannot change under fact, and moves to tare's first release tag once tare tags one. The name stays `tare`.
