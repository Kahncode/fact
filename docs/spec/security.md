# Security

Whom fact trusts, what a steered agent can reach, how each input is treated, and the gaps that are known and accepted.
The sandbox itself is in [sandboxes](sandboxes.md), isolation between projects in [project
isolation](project-isolation.md), credentials in [secrets](secrets.md).

## Trust and known gaps

**The maintainers' side is trusted; external input is not.** The trusted side is the maintainers, the code they merged
and the project's config. This holds until 1.0, when it is revisited.

Security work closes every path by which external input reaches an agent or a decision, completely.

A hole that needs a malicious maintainer, or a second step after a sandbox is already compromised, is written down as a
known gap and not engineered around. Complete protection against every injection would cost more complexity than fact
can carry, while external input on a public repository is the real and easy way in.

A gap becomes an issue only when its risk is severe.

### Threat model

Hostile: the agent and everything it runs (tests, lint, hooks, dependency installs), since external content can steer
it.

It must not reach:

- the host's disk: `~/.ssh`, `~/.claude`, other repositories
- the factory's `.env`, its GitHub App key and the pinned checkouts
- Temporal or the database
- the API, except from a [chat](chat-access.md), as the person who writes to it and within what they allowed
- any GitHub credential beyond the short-lived tokens a command receives

Accepted: it can read the harness credential its project's own runner gives it and the repository it works on, and write
bad code to its branch. Classification and review catch that.

The `docker` runner is the boundary.

### Repository code runs in a sandbox

Code that comes from a repository runs only in a run's sandbox, never in a factory process: its build, test and setup
commands, `Script` steps, and a `.fact/` that a check imports before the project is active.

An active project's workflows run on the project's own runner, outside the sandbox. Activating a project trusts its
workflows with what its runner holds, never with the factory's secrets.

Until a maintainer puts it on the home's default branch, a repository's `.fact/` is external, including what the setup's
agent wrote after reading the repository. It is imported only in the sandbox.

### Projects are isolated from the factory and from each other

Hostile here: a project's own workflow code, whoever wrote it.

It must not reach the App key, the service token, another project's runs or repositories, or any secret of the
factory's. How: [project isolation](project-isolation.md).

## Security strategy

An agent does what its text tells it, so security is four layers, each closing what the one before cannot.

1. **Only trusted text speaks to an agent.** Trust is decided by the text's source, never by reading it. Trusted: what a
   member of the project writes (`write`, `maintain` or `admin` on its home), on GitHub or in fact's UI, and what fact
   itself writes. Everything else is untrusted.

2. **A steered agent reaches little.** The sandbox, its tokens and its network bound it.

3. **The default branch changes only through checks the agent cannot fake.** Every change is a PR. Whatever fact checks
   about it is read from GitHub, never from the sandbox, where the agent controls git itself.

