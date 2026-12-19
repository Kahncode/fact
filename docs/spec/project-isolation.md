# Project isolation

Before external users, a project's code never runs in a factory process, and no project can reach another's. This page says where code runs, which credentials it gets, and how a project comes to reach a repository.

The project is the unit of isolation, until organizations exist.

Why: [Project code never runs in the factory](../adr/2026-12-04-project-code-never-runs-in-the-factory.md).

## Why a project's code stays out

A project's workflow code runs in the worker that imports it. Temporal's workflow sandbox enforces determinism, not security, and the project check catches mistakes, not an attacker.

In the control worker, that code would reach the GitHub App key, the service token and every project's runs. A control activity there would mint a token for whatever repository its input names.

On the project's own runner, with access scoped to its namespace and its confirmed repositories, a hostile workflow reaches only what its project already owns.

### Options that were rejected

- **A Temporal server per project.** The API starts, signals, queries and stops runs, reads how versions drain and keeps the schedules. It would need inbound connections to every project's server, or the whole seam turned into a pull model.
- **A separate long-lived worker per project beside its runner.** The self-hosted runner already is that process.
- **Checking every control activity's inputs in the factory.** Running them with the project's own credentials removes the need.
- **Configuration only for outside projects.** They would lose workflows as code.

## Control and runners

There are three places:

| Place | Runs | Holds |
| --- | --- | --- |
| The factory: the API, the control worker, Temporal, the databases | The factory's own code: the API, the scheduler, the task sync, and in the control worker the factory project's workflows, onboarding included, and `fire_schedule` | The GitHub App key, the service token, the signing keys |
| A project's runner, a long-lived process on a machine the project brings | In the project's namespace: its workflow code, its control activities and its workspace activities | Its pool tokens, credentials the API mints per run, the secrets its harnesses reference |
| The run's sandbox | The agent and the repository's code: setup, builds, tests, scripts | The tokens a command receives, for that command alone |

A project's workflow code is loaded from its home repository at a pinned commit and passes the project check first: [workflow versions](workflow-versions.md).

**The control worker does no compute.** It runs the factory's own workflow tasks and light input and output. Everything else runs on a runner: workspaces, git, checks, agent sessions (classification included) and transcripts.

Activities are routed by queue within the run's namespace. In a project's namespace only its runners poll the control queue, and its workspace steps go to `runner-<project>.<pool>`.

Factory secrets never reach a runner. A runner refuses to start while its settings or environment hold the App key or the service token.

Onboarding stays the factory's, in a sandbox that holds no fact secret.

## One namespace per project

Each project has a Temporal namespace of its own, `fact-<project>`, on the factory's one server. A runner's Temporal token names only the namespaces of the projects whose pools it serves, and the factory's for AI edit.

The factory's own namespace keeps the factory project's runs, `fire_schedule` and the schedules. The run a schedule starts is in its project's namespace.

A project's namespace is registered with the project, and removed when the project is deleted or abandoned, which is refused while a run is open. Activating a project and giving its runner a Temporal token register its namespace again when it is missing, so an emptied Temporal gets them back.

A project whose namespace is missing never stops its runner from serving the other projects.

Every call on a run goes to its project's namespace, found from the run's project and stored nowhere.

## A project's control activities use the project's credentials

Each GitHub call a project's run makes uses an installation token the API mints for that run, narrowed to the project's confirmed repositories. The App key never leaves the factory.

Each call to the factory's API uses a run token valid for that run alone.

A workflow that lies in an activity's input therefore reaches only what that token reaches: its own project's repositories and runs.

A cached token belongs to the run that asked for it. A workflow that names another run's id never gets that run's token: it has to ask, and is refused.

A run token stays good for a short while after its run ends, for the end's bookkeeping. A push token is never granted after the end.

Starting, finding and cancelling a GitHub Actions job is asked of the API, which holds the App: [GitHub runners](github-runners.md).

## A repository is confirmed once

Registering a project checks that the person is `admin` on its home repository on GitHub. A project's config then names other repositories, and the App may be installed on repositories other people own.

Each repository a project names is therefore confirmed the first time it appears, at activation or in a later config change. A project admin who is `admin` on that repository on GitHub confirms it in the UI, and fact records who and when.

Registering a project confirms its home.

Until a repository is confirmed, fact mints no token for it, and the project version that names it waits, saying which repository needs whom: [project problems](project-problems.md).

A config change that adds no repository checks nothing, and runs never check.

A run gets write tokens for every repository its project lists, and fact never grants more than GitHub does. A member of one project must not reach a repository by listing it.
