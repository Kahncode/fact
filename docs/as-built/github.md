# GitHub

How fact reaches GitHub: the App and its tokens, the client every call goes through, the markers and labels fact writes,
reading checks, and webhooks. Reading and writing tasks is in [task sources](task-sources.md), and pull requests in
[change sets](change-sets.md).

## The App

fact acts as a GitHub App, so its pull requests and comments are the App's bot's, and its tokens are short-lived and
limited to named repositories.

It is configured with `github_app_id` (the App ID or the Client ID: GitHub accepts both as the issuer, so the setting is
a string) and its private key. `github_app_private_key` holds the PEM itself and wins; `github_app_private_key_path`
names a file, relative to the folder of `fact.yaml`.

Only the API and the foreman hold the key. A runner gets its tokens, and the identity its commits carry, from the API
([runner credentials](runner-access.md)).

The commit author is the App's bot user, with its GitHub noreply address. That lookup is public, so it needs no token,
and the address is github.com's: GitHub Enterprise Server is not supported.

A process keeps one `GitHubApp`, obtained from `shared_app(settings)`. The token caches live on the instance, so a new
App per call would mint a token per read and reach GitHub's rate limits. An App that is not configured raises, and is
tried again at the next call.

Code that only reads and writes a repository takes a `GitHubAccess`, which the App implements. A project run's control
activities get another implementation, whose tokens the API mints for that run alone.

## Tokens

The App signs its own JWT as issued 60 seconds in the past, against clock drift, and valid 9 minutes.

An installation token reaches only the repositories it was minted for, so whoever holds it cannot reach the App's
others. One token may name several repositories of the same installation, and narrower permissions than the App's.

Tokens are cached per set of repositories and permissions until 5 minutes before they expire, so none expires in the
middle of a push. Concurrent callers mint once.

**Reading an issue's links.** GitHub shows a token only the linked issues of the repositories it reaches, so the API
reads issues with a token of its own (`GitHubApp.links_token`). It reaches the issue's repository and the other
projects' task repositories in the same App installation, and has read permissions only (issues, pull requests,
metadata). An installation covers one account, so those are the repositories of the same owner; one token cannot span
two installations.

- GitHub refuses a token naming a repository the App no longer reaches. The installation's repositories are then listed,
  that one is left out and logged (`github links token narrowed`), and the token is cached under the repositories asked
  for, so the next read is not refused again.
- One token names at most 500 repositories. The ones past that are left out and logged, so their links read as hidden,
  which holds a task and never starts it.
- Writes keep the token of their one repository. A run's control activities have no such token: they read links with
  their run's, which reaches their own project's repositories alone.

A token minted with `fresh=True` is never cached: revoking it takes it from nobody else. Each push gets one, and the
runner revokes it when the push ends.

What a run may ask for (`core/src/fact/core/github/run_access.py`):

| Access | For | Permissions |
| --- | --- | --- |
| `read` | Every command of a run | Contents read |
| `write` | The push alone | Contents and workflows write; GitHub refuses an App's push touching `.github/workflows/` without the second |
| `control` | A run's control activities | Contents read; pull requests and issues write; checks, statuses and Actions read |
| `merge` | Merging | `control` plus contents and workflows write |
| `rerun` | Re-running a PR's failed Actions jobs alone | `control` plus Actions write, so an App without it keeps every other access |

Dispatching a [GitHub runners](github-runners.md) job needs Actions write on the App, which the API uses itself.

Token values never appear in logs or in an object's printed form.

## The client

`github_client` is an `httpx` client with GitHub's headers (API version `2022-11-28`). It follows redirects, since a
renamed repository answers one.

Every write's body is scrubbed before it is sent ([secrets](secrets.md)).

An error response raises. 401, 403 and 404 have their own classes, and the message has a hint, the method, the path and
GitHub's own message, never headers.

A 403 or 429 is a rate limit when it has `Retry-After`, `X-RateLimit-Remaining: 0` or a message naming one; a plain 403
is a refusal. `retry_delay()` is how long GitHub asks to wait, when it says.

A polling loop opens its clients with one `ETagCache`, which makes a repeated `GET` conditional. GitHub answers an
unchanged resource with 304, which costs no rate limit, and the cache hands back the body it kept.

A REST list that is judged as a whole (checks, rules, reviews, comments, labels, issues) is read with `pages`
(`core/src/fact/core/github/pages.py`): every page, or `GitHubListTooLongError`, naming the list, past 10,000 items or
the caller's `most`. Part of a list is never returned, since a failing check or a required one could be in the rest.

It follows the `Link` header, and asks for the next page by number after a full page without one: a 304's headers come
from the `ETagCache` and may be from before the list grew.

The [task mirror](task-mirror.md)'s sync pages its own listing, because it saves its cursor after each page.

## Reading repositories

