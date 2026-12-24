# Secrets

Where each credential lives, which tokens a run gets, and how fact keeps a secret out of what it stores, posts and pushes. A harness's own secrets are in [harnesses](harnesses.md).

## Credentials stay where they belong

| Credential | Held by |
| --- | --- |
| The GitHub App's private key | The API and the task sync, in the cloud only |
| The service token, the signing keys, the database passwords | The factory's services, as Railway variables |
| Pool tokens | The runner, in its `.env`; the factory keeps only their hashes |
| A harness's credentials | The environment the pool supplies: fact stores none |
| A script step's secrets | The same environment, given to that script's command alone ([workflow SDK](workflow-sdk.md#project-step-types-run-outside-the-factory)) |
| Storage credentials | The API. A runner never holds them |

Tokens never travel in a Temporal payload.

Secrets live only in git-ignored `.env` files or the host's variables, never in a repository.

### GitHub tokens

A runner asks the API for each installation token. The API grants one only for an active run of the runner's pool, narrowed to the run's confirmed repositories.

| For | Permissions |
| --- | --- |
| Every command in the sandbox: clone, fetch, LFS downloads, agent sessions | `contents: read` |
| The push command alone | `contents: write` and `workflows: write`, nothing else |
| The run's control activities | What each one needs: pull requests and issues to write, checks and statuses to read, contents to merge |

The push needs `workflows: write` because GitHub refuses an App's push that touches `.github/workflows/` without it.

The push runs in the sandbox with a write token because LFS objects travel with a normal push and with nothing else. A git bundle pushed from the host would not carry them.

The write token is revoked as soon as the push ends.

When the API has no GitHub App, as on a local factory, commands run without a token.

Assume the sandbox can read any token a command received. A project should add a ruleset that forbids force-pushes, branch deletion and tag creation. fact does not create it.

### Artifacts

Logs and transcripts go straight from the runner to storage through presigned upload URLs, which the API issues for the runner's own runs. No storage credential is on the runner, and no bytes pass through the API.

Locally the same calls reach the local artifact store.

### No Claude subscription in the factory

fact never collects, stores or hands out a Claude subscription's credential, and offers no sign-in with a Claude account.

Anthropic's terms do not let a third-party product collect, store or intermediate Claude.ai credentials, offer a sign-in with a Claude account, or route requests through a plan's credentials for its users. People whose credential fact stored would carry the risk of a throttled account.

A subscription is used by a runner the person owns, signed in by them, in the cloud or not. Compute that fact hosts uses API keys or a cloud provider.

Why fact stores no harness secret at all: [Secrets come from the runner](../adr/2026-12-03-secrets-come-from-the-runner-fact-stores-none.md).

## Secrets are scrubbed on write

What an agent or a person wrote is scrubbed before fact stores it or sends it. No secret sits at rest, so every page, stream, download and backup is safe as stored.

Nothing is scrubbed on read. Writes are far rarer than reads, so the full engine can run on each, and a post or a push cannot be taken back.

Why: [Secrets are scrubbed where text is written](../adr/2026-12-03-secrets-are-scrubbed-where-text-is-written.md).

### How a secret is found

Two layers find a secret, and each finding is replaced by `[scrubbed]`.

**betterleaks** runs at a pinned version with its default rules, plus fact's own for pool tokens, run tokens and Claude Code's OAuth token. It never reads a repository's own config, ignore file or allow comments, which the agent writes. It validates nothing against a vendor.

**The exact values of the secrets the process holds** are matched too, and each as it reads encoded in base64, in a URL and in JSON. No tool can know those.

A regex list of fact's own is not worth maintaining for something this critical. A line-level detector says that a line holds a secret, not where, and its entropy rules flag every commit SHA.

### Where

**Artifacts.** The runner scrubs a step's log and transcript before it uploads them, whole lines at a time, and every other artifact it writes: session files, the handoff note, diffs. A factory process scrubs what it stores itself.

**Database text.** One hook scrubs every text column that holds what agents and people wrote, so no route or column can forget. A test fails on a text column marked neither scrubbed nor exempt with a reason.

**A person's text** is never refused for looking like a secret, since a false positive would stand in their way. It is stored scrubbed.

### Posts to GitHub

Every text field of a write request is scrubbed before it is sent: comments, titles, bodies and review replies. A comment cannot be scrubbed afterwards, and its text often comes straight from an agent's answer.

A hit posts the scrubbed text, puts a warning on the step, and sends the project one `secret_scrubbed` notification.

The notification goes to the project's people, not to factory admins: they own the run and the repository.

### Pushes

Before every push the runner checks the pushed range's added lines and commit messages.

An exact value of a held secret refuses the push and ends the run `needs_human`. The commit stays in the workspace, and the step names the file and line, never the value.

A betterleaks finding alone pushes, with a warning on the step and a `secret_scrubbed` notification, so a test fixture never blocks a run.

In a sandbox the agent controls, this check catches accidents, not an adversary. The repository checklist advises GitHub's secret scanning with push protection as the guard on the server: [GitHub](github.md).

### fact's own repository

betterleaks runs in pre-commit and in CI on every change, docs included. Its allowlist for known fixtures lives under `.github/`, a path that always needs a review.

### What it does not catch

Scrubbing is a safety net, not a guarantee.

A secret that betterleaks has no rule for and the process does not hold goes through.

Temporal's history keeps the agents' answers as given, for admins only.

What was stored before a rule existed is not scanned again.
