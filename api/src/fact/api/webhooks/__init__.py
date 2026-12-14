"""
GitHub's webhook deliveries, once hosted (`19-cloud.md`, Webhooks): they wake things up, and GitHub stays the state.

`POST /api/v1/github/webhook` (`fact.api.routers.github_webhook`) verifies a delivery's signature, stores its id so a
duplicate does nothing, and hands it here after the response: `issues` refreshes the task mirror from GitHub for the
issues an issue event names and fills their projects' pools (`start_next`); `wake` sends a `github_event` signal to the
open runs waiting on the PR or issue a review, comment or check suite event is about, whose wait then reads GitHub at
once; `access` reads again from GitHub the project roles a `member`, `membership`, `team` or `team_add` event names,
deleting at once the rows a removal names; `pushes` records the head of a `push` to a project's home default branch or
to its repository base's ref, which the worker's config round compares instead of asking GitHub; `branch_checks` reads a
repository's default branch checks again on a `check_suite` or `check_run` completed, a `status` or a `push` there,
and keeps the Inbox of the projects registering it (`default_branch_red`). A lost delivery only delays: the task sync and the runs' fallback polls read the same state later.
"""

from fact.api.webhooks.dispatch import handle

__all__ = ["handle"]
