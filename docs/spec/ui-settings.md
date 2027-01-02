# Project settings and Admin

A project's Settings tab: its configuration read from git, its runners, and the Danger zone. Also a person's API tokens,
and the Admin pages, for whoever operates the factory.

## Project settings

A project's configuration is code in git, in its `.fact/` folder ([project-config.md](project-config.md)). Settings
holds what an admin operates here, such as runners, and only a short read-only look at the configuration. A line under
the title says that most settings are code, in which repository, and to use AI edit or GitHub to change them.

Only the project's admins see the tab.

### Editing config

Two buttons in the header lead to a change, and each ends in git:

- **Edit on GitHub** opens the file's edit view.
- **AI edit** has an agent make the change and open a PR ([ui-chats.md](ui-chats.md)). It runs [in fact or with your
  agent](ui-chats.md#in-fact-or-with-your-agent), only with your agent while `.fact/project.yaml` does not read or no
  runner of the project is connected.

Why no edit button per section: they all led to the same file, and repeated on every section they hid the two that
matter.

fact never writes the default branch from here.

### Sections

| Section | Shows |
| --- | --- |
| Runners | The pools and their runners |
| Repositories | One row per repository: its role, whether tasks come from it, and what it needs |
| Daily budget | What was spent today of the budget on sessions billed per call, and whether it pauses them |
| Workflows | One row per workflow: the project's own or fact's stock one, and its file on GitHub |
| Danger zone | Rare, critical actions |

**A repository's row** says what it needs, and starts open when it needs something:

- **To confirm**, until an admin of the repository confirms it: whom it waits for, and **Confirm**. Confirm is on only
  for a viewer who is `admin` on that repository on GitHub now. For anyone else it is disabled, and the reason shows
  under the words and in its tooltip. Why a repository is confirmed is in [project-isolation.md](project-isolation.md).
- **Suggestions**, the setup checks with advice, or that fact could not read. Each has the GitHub page to change it on.
  The checks that passed are one line of names.
- **All set** when every check passed.

The setup checks are advice only and never block anything. The one action fact does itself is **Sync labels**
([github.md](github.md)).

For a repository the App is not installed on, the GitHub App access check links to the App's install page, carrying the
page it is shown on, so the person comes back there once it is installed ([ui.md](ui.md)). Every other result of that
check links to the repository's installation page, where new permissions are accepted; GitHub sends no way back from it.

**Workflows** does not list prompts, retries or merge settings: they are read in the workflow's file. Workflows have no
tab of their own: how they perform is on [Insights](ui-insights.md).

Experiments are on the [Improve tab](experiments.md#the-improve-tab), not here.

## Runners

The Runners section has one card per pool the project declares. Only the project's admins see it; a public view never
does. What a pool and a runner are is in [runner-pools.md](runner-pools.md).

**A card's top** says the pool's priority and cap when they are set, how many slots are free of the total, or that no
runner is connected, and, when the pool is paused, why and who set it, and that runs already going stop at their next
step.

**A line per [paused harness](runner-pools.md#a-usage-limit-pauses-a-harness-not-the-pool)** comes under it, with its
own **Resume**: "Claude Code is paused until 4:01 AM: five-hour window at 91%". There is no action to pause a harness.

**A row per runner** (one connection and its token) shows:

- its machine id, over its free slots and whether other projects share them; a disconnected one, over when it was last
  seen;
- a harness that cannot [sign in](connecting-a-runner.md#the-heartbeat), such as "Codex: missing";
- its state in a word or two: Connected, Loading the project while its first load runs, On hold, Failed to load,
  Stopped, or Disconnected when unseen for 2 minutes. Under the row, the whole reason of a hold (such as "Docker is not
  available on this runner"), a failed load or a stop;
- the runs it holds, each a link;
- **Remove**, a bin icon, which revokes its token; the runner drops the pool at its next call;
- a chevron that opens the rest: its name, how it runs the pool (Docker or Local), how each harness signs in, its fact
  version and when it was last seen.

A connection made but never joined is a row "Waiting to connect", with **Cancel**, a close icon.

Why icons: a quiet action per row leaves Connect a runner as the card's one strong action.

A row of a runner that is not connected is clickable anywhere and opens what connects it:

- **Waiting to connect** opens [Connect a runner](#connect-a-runner) with a new token under the same name, and the
  earlier token is revoked. Why: fact keeps only a token's hash, so the first command cannot be shown again.
- **Disconnected** says how to start the runner again on its machine, since its token still works. **Set it up again**
  opens Connect a runner with a new token in place of the old one, for a machine that was reset or lost it.

A token never expires: one that never joined stays listed until Cancel.

**The card's actions** are **Connect a runner**, and **Pause** or **Resume**. Pause takes a reason and has no timer, as
Pause project has none. Resume clears the pool's pause alone, never a harness's.

A pool with no runner shows an empty state with Connect a runner.

While fact cannot read `.fact/project.yaml` and knows no pool of the project, the section says so, with **Fix**, which
gives a prompt for the person's own agent ([chats](ui-chats.md#in-fact-or-with-your-agent)).

## Connect a runner

One panel, the same in Settings and in onboarding. It takes a person from a bare machine to a connected runner, with
commands to copy in order, each saying which account runs it.

Why: on a server, the install and join lines alone fail, because an account, its access to Docker and a service that
outlives the sign-in all have to exist first, and only an admin can set them up.

1. **Where will it run?** My computer, A Linux server (a cloud VM or a dedicated machine), or A machine already running
   a fact runner. The answer decides the commands that follow.
2. **What the machine needs**:
   - on a computer, per OS (Windows, macOS, Linux): git and uv, with their official installs;
   - on a server, **Prepare the server**: one block of `sudo` commands, the only step with admin rights (below);
   - no such step for a machine that already runs a runner.
3. **The command**: install fact at the factory's version, then `fact runner join` with a new pool token in it. On a
   server it comes after the switch to the runner's account, and installs uv first. A machine that already runs a runner
   gets the join line alone.
4. **Waiting for your runner**: "Waiting for your runner to connect. It takes about a minute once the commands are
   done.", with **Troubleshooting** folded under it for when nothing comes. It turns into "Connected: `<machine id>`"
   live, once the first heartbeat arrives. Under it, while the runner loads the project: "Loading the project on it.
   Building a sandbox image takes a few minutes.", or why the load failed. Its words speak of what the person sees (the
   runner connecting), never of the mechanism (heartbeats).

The terminal asks the rest: Docker or not, slots, harnesses and how each signs in ([what `join`
asks](connecting-a-runner.md#what-join-asks)). The panel says so beside the command, and asks none of it itself.

**On a local factory** (`fact dev`) the panel has two steps, the command and the wait: no question of where it runs,
nothing to install. The command is `uv run fact runner join --dev` with the pool and its token, run from the checkout of
fact on this machine ([connecting a local project](connecting-a-runner.md#connecting-a-local-project)). The API says
whether it is a local factory, the UI never guesses it from the address.

The last step of onboarding shows the same panel. Only a runner set up again, already known to run without a sandbox,
has `--type local` in its command.

**Prepare the server** installs git, git LFS, and Docker when missing, makes an account for the runner without sudo,
gives it a rootless Docker of its own, and keeps its services running from boot. The person names the account, `fact` by
default. The commands are for Debian and Ubuntu.

The person stays signed in as themselves: each command that needs admin rights has its own `sudo`, and nothing asks them
to become root. The runner's account has no password, so they enter it with `sudo -iu <account>`.

Every command of the panel can run again without harm: it skips or repeats what is already done. Why: people retry a
setup that stopped halfway.

On a Docker pool, **Prepare the server** sets up [rootless Docker](connecting-a-runner.md#docker-on-a-linux-server): the
rootless packages and, on Ubuntu 24.04 and later, the AppArmor profile, with `sudo`; then, in the runner's account,
Docker's rootless setup tool before fact's install line.

A person pastes these as root on their own server, so nothing in them may look unexplained:

- the steps open with one plain sentence: two blocks, the first with sudo installs Docker's rootless parts and makes an
  account for the runner, the second, as that account, starts a Docker of its own, which cannot touch anything outside
  the account;
- each group of lines has a one-line comment saying what it does and why, such as `# Lets the account map the user ids a
  container needs`;
- the panel links Docker's own guide, [Rootless mode](https://docs.docker.com/engine/security/rootless/), as where the
  steps come from;
- a block holds only what every machine needs: what only some need, `join` prints on that machine ([Docker on a Linux
  server](connecting-a-runner.md#docker-on-a-linux-server)).

The account's block exports `XDG_RUNTIME_DIR`, with its reason in its comment: `sudo -iu` opens no login session, so
Docker's setup tool would not find the account's runtime folder. Why not another way in: a real session needs
`machinectl`, one more package, or a sign-in to the account over SSH, each one more thing to explain. It never adds the
account to the `docker` group and never touches a system Docker already there. The panel says what still is shared:
everything on the server shares one kernel, memory, CPU and disk, which only a server or virtual machine of its own
isolates.

Docker is the default in the terminal too, and the choice against it says what it exposes. Why: few projects need the
machine's own tools (a game engine, Xcode, a GPU), but those cannot run in a container.

The token is made when the panel opens. The person names it, "Runner 1" by default, and it is shown once, with Copy.
Renaming it changes the name alone, at any time: the token and a command already copied keep working.

The panel never asks for a secret's value: secrets are typed on the machine and stay there.

What happens on the machine is in [connecting-a-runner.md](connecting-a-runner.md).

## Danger zone

Rare, critical settings sit in a red Danger zone at the end of Settings, as on GitHub: pausing the project, making it
public, deleting it.

### Pause project

[Pausing](scheduling.md#pausing-a-project) stops fact starting runs of the project by itself; runs already going
continue, and a person can still start work. Every page of a paused project shows it in the [problem
banner](project-problems.md), where an admin can Resume.

### Make public

A row of every active project. What a public project shows is in [access.md](access.md).

**Make public** opens a dialog that says anyone can then see all of the project, read only, its whole history included,
and names only what stays private: its settings, setup, runners, usage and problems. Why: a list of what becomes public
is never complete, and reads as if the rest were hidden.

It also says:

- agents echo whatever they read or run: environment values, file contents, command output;
- secrets are scrubbed on a best-effort basis, with no guarantee;
- making the project private again stops access, but cannot recall what was already seen or cached elsewhere.

Its button is enabled once the person types the project's name.

The project's repositories must all be public on GitHub. That is checked when the dialog is submitted, and a refusal
shows which one is not.

A public project's row becomes **Make private**, with no name to type.

### Deleting a project

The Danger zone's last row.

With no run open, **Delete project** opens a dialog that says what goes (the project's runs and tasks, its costs, its
notifications) and that nothing on GitHub changes. Its button is enabled once the person types the project's name.

While a run is open the row's action is **Pause project** instead, disabled once paused, with the line "You can only
delete a project when it no longer has active runs."

Why a delete never stops runs itself: it stays one transaction. The person pauses the project and waits.

Deleting is a hard delete. At once, it removes from fact:

- the project and its repositories;
- its runs with their steps, outputs, artifacts and step logs;
- its notifications;
- its mirrored tasks and task sync state;
- its scheduled tasks' schedules;
- its runners: every token of its pools is revoked, so none reaches a project created again under the same name.

Why there is no archived state: before 1.0 there is no history worth a state every reader must filter, and GitHub keeps
the real record. Suspending a project, hidden with its history kept, is in the [backlog](backlog.md).

This is the only action that removes history. Why: [history is never unlinked or
deleted](../adr/2026-12-02-history-is-never-unlinked-or-deleted.md).

GitHub stays as it is: issues, `fact:*` labels, PRs, branches and the App's installation. Adding the repository again
makes a new project with no history, which picks the issues up.

The API then deletes the project's Temporal namespace, with its worker deployment versions. Each runner of the project
stops serving it and removes what it held, its pins and [its pools](connecting-a-runner.md#a-token-is-one-runner)
included, and goes on with its other projects. Nothing drains, as no run is open.

Once deleted, the UI goes Home. The project leaves the switcher and Home's cards, and its pages answer as any unknown
project's do: not found.

Onboarding's Abandon is the same delete, with nothing to delete but the project, and also goes Home.

## API tokens

**API tokens** is in the user menu, for every signed-in person. It opens `/account/api-tokens`, one simple page to make
and revoke [API tokens](access.md#api-tokens).

It lists the person's own tokens: name, rights, when each expires and when it was last used, with **Revoke**. A revoked
token stops working at its next call and leaves the list. An expired one stays, marked Expired, until the person removes
it, so they see why a script stopped.

Revoke asks to confirm, since whatever uses the token stops at once. Removing an expired one does not ask.

**Create token** asks for a name, Read or Read and write, the expiry and, for an admin, the **Admin** checkbox, off by
default. The token is then shown once, with Copy.

## Admin

**Admin** is in the user menu, for factory admins and in a local `fact dev`. It opens `/admin`: pages for operating the
factory, picked in a left sidebar.

**Invite beta-tester** (`/admin/invite`), listed only where the factory can send
[invitations](access.md#sign-in-is-github-by-invitation), is the invitation's form on the page itself: one email address
and **Send invitation**. No dialog: it is a page of its own, like the others.

**Danger zone** (`/admin/danger-zone`), framed as a project's, says whether the factory is halted, by whom, since when
and why, with:

- **Halt** or **Release**, each with a required reason;
- **Stop all open runs**, with a reason; its answer says how many runs were asked to stop.

They open a reason form as Stop does, with no confirmation dialog, since nothing is deleted.

While the factory is halted, every signed-in page shows one banner saying so, with Release on it for a factory admin.
What halting does is in [operations.md](operations.md).

Versions and the scheduler join later ([backlog](backlog.md)).
