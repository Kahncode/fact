# Planning lands through a PR; classify reads GitHub

**What:** Commit plan no longer pushes a default branch. `land_plan` (workspace) merges the default branch into each work branch and pushes it; `open_plan_pr` (control, stage `plan_pr`) opens or reuses its PR and checks GitHub's list of the PR's files against `planning.direct_paths`; the run waits for its checks with `wait_for_ci` (stage `plan_ci`); `merge_plan_pr` (control, stage `merge_plan`) squash-merges it as `docs: plan <task key>` at the head checked and deletes the work branch. `classify_signals` moved to the control zone and reads each PR's files, and the API snapshot at the head and the merge base, from GitHub. `Standard`'s `ClassifyRules` list the secret-handling and host-run paths as always-review, and the repository setup checklist advises a ruleset when the default branch has none.

**Why:** in the sandbox the agent controls git (a fake `git` on `PATH`, a changed `.git/config`), so any check run there can be made to pass (`docs/spec/14-dogfooding-and-safety.md`, Security strategy, layer 3). A PR also lets the default branch carry a ruleset no installation token bypasses.

**Choices:**
- Every PR of a commit is opened and checked before any is merged, so a refused file in one repository merges nothing anywhere.
- `open_plan_pr` waits (up to 5 reads) for GitHub to show the PR at the head `land_plan` pushed, reads the file list, then reads the head again; a head fact did not push, or a PR with more files than GitHub lists (3,000), refuses the commit rather than judging part of it.
- `land_plan` still skips a work branch whose tree equals the default branch's (`git diff --quiet`): only to spare an empty PR, never as a check; it deletes that branch on the remote, as a retried commit after the spec merged must open nothing.
- A merge GitHub refuses leaves the PR open; committing again reuses it.
- The advice is for a default branch with neither a ruleset nor classic branch protection; one with classic protection only keeps its earlier reading (`unknown`, the App cannot read its reviews).