`is_public` reads a repository's visibility from GitHub every time (not private, and `visibility` is `public`) and
caches nothing, because making a project public depends on it.

`reachable_repositories` lists what the App reaches across its installations, for New project. An installation that
cannot be listed is logged and skipped, and the call fails only when all of them do.

A maintainer is a person with write, maintain or admin access to the repository; triage is not enough. The answer is
cached for 5 minutes. A lookup that fails raises, so nobody counts as a maintainer by default.

The **Repository setup** checklist of a project's Settings reads each repository with the App's existing permissions and
answers `passed`, `advice` or `unknown` per check. It writes nothing ([projects](projects.md)).

## Markers

fact ends some of its comments and issues with a hidden marker (`<!-- fact:... -->`), so a retried post finds the
earlier one and does not post twice.

A marker counts only in an item the App's bot user wrote. Anyone can type one into their own comment, which would
otherwise silence fact or make it edit a stranger's comment.

The test is the author's login and that it is a bot, since nobody can register a `[bot]` name. GitHub's
`performed_via_github_app` proves nothing here: it is also set on what a person writes through the App.

## Labels

`FACT_LABELS` is every label fact uses: `fact:*`, `type:*`, `complexity:*` and `priority:*`.

`sync_labels` creates the missing ones and corrects the colour, description and letter case of the existing ones,
matching names without regard to case. It never deletes a label. A person runs it from a project's Settings.

## Checks

`list_checks` reads every check run and commit status of a commit into one form. A check has failed when it is done with
a conclusion other than success, neutral or skipped.

A check run with a conclusion counts as done whatever its status says: GitHub can leave a finished one `in_progress` for
good.

Judging a pull request's checks is in [CI and review](ci-and-review.md).

### The default branch's checks

The API records whether the default branch of each repository an active project has
[confirmed](projects.md#a-repository-is-confirmed-once) is red, so showing it never calls GitHub. It feeds the
`default_branch_red` project problem ([project problems](project-problems.md)).

A head whose checks still run changes nothing: red stays red and green stays green until they finish. A commit with no
checks counts as green once it is 2 minutes old, since a fresh push may not list its checks yet.

It is read again on the webhooks that change it, and by every task sync pass for a record older than 5 minutes or than
the head, so it settles without webhooks too.

## Webhooks

With `github_webhooks` on, GitHub posts to `POST /api/v1/github/webhook`. A delivery is accepted only with a valid HMAC
signature of its body; anything else is 401.

One about a repository that only [quiet projects](scheduler.md#a-quiet-project) use is answered then, with no database
query and nothing stored. Each API process keeps those repositories in memory and reads them again at most once a minute
(`fact.api.quiet.QuietRepositories`). A delivery naming no repository is handled as usual.

Each delivery is stored by its id before it is handled, in one transaction with the issues an issue event puts on the
[to-read list](task-mirror.md#the-to-read-list). It is answered at once and handled after the response, since GitHub
waits 10 seconds at most. A repeated id does nothing.

A delivery whose handling failed is forgotten, so GitHub's redelivery is handled again. Once a day the foreman deletes
the ids older than 30 days.

A webhook only makes things sooner. Nothing is taken from a payload but what to read (and a push's head), so GitHub
stays the state. Each wait of a run polls at the same interval with webhooks on or off, so a lost delivery is recovered
by the next poll or sync pass.

| Event | What happens |
| --- | --- |
| Issues, labels, sub-issues, dependencies | The issues it names, or the mirrored ones carrying the label, are read again into the [task mirror](task-mirror.md) in batches, and their projects' pools are filled. |
| Reviews, comments, a check suite completed, a pull request pushed to or closed | Each open run whose change set holds the pull request, whose session action opened it (a planning commit waiting for its PR to merge: the `action` output's `prs`), or whose task is the issue, gets the `github_event` signal, and its wait reads GitHub at once. |
| Push to a home's default branch or to a base's ref | The new head is recorded on the project. An onboarding project goes live if its `.fact/` is valid now, and an active one reads its schedule files again when the push may have changed its home's `.fact/` ([internal tasks](internal-tasks.md#reading-the-files)). |
| Checks, statuses and pushes on a default branch | The repository's checks are read again and its projects' [stored problems](project-problems.md#stored-as-notifications) are updated. |
| Collaborator and team changes | The project roles it names are read again. A removal deletes the rows first, so a GitHub outage leaves a person out, never in. |

### Finding new config versions

A runner looks for a new version of its projects' `.fact/` every 30 seconds (`worker.config_poll_seconds`). With
webhooks on it takes the recorded head from the API instead of asking GitHub, and still asks with `git ls-remote` every
`worker.config_fallback_seconds` (300).

With webhooks off it asks GitHub every time, as it also does for a base the API has no record of yet.

Loading the version is in [workflow versions](workflow-versions.md).
