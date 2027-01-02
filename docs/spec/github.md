# GitHub

What fact is on GitHub: the App and its permissions, the branches and links it writes, the webhooks that wake it, and
the repository setup it advises. How a change set is opened and merged is in [Change sets](change-sets.md), and reading
issues in [Task tracker](task-tracker.md).

GitHub is where code lands and where people review.

## The App

fact acts as a GitHub App installed on the project's repositories, so its PRs and comments are authored by `fact[bot]`.
The person can then review and approve them.

It is installed on selected repositories only. Installation tokens are short-lived and minted for named repositories, so
one reaches only those. The private key stays with the factory and never in a repository.

| Permission | Level | Why |
| --- | --- | --- |
| Contents | Read and write | Branches, commits and merges |
| Pull requests | Read and write | Change sets and reviews |
| Issues | Read and write | Task write-backs and fact's labels |
| Workflows | Read and write | Agents may change any file, `.github/workflows/` included |
| Checks, Commit statuses | Read | Waiting for CI |
| Actions | Read and write | Failing jobs' logs; re-running the jobs that failed outside a change ([Change sets](change-sets.md), Fixing CI); a [`github` pool](github-runners.md) dispatches its runner workflow |
| Metadata | Read | Mandatory |
| Everything else, organization and account included | None | |

Each token asks only for what its call needs. `actions: write` is asked for the re-run alone, so an App installed with
Actions read-only keeps every other call working: a CI failure outside the change then waits for a person, and the
question says the permission is missing. The setup checklist says so as advice.

OAuth during installation and the device flow are off.

Creating the App step by step is in [Development](../guides/development.md), and for a hosted factory in [Deploy
accounts](../guides/deploy-accounts.md).

### fact is never an admin on a repository

The App has no `Administration` permission and never asks for one. It never changes a repository setting, a ruleset or a
branch protection.

Why: people are sensitive to it, and nothing fact needs is worth it.

The site says it plainly: fact is never an admin on your repository, and the few settings that help are yours to change.

## Branches and pull requests

A run works on the branch `fact/<safe key>` in every repository it touches. fact never pushes to a default branch and
never force-pushes.

A PR's description says the issue, the spec, what changed, the test results, the run's link and the links to the sibling
PRs. The project owns its text. The framework adds only the review section once the change set is classified, and a
footer with the marker, the issue's link and the run's link.

fact posts no comment about cost. A run's time, tokens and cost are on its page.

## Run links go to fact's UI

Every link to a run that fact writes outside itself (the PR footer, issue comments, a follow-up idea's body, a planning
PR's body, a notification's default link) is the run's page: `<ui.url>/projects/<project>/runs/<run id>`.

None links to Temporal's UI, which only factory admins can open.

`ui.url` is the factory setting holding the UI's public origin, and `temporal.ui_url` the address of Temporal's UI.
Neither has a default, since only the environment knows where each one is. The hosted factory sets `temporal.ui_url`
only once it hosts a Temporal UI.

Without `ui.url` no run link is written, and the PR footer says so. Without `temporal.ui_url` the run page shows no Open
in Temporal.

## Webhooks

Webhooks wake things up; GitHub stays the state.

A delivery for a [quiet project](scheduling.md#pausing-a-project) is answered once its signature is checked, and nothing
about it is read from or written to the database. GitHub sends an App's webhooks for every installed repository, so they
cannot be switched off at the source.

A delivery is verified by its HMAC and stored by its delivery id, so a duplicate does nothing. A delivery whose handling
failed is forgotten, so its redelivery is handled. The foreman prunes ids older than 30 days.

- Issue events hydrate the [task mirror](task-mirror.md) and call `start_next`.
- A push that touches `.fact/` re-reads the project's [scheduled tasks](scheduled-tasks.md).
- PR reviews, comments and completed checks signal the waiting run to read GitHub now.

The App subscribes to: Issues, Issue comment, Label, Sub issues, Issue dependencies, Pull request, Pull request review,
Pull request review comment, Pull request review thread, Check run, Check suite, Status, Workflow run and Push.

A run's waits poll at one interval whatever the webhooks: CI every 30 seconds, reviews and answers every 60 seconds, all
with conditional requests. Each wait races its poll against the signal and polls at once when woken, rather than sitting
out its retry backoff.

A webhook therefore only wakes a wait sooner, and a lost delivery delays it by one interval at most. GitHub does not
redeliver a failed delivery by itself; for tasks, the foreman recovers it.

A local factory polls the same way, with nothing to wake it. A smee.io channel can forward deliveries to it.

## Repository setup

Setup is a checklist per repository that fact reads and a person acts on by hand in GitHub. It is advice only.

It shows in the project's Settings, in each repository's row. fact reads it with the App's existing permissions and
writes nothing. Only the project's admins see it.

| Check result | Meaning |
| --- | --- |
| `passed` | Nothing to do |
| `advice` | What to change, with the link to the GitHub settings page |
| `unknown` | The App could not read it. It says so and links the same page |

No check is `failed` and none blocks a run. A run that cannot go on because of a GitHub rule ends `needs_human`, saying
which rule. The checklist only helps a person avoid it.

The checks:

- The App reaches the repository with the permissions fact needs. Actions read-only is `advice`, since fact then cannot
  re-run a job that failed outside the change.
- The project's merge method is allowed on the repository. GitHub's own "Allow auto-merge" does not matter: fact merges
  through the API and never uses it.
- Head branches are deleted on merge.
- fact's labels exist on the task repository. This is the one fix fact makes itself, since the App already writes
  issues: **Sync labels** is an action on the check's row.
- CI on the home repository runs fact's `.fact/` check, read from the workflow files.
- The default branch's rules let `fact[bot]` merge. A required approval or a rule it cannot satisfy is `advice` when
  change sets merge by themselves, since the merge would wait for a person.
- The default branch has a ruleset. None is `advice`. The recommended one requires a PR and the required CI check, with
  only the repository's admins exempt, so no installation token, the sandbox's included, can push the default branch
  ([Security](security.md)).
- Secret scanning with push protection is on. GitHub then refuses a push carrying a known token, a second guard behind
  fact's own check of each push ([Secrets](secrets.md)).
