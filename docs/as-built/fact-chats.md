# Chats that change `.fact/`

How AI edit starts a chat, how a chat goes on with its open PR, and the commit that only opens one. How a session works is in [Interactive sessions](interactive-sessions.md); a plan with a `.fact/` change is in [Planning](planning.md#a-fact-change).

## AI edit

AI edit is a button, not a workflow. It starts a new chat through New chat's own route, `POST /projects/{project}/planning-sessions`, on the project's chat workflow, with its first message. So do Fix with AI, New experiment and New scorer. A project may have several at once, each with its own session task, work branch and PR, and none reopens another. Like any chat it needs write access, and its change of `.fact/` works as [planning's](planning.md#a-fact-change).

The chat starts although a workflow's settings file in the newest `.fact/` is invalid, so that it can fix it: a chat's start skips the invalid ones, and the run takes the project's current version. `.fact/project.yaml` must read, and a version must run.

The tasks named `edit-<n>` are history: AI edits from when it had a workflow of its own. Nothing creates one. They count as session tasks so that their runs and conversations stay readable and none is ever queued.

### Going on with an open PR

A new session on a chat whose PR is open starts from `fact.api.chat_continuation.continuation`: the conversation, the PR's link and its reviews and comments, read through the App, in an `<untrusted-data>` block, as anyone may write them. The chats of the project's own workflow (`fact.api.chat_reviews`) and those on results (`fact.api.results_chat_context`) both use it. Comments that cannot be read from GitHub are said so in the context and do not fail the start.

## A commit that only opens a PR

A [chat on results](builtin-workflows.md#a-chat-on-results) that changes `.fact/` sets `paths` to `.fact/**`, `check` to `fact-check .fact` (fact's own command at the worker's version, see [built-in workflows](builtin-workflows.md#facts-tools-in-the-sandbox)), and names its commit Open PR. The commit opens a PR instead of landing a plan:

- It checkpoints, pushes the work branch and opens its PR with the agent's title and summary, then ends the run `succeeded` with its change set open. A later session on the same branch replaces the open PR's body, not its title.
- When the checkpoint pushed nothing because of a conflict or a path outside the limit, or GitHub refuses the push or the PR, the commit fails and the session stays open, as a failed Commit plan does.

fact never merges that PR and sends no `prs_ready` for it: the person who asked for it reviews it. The run's end holds nothing either (`LifecycleSteps._end_event` reports no event for a `planning` workflow's open change set). The task stays open until the PR merges (`completed`) or is closed unmerged (`dropped`): at once on GitHub's `pull_request` `closed` webhook, else at the task sync's next pass (`fact.api.sync.pull_requests.record_if_ended`, which both call).

The workspace holds the project's home repository alone, as the registry names it, never as a `.fact/` that may be unreadable says.
