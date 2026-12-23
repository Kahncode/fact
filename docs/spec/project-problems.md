# Project problems

What stops a project from running, or weakens it, how fact shows it, and how a refused project version or a problem of the factory itself is reported.

## Project problems

A problem of a whole project is one of a short list of cases, all shown the same way, in two places and nowhere else:

- **A banner** on every page of the project but its setup's, for every member. It shows the most severe problem that applies, styled by its severity, with its action for admins only.
- **An item in the project's Inbox** for each problem, resolved by the same state. The Inbox lists them all.

Why one mechanism: these things are configured once and go wrong rarely, so one way of showing them beats several, and the Inbox already lists what needs a person.

Both are read from state and gone as soon as their cause is. The banner takes errors first, then warnings, then info; within a severity, the order below.

| # | Case | Severity | Admin's action |
| --- | --- | --- | --- |
| 1 | **Config refused** | Error while no version of the project runs, else warning: "runs use the previous version" | **Fix with AI**, **Open `<file>`** |
| 2 | **Project code error**, until a person resumes it | Error | **Fix with AI**, **Open `<file>`**, **Resume** |
| 3 | **Held by a factory problem** | Error | None: the factory's admins see it on Home |
| 4 | **Repository to confirm** | Error while no version runs, else warning | **Confirm**, for an admin who is `admin` on it on GitHub |
| 5 | **No runner connected** to its pool | Error | **Connect a runner**: Settings, scrolled to Runners (`settings#runners`) |
| 6 | **A runner's problem** | Error while no runner of the pool can take work, else warning: "other runners carry on" | **Open Runners** |
| 7 | **Deprecated uses in `.fact/`** | Warning | **Fix with AI** |
| 8 | **Runner pool paused by its usage reserve**, until a reset | Warning | **Resume** |
| 9 | **Daily budget reached**, until 00:00 UTC | Warning | **Lift for today** |
| 10 | **Project paused** | Info | **Resume** |
| 11 | **Runner pool paused by a person** | Info | **Resume** |
| 12 | **Default branch red** | Warning | None: it informs |

What each case covers:

