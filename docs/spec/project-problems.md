# Project problems

What stops a project from running, or weakens it, how fact shows it, and how a refused project version or a problem of
the factory itself is reported.

## Project problems

A problem of a whole project is one of a short list of cases, all shown the same way:

- **In the project, a [banner](#the-banner)** on every page but its setup's. The project's Inbox never lists a problem
  or counts it.
- **On Home, one row per project**, for the problems a person must fix (the table's last column): the most severe one,
  and how many more the project has. It opens the project, whose banner holds the action. It is in Needs you and in
  [Home's Inbox](ui-home.md#homes-inbox).
- **On a [device](notifications.md#on-a-device)**, what has a row on Home.

Only whoever may write the project sees its problems, in all three places. A visitor of a public project and a signed-in
`viewer` see none, and the API refuses them the read. Why: every fix is a member's or an admin's, a red line on every
page says nothing useful to a reader, and a problem's text can name a machine or hold a raw error.

Why not in the project's Inbox: the banner is on every page already, so an item there says the same thing twice, and a
count that a pause raises sends a person to look at what they did themselves. Why a row on Home: no banner of a project
shows there, so nothing else would say that another project is stuck.

Why no pause on Home: a pause, by a person, a usage reserve or the daily budget, is what somebody asked for, and there
is nothing to fix.

All of it is read from state and gone as soon as its cause is. One computation decides a problem's severity for every
place that shows it. Errors come first, then warnings, then info; within a severity, the order below.

| # | Case | Severity | Admin's action | Row on Home |
| --- | --- | --- | --- | --- |
| 1 | **Config refused** | Error while no version of the project runs, else warning: "runs use the previous version" | **Fix**; the line links the file | Yes |
| 2 | **Held by a factory problem** | Error | None: the factory's admins see it on Home | No: the factory's own item is there |
| 3 | **Repository to confirm** | Error while no version runs, else warning | **Confirm**, for an admin who is `admin` on it on GitHub | Yes |
| 4 | **No runner connected** to its pool | Error | **Connect a runner**: Settings, scrolled to Runners (`settings#runners`) | Yes |
| 5 | **A runner's problem** | Error while no runner of the pool can take work, else warning: "other runners carry on" | **Open Runners** | While an error |
| 6 | **Runner pool stopped by fact**: its machine is not set up, or a workflow's code raised an error | Error | **Resume**; for a code error, **Fix** before it, and the line links the file | Yes |
| 7 | **Deprecated uses in `.fact/`** | Warning | **Fix** | No |
| 8 | **Work waits for usage**, until a reset | Warning | **Open Runners** | No |
| 9 | **Work waits for the daily budget**, until 00:00 UTC | Warning | **Lift for today** | No |
| 10 | **Project paused** | Info | **Resume** | No |
| 11 | **Runner pool paused by a person** | Info | **Resume** | No |
| 12 | **A pool's machines sign in differently**: one lacks a harness another has | Warning | **Open Runners** | Yes |
| 13 | **Default branch red** | Warning | **Fix**, for whoever may write; the line links the commit and its failed checks | Yes |

What each case covers:

- **Config refused**: a `project` [refusal](#refusals), or fact's own read of `.fact/project.yaml` failing.
- **Held by a factory problem**: the project needs a newer fact, or names a harness or pool type the factory does not
  provide.
- **Repository to confirm**: an `access` refusal for a repository no admin of it has confirmed
  ([project-isolation.md](project-isolation.md)).
- **A runner's problem**: Docker not running, a secret its harnesses need missing, a fact version it cannot install.

- **Work waits for usage**, or for the daily budget: a run asks for a slot, or a ready task would start, and no pool of
  the project can take it because of [paused harnesses](runner-pools.md#a-paused-harness-and-the-run). One problem per
  project for each of the two causes, naming the harnesses and the earliest end. While every run and task can go on with
  another harness or pool, or nothing waits, there is none: Settings alone says what is paused. Why: falling back is
  what the workflow asked for, and a banner that shows while work goes on teaches people to ignore it. Why Open Runners:
  several harnesses may be paused, each resumed on its own line there.
- **A pool's machines sign in differently**: the pool counts as having only what all its machines have ([runner
  pools](runner-pools.md#a-run-goes-to-a-pool-that-has-its-harnesses)). The line names the machine, the harness it lacks
  and `fact runner configure`. One problem per pool. A subscription on one machine and an API key on another is no
  difference.

Not project problems: a failed run or a held task, which are the task's, and a factory problem that holds no project.

A task held by a project-wide cause says so in its detail, which points at the banner.

Each problem belongs to its project and its cause, and to the pool or machine when there is one, so a cause that lasts
is one problem, not one per check.

### The banner

The banner is **one line**, closed by default: the most severe problem, its action at the right, then "+2 more" when
there are others. Pressing that opens the others under it, each a line of its own with its action at the right. It is
closed again on the next page load.

- The line says what is wrong first, then the error as it was sent. The file, the commit and the checks it names are
  links.
- A line that does not fit is cut with an ellipsis, at every width. Pressing the line shows all of it in place, and
  pressing it again cuts it back.
- On a phone a line shows its first action alone; the second one shows with the whole line.
- An action is for an admin, except Plan. A member reads the same lines.

Why no dialog and no details page: the error is one press away where it is read, and the banner takes no room from the
page until somebody asks.

Every banner of fact follows the one-line rule: the kill switch, an upgrade, a new version, read only, the public view
([components](../design/components-product.md#page-banners)).

### An unreadable config

fact reads `.fact/project.yaml` itself, so a file that does not parse or validate, or is missing, is reported even when
no worker ever loaded the project. The banner carries the whole error.

- It goes once the file reads again.
- When a worker refuses the project for it, the refusal says it instead: one problem, never two.
- A read that fails for another reason, such as GitHub being unreachable or a rate limit, neither raises nor clears it.

### Default branch red

A registered repository's default branch is red when its newest commit has a failed check or status. There is one
problem per repository: "`main` is red in `<owner/repo>`", then each failed check and the commit, with their links.

It starts nothing and files nothing. Why: an issue filed per failed job would stay open once the branch is green.

- A check counts as failed when it concluded in failure, timed out, needs an action or failed to start; a status, when
  it is a failure or an error.
- While the newest commit's checks still run, the last answer stands: red stays red, green stays green. A failed read
  changes nothing either.
- A commit with no check at all is green, once it is a couple of minutes old; a fresh push lists none yet.
- It follows the failed checks from one red commit to the next, goes once the branch is green, and comes back when it
  turns red again.

fact keeps a record of each repository's default branch, updated on GitHub's webhooks for checks, statuses and pushes.
Each of the foreman's passes also reads the branches whose record is out of date, so a lost webhook, or a factory
without webhooks, settles within minutes. Showing the problem never calls GitHub.

**Fix**, for whoever may write, opens a new chat with the failed checks as its first message, [sent with the
click](planning-sessions.md#starting). The chat finds the cause and plans the fix as a task, since a chat never changes
the code itself.

## Workflow code errors

The check imports a project's workflows without running them, so a call that no longer matches `fact.sdk` (an argument
removed or renamed) is only found when a run reaches it. Temporal would retry such an error for ever, leaving the run
running with nobody told.

An error a workflow's code raises is a configuration error of the project, handled as a [runner configuration
error](runner-pools.md#a-runner-configuration-error-pauses-its-pool) is: it pauses the run's pool with no end, only a
person resumes it, the run does not count toward the task's failure cap, the task is not held, and the project has one
problem (case 6).

- One difference: the run ends instead of waiting. A run never moves to another version, so it would raise the same
  error again. A new run takes the task once the pool is resumed.
- The problem names the file, the line and the message. **Fix** opens AI edit with them; a chat is not held by a pause.
- Wherever the code is from, the project's `.fact/`, a base or `stock`, it is the project's error. Why: fact's
  maintainer may not be there, and the project's people can act: replace the file in their `.fact/`, or upgrade fact. An
  error in a file of fact's own also goes to fact's [error reports](telemetry.md).
- Temporal's own errors, nondeterminism among them, keep their handling.

## Refusals

A worker that cannot load a project version refuses it and keeps serving every other one. Its notification says whose
problem it is and how to fix it, by the refusal's class.

The worker decides the class from what failed and sends it as data, with the file and line when known. The UI never
guesses it from the error's text, which the banner still holds whole.

| Class | Fixed in | Addressed to |
| --- | --- | --- |
| `project` | The project's repository | The project |
| `access` | GitHub's access to one of the project's repositories | The project |
| `factory` | The factory's settings or version | The factory |
| `machine` | The machine whose worker refused it | The projects of that runner's pools |

Why a class: a message must reach whoever can act on it. A project's people cannot upgrade the factory, and nothing in
their `.fact/` is wrong.

### A `project` refusal

The causes:

- `.fact/` fails `fact.sdk.check`: an import error, a missing prompt or script, invalid step declarations, an invalid
  `project.yaml` or schedule;
- there is no `.fact/` at that commit;
- a workflow names a sandbox that has no folder, or a Dockerfile does not build;
- it names a runner pool that it does not declare;
- the project's `fact` range excludes the factory's version, usually after the factory is upgraded.

A range refusal says what to change: "`<project>` declares fact `~0.2`; this factory runs 0.4.1: move its range in
`.fact/project.yaml` and its workflows to it."

The banner's line says that the newest `.fact/` is refused, the file and line, and the error. It goes once a newer
version of the project becomes current, so merging a fix resolves it; a newer refusal replaces it.

- The file and line are a link: to the file at its line, at the refused commit on GitHub, or the `.fact/` folder when no
  file is known.
- **Fix** opens [AI edit](ui-chats.md) with its first message [sent with the click](planning-sessions.md#starting): the
  whole error, the file and line, the refused commit with its link, the factory's fact version, and what fixed means.
- Fix runs [in fact or with your agent](ui-chats.md#in-fact-or-with-your-agent): the same text becomes the prompt for
  the person's own agent, with the link to fact's [docs for agents](site.md#docs). While AI edit cannot run, the button
  gives that prompt, with no choice to make.

Fixed means that `fact-check` passes, the sandbox builds, and the range includes the factory's version with the
workflows passing the check at it.

An AI edit passes `fact-check` before it opens its PR, and the prompt asks the person's agent to do the same. An AI edit
cannot build a Docker image, having no Docker in its sandbox: the next load on a runner, or the project's own sandbox
CI, checks the build.

### An `access` refusal

GitHub refuses the factory one of the project's repositories, as when the App lost access to it. Its action leads to the
project's Settings, **Repository setup**.

### A `factory` refusal

- The project wants a newer fact than the factory runs: upgrade the factory.
- It names a runner pool type or a harness the factory does not provide. The card gives both fixes: provide it in the
  factory, or name one it has in `.fact/project.yaml`, with a link to that file.
- Two projects share a home.

### A `machine` refusal

Docker missing or stopped, no network to GitHub, a disk or file-system error, or a harness input missing on that
machine. It is tried again at each round and notified only once it lasts ([sandboxes.md](sandboxes.md)).

**A runner still loading the project is no problem.** Its first load, which may build a sandbox image, shows as progress
in Settings and Connect a runner. A load that fails, or workers that stop, show as the runner's problem with the cause
and that it is tried again.

**A runner of a project's pool is the project's problem.** Every member sees it in the project's banner, which names the
machine and the fix on it ("Runner `studio-mac`: Docker is not running. Start it there."), with **Open Runners** for an
admin. It is case 5 above.

## Factory problems

A `factory` refusal belongs to the factory and not to a project. It shows only in Home's Inbox, under **Factory**. fact
runs no machine of its own for projects, so every runner's problem is its project's.

- The title names the setting, never a project: "This factory provides no `github` runner pools".
- The card says that no change in a project fixes it, names who does (whoever runs the factory; its organization's
  admins once there are organizations), and gives the fix in that setting.
- There is one item per place and cause, however many projects it holds.
- It resolves when the worker that sent it next passes the check that failed.

A project that a factory problem holds shows it as case 2 of its own problems.
