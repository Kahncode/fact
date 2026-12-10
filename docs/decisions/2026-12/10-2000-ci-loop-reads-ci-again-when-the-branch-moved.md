# The CI loop reads CI again when a fix's branch moved or it committed nothing

**What:** Two changes to `ChangeSet`'s CI loop (`ChangeSetFlow.until_ci_green`), so the loop goes back to what is true (the branch, then CI) instead of acting on an old CI failure:

- `BaseSyncSteps.catch_up` counts each base merge it makes in `base_merges`. In `AgentSteps.session`'s ask loop, once a person approves, the workspace is prepared before the resume (`Run.workspace()`, which runs `catch_up`). With the new keyword `supersede_on_base_merge` (passed only by the default `ci_fix` slot, `fix_ci_with_agent`, through `Agent.session`), a base merge since the question was asked means the session is not resumed. The count is read before `ask_person`, because an `answer` session's fresh workspace can take the base too. The session returns `superseded(question)`: outcome `passed`, `outputs.superseded`, nothing kept for the PR. The person's note goes to `HumanSteps.steer`, so the next session gets it as an instruction. The loop sees `base_merges` move during the fix: it pushes (the merge), reads CI on the new head, and does not count the fix. A fresh `fix_ci` with the real failure follows if CI is red again.
- A fix that passes and commits nothing goes back to `wait_for_ci` on the same head instead of ending `not_passed`. It counts as a fix used, so a red CI still ends `out_of_attempts` at `max_ci_fixes`.

No prompt is told that the branch moved. `implement` and every other asking session still resume across a catch-up, because a person's answer still applies to their work. Seen on runs `ef8dc6c7…` (PR #833) and `c2d38995…` (PR #876).

**Why:** A `fix_ci` question is about a CI result on one commit. Once the fresh workspace merges the base, that commit is no longer the head. A resumed session can neither push nor test the merge, so it asked again for nothing. Ending the session and going round the loop's existing states (push, wait for CI, fix) needs no special path. An empty fix on a flaky job used to send the run to a person even after a re-run went green. Reading CI again costs one poll.

**Choices:**

- The loop detects the moved branch through the run's `base_merges` counter around the slot, not the slot's return value. `CIFixSlot` returns a `bool`, and changing that would be a breaking SDK change. The counter also covers a project's own `ci_fix` callable. The cost: a fix that passed after a catch-up in its own workspace is not counted either. The loop stays bounded, because each uncounted round needs a fresh workspace (after a long wait) and a base that moved.
- A superseded result is `passed`, not `needs_human`. A caller that does not know the marker then does not route it to a person. `Agent.parse` leaves its answer `None`.
- The new keyword on `Agent.session` is a compatible addition: patch 0.17.2.