- **Config refused**: a `project` [refusal](#refusals), or fact's own read of `.fact/project.yaml` failing.
- **Held by a factory problem**: the project needs a newer fact, or names a harness or pool type the factory does not provide.
- **Repository to confirm**: an `access` refusal for a repository no admin of it has confirmed ([project-isolation.md](project-isolation.md)).
- **A runner's problem**: Docker not running, a secret its harnesses need missing, a fact version it cannot install.

Not project problems: a failed run or a held task, which are the task's, and a factory problem that holds no project.

A task held by a project-wide cause says so in its detail, which points at the banner.

Each Inbox item belongs to its project and its cause, and to the pool or machine when there is one, so a cause that lasts is one item, not one per check.

### An unreadable config

fact reads `.fact/project.yaml` itself, so a file that does not parse or validate, or is missing, is reported even when no worker ever loaded the project. The item carries the whole error.

- It resolves once the file reads again.
- When a worker refuses the project for it, the refusal says it instead: one problem, never two.
- A read that fails for another reason, such as GitHub being unreachable or a rate limit, neither raises nor clears it.

### Default branch red

A registered repository's default branch is red when its newest commit has a failed check or status. There is one item per repository, titled `<owner/repo>: <branch> is red`. It names the commit and lists each failed check with its link.

It starts nothing and files nothing. Why: an issue filed per failed job would stay open once the branch is green.

- A check counts as failed when it concluded in failure, timed out, needs an action or failed to start; a status, when it is a failure or an error.
- While the newest commit's checks still run, the last answer stands: red stays red, green stays green. A failed read changes nothing either.
- A commit with no check at all is green, once it is a couple of minutes old; a fresh push lists none yet.
- The item follows the failed checks from one red commit to the next, resolves once the branch is green, and reopens when it turns red again.

fact keeps a record of each repository's default branch, updated on GitHub's webhooks for checks, statuses and pushes. Each task sync also reads the branches whose record is out of date, so a lost webhook, or a factory without webhooks, settles within minutes. Showing the problem never calls GitHub.

The item's card has **Plan**, for whoever may write: it opens a new chat with the failed checks as its first message, prefilled and editable. Nothing starts before Send.

## Project code errors

The check imports a project's workflows without running them, so a call that no longer matches `fact.sdk` (an argument removed or renamed) is only found when a run reaches it. Temporal would retry such an error for ever, leaving the run running with nobody told.

An exception raised by the project's own workflow code is a `ProjectCodeError`, a project error handled as a [runner configuration error](runner-pools.md#a-runner-configuration-error-pauses-its-pool) is, except that it pauses the project rather than a pool, since every pool runs the same code.

- The project's own code is its `.fact/`, or a base repository's. An exception raised in fact's code, the `stock` base included, is fact's bug and never the project's. Temporal's own errors, nondeterminism among them, keep their handling.
- The run ends, naming the file, the line and the message. It does not count toward the task's failure cap, and the task is not held. It does not wait to go on: a run never moves to another version, so a fixed `.fact/` takes a new run.
- fact pauses the project with no end. Only a person resumes it.
- It is a project problem with one notification to the project's admins. **Fix with AI** opens AI edit with the error, and AI edit runs while the project is paused.

Why the whole project: the failure is in code every task may reach, and a pause is simple and seen. A bug only one task triggers costs one Resume.

## Refusals

A worker that cannot load a project version refuses it and keeps serving every other one. Its notification says whose problem it is and how to fix it, by the refusal's class.

The worker decides the class from what failed and sends it as data, with the file and line when known. The UI never guesses it from the error's text, which the card still shows whole.

| Class | Fixed in | Addressed to |
| --- | --- | --- |
| `project` | The project's repository | The project |
| `access` | GitHub's access to one of the project's repositories | The project |
| `factory` | The factory's settings or version | The factory |
| `machine` | The machine whose worker refused it | The project for its own pool's runner, else the factory |

Why a class: a message must reach whoever can act on it. A project's people cannot fix a factory without Docker, and nothing in their `.fact/` is wrong.

### A `project` refusal

The causes:

- `.fact/` fails `fact.sdk.check`: an import error, a missing prompt or script, invalid step declarations, an invalid `project.yaml` or schedule;
- there is no `.fact/` at that commit;
- a workflow names a sandbox that has no folder, or a Dockerfile does not build;
- it names a runner pool that it does not declare;
- the project's `fact` range excludes the factory's version, usually after the factory is upgraded.

A range refusal says what to change: "`<project>` declares fact `~0.2`; this factory runs 0.4.1: move its range in `.fact/project.yaml` and its workflows to it."

The card reads "Needs you: fix `.fact/` in `<home>`; this ends once a fixed version loads". It resolves once a newer version of the project becomes current, so merging a fix resolves it; a newer refusal replaces it.

- **Open `<file>`** opens the file at its line, at the refused commit on GitHub, or the `.fact/` folder when no file is known.
- **Fix with AI** opens [AI edit](ui-chats.md) with its first message prefilled and editable: the whole error, the file and line, the refused commit with its link, the factory's fact version, and what fixed means.
- Fix with AI runs [in fact or with your agent](ui-chats.md#in-fact-or-with-your-agent): the same text becomes the prompt for the person's own agent, with the link to fact's [docs for agents](site.md#docs). While AI edit cannot run, only With your agent is offered.

Fixed means that `fact-check` passes, the sandbox builds, and the range includes the factory's version with the workflows passing the check at it.

An AI edit passes `fact-check` before it opens its PR, and the prompt asks the person's agent to do the same. An AI edit cannot build a Docker image, having no Docker in its sandbox: the next load on a runner, or the project's own sandbox CI, checks the build.

### An `access` refusal

GitHub refuses the factory one of the project's repositories, as when the App lost access to it. Its card leads to the project's Settings, **Repository setup**.

### A `factory` refusal

- The project wants a newer fact than the factory runs: upgrade the factory.
- It names a runner pool type or a harness the factory does not provide. The card gives both fixes: provide it in the factory, or name one it has in `.fact/project.yaml`, with a link to that file.
- Two projects share a home.

### A `machine` refusal

Docker missing or stopped, no network to GitHub, a disk or file-system error, or a harness input missing on that machine. It is tried again at each round and notified only once it lasts ([sandboxes.md](sandboxes.md)).

**A runner of a project's pool is the project's problem.** Its card is in the project's Inbox, seen by every member and titled by the machine ("Runner `studio-mac`: Docker is not running"), with the fix on that machine and, for an admin, **Open Runners**. It is case 5 above.

## Factory problems

A `factory` refusal belongs to the factory and not to a project. It shows only in Home's Inbox, under **Factory**. fact runs no machine of its own for projects, so every runner's problem is its project's.

- The title names the setting, never a project: "This factory provides no `github` runner pools".
- The card says that no change in a project fixes it, names who does (whoever runs the factory; its organization's admins once there are organizations), and gives the fix in that setting.
- There is one item per place and cause, however many projects it holds.
- It resolves when the worker that sent it next passes the check that failed.

A project that a factory problem holds shows it as case 2 of its own problems.