4. **Untrusted content is marked, and outsiders' text is screened.** Untrusted text that fact puts into a prompt (CI
   logs, check output) is marked as data. Only outsiders' text is screened by a model. CI logs and what an agent reads
   by itself (web pages, dependency files, tool output) are not: a [known gap](#known-gaps).

Layers 1 and 3 close the easy attack: an outsider rewrites an issue after it was made ready, the agent follows it, and
its PR merges itself.

fact will later read outsiders' text (issues, comments, PRs), which layer 1 keeps out today, screened by a classifier
model. The screen is built with the first feature that reads that text, not for 1.0, since until then it would have
nothing to screen. A classifier can be fooled, and reading that text means accepting the risk: nothing removes it.

A content classifier alone is a guess, so it comes last and never decides what is trusted. Screening every input with a
model is rejected for the same reason.

Agents keep web access. An egress allowlist bounds it rather than turning it off.

The layers keep secrets from reaching an agent. What one prints anyway is scrubbed: [secrets](secrets.md).

### Where each input stands

| Input | Author | Rule |
| --- | --- | --- |
| Issue title and body | Anyone, on a public repository | A run starts only on a trusted issue, below |
| Issue comments, PR reviews and review comments | Anyone | Only maintainers' count. Anyone else's is never shown to a session, so it can neither merge a PR nor steer an agent: [reviews](reviews.md) |
| Gate notes, instructions, planning messages | Members, through the UI | Trusted |
| fact's hidden markers (`<!-- fact:... -->`), which keep a retried post from posting twice | Anyone can type one | Counted only in what fact's own bot wrote |
| CI logs and check output given to fixes | The PR's own workflows, which the agent can edit | Wrapped in the prompt as untrusted data, not instructions |
| Check results that decide "CI is green" | Any GitHub App or status | Only the checks the repository requires count, or GitHub Actions alone where it requires none |
| Repository and dependency files, tool output, web pages | Anyone upstream | Read by the agent itself, so fact neither wraps nor screens them: a known gap |

### A trusted issue

A run starts only when the issue's author, every person who edited its title or body, and whoever applied `fact:ready`
are maintainers or fact's own bot. An issue never marked ready, started with [Run on a
task](experiments.md#run-on-a-task), has nobody who applied the label: its author and everyone who ever edited it are
what counts.

Anything else holds the task with `fact:needs-human` and one comment saying who and why. The Inbox item also says how a
maintainer releases it.

Authorship is read from the issue's timeline and edit history on GitHub. The mirror keeps the outcome so the scheduler
never offers an untrusted issue, and every start reads it again.

A failed permission lookup decides nothing: no start and no hold. Nor does an issue whose timeline does not show the
`fact:ready` event yet, which is read again at the next pass.

CI runs of an outsider's PR are approved by hand on GitHub, and no workflow uses `pull_request_target`.

A maintainer approving an outsider's text, with the text pinned when it is marked ready, is in the
[backlog](backlog.md).

## Guardrails for every project

- Loops have a cap on their iterations, and every activity has a timeout.
- Agents get only the secrets a step needs: the harness's credential and a read token for the run's repositories. The
  write token goes only to fact's own push command.
- Agent permission checks are off only where the runner runs the pool `docker`.
- No token bypasses branch protection, and fact never pushes a default branch. Every change reaches it through a PR fact
  merges, a planning session's commit included.
- The recommended ruleset on the default branch requires a PR and the required CI check, with only the repository's
  admins exempt, so no installation token can push it.
- fact never force-pushes and never rewrites a pushed branch. A task branch is updated by merging the default branch
  into it. A rejected push is someone else's push, or is fetched, merged and tried again.
- No issue template applies `fact:ready`.

## Until 1.0, fact's own work merges itself

fact's standard workflow merges every change set until 1.0, even one that classification routes to a person, with the
exceptions below. The reasons are in the PR's `## Review`; nobody is asked to review it after the merge.

From 1.0 every change classification routes to a person waits for one before it merges.

Before 1.0 these wait for a person:

- the paths that CI's deploy runs with the production secrets: `.github/**`, `.railway/**`, `docker/**`, `deploy/**` and
  the deploy scripts;
- the code that keeps secrets in (the scrubber, betterleaks, the check before a push) and that checks who may do what
  (sign-in, credentials, policies);
- a break of compatibility with older workers (`API_COMPAT`);
- a change both the classify session and the classifier ask a review for ([change sets](change-sets.md#how-it-decides)).

The list of paths stays short, only files where a mistake is extreme. Why: whole packages were listed until 31 Dec 2026,
which flagged about half of all merged PRs, so nobody read the flag.

The GitHub environment that holds the production secrets admits `main` only. The plan of a PR's `.railway/` change runs
in an environment of its own, once the owner approves it: [hosting](hosting.md).

Until 1.0 a steered agent's change to fact can become code the factory runs, and every deployed change runs with
production's secrets. No person is in that loop for the paths that merge by themselves: only the exceptions above, and
CI, stand between such a change and production.

## Known gaps

**A chat's agent holds a token of its person.** It reads logs and other text nobody screens, and could be steered into
using the token or sending it away. It opens only the projects the person allowed for that chat, what has consequences
asks them first unless they turned that off, and it ends with the session. The project's other chats and whoever runs
its machine can read it: [what a chat may do](chat-access.md).

**CI logs and what an agent reads by itself are not screened.** Web pages, dependency files and tool output never pass
through fact, and screening them would take a hook inside every harness. A Fix CI agent reads the whole CI log from its
workspace, so screening the excerpt fact puts in its prompt would protect little. Layers 2 and 3 bound what a steered
agent does with all of them.

**The host is reachable.** On Docker Desktop a container reaches the host through `host.docker.internal`, and a local
Temporal server has no auth, so a compromised sandbox could signal or terminate a local factory's runs. The hosted API
and Temporal authenticate. It stays open on a project's pool, on its owner's machine.

**Open egress.** On a project's own pool a sandbox can send data anywhere, and agents keep web access and GitHub. The
fix is an egress proxy with a default allowlist (Anthropic, GitHub, package registries) that each project extends in its
`.fact/project.yaml`.

**The push runs in the sandbox.** The write token is handed to fact's push command inside the container. That command
calls git by its absolute path with the user's config and hooks off, and sends only to the run's own repository by its
URL, refusing a clone whose `origin` was repointed. The token is revoked when the push ends. What is left is a
compromise that reads the token from the process during the push itself.

**Sandbox images are project code.** An agent's PR can change a Dockerfile, and classification may merge it. The next
loaded version builds it.

**GitHub runner logs are public.** A fact bug that logged a fetched token or a command's output would publish it. The
job logs only the run id, step names and exit codes.

**A runner's owner can loosen the sandbox.** Their own arguments apply after fact's hardening, and they may allow a
workflow's. That is their choice for their machine.

**Temporal's `worker` role is wider than one pool.** What a runner's token may still poll is listed in
[hosting](hosting.md).
