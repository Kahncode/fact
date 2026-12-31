# Access

Who may call what: the credential each route takes, how a person gets a role, what a factory admin sees, and what anyone reads of a public project.

## Auth

The deployment is on the public internet and starts code on people's machines, so every route is authenticated, deny by default.

Each route declares exactly one class:

| Class | Who | Credential |
| --- | --- | --- |
| `user` | A person, in the UI or through a program | A session cookie, Supabase Auth's token, or an [API token](#api-tokens) |
| `runner` | A runner, on its own pools' runs only | A pool token, or a credential limited to one run |
| `service` | The factory's own processes | The service token |
| `webhook` | GitHub | The App's webhook signature |
| `pool` | A runner of the path's pool, an admin of its project, or a factory admin: a pool's pause only | Its pool token, or the person's credential |
| `presigned` | A runner, on the local artifact store only | The URL's own expiry and signature, for one method and key |
| `public` | Anyone | None: health, the version, and the keys Temporal reads, all read-only and with no side effect |

A GitHub runners job has no pool token. It exchanges its OIDC token for credentials limited to the one run it was dispatched for: [GitHub runners](github-runners.md).

fact's own deploy job presents its OIDC token too, for one thing: to prepare, follow and withdraw a [breaking upgrade](upgrades.md#on-the-hosted-factory). It is accepted only from the repository the factory is deployed from, on `main`, in the deploy's GitHub environment.

Pool, service and API tokens are random, stored hashed, scoped and revocable.

A project's admin makes and revokes its pools' tokens. A runner revokes its own.

The CLI has no token: its commands operate the local machine. Everything else is the UI, or a program calling the API with a person's [API token](#api-tokens).

Admins reach Temporal through its UI behind Cloudflare Access, or its CLI with an admin token. Neither is public.

### The browser uses a session cookie

The cookie is `HttpOnly`, `Secure` and `SameSite=Strict`, and writes check their `Origin`. `EventSource` streams therefore authenticate like every other call.

A Bearer token with a stream client of our own would be more code for the same security. A ticket in each stream's URL is not needed either.

Hosted, the UI exchanges its Supabase token for the cookie. Locally, `fact dev` opens a one-time sign-in URL that sets it.

A cookie names its account. One whose account is gone, or is now another's, is refused like any invalid credential, never read as a person with no access or with another person's roles. Only sign-out accepts it, to clear it.

### API tokens

A person makes an API token so a program can call the API as them: a script, or an agent diagnosing a run. It is sent as a Bearer token.

A token acts as its person and never does more than they can. Their roles are checked on every call, so access lost on GitHub is lost to their tokens too. What it writes is recorded in the audit log under their name, with the token's name, so a script's action can be told from the person's own.

Its rights are those people already have, chosen when it is made:

| | Read (default) | Read and write |
| --- | --- | --- |
| **Without Admin** (default) | What a `viewer` or `member` reads in their projects | Also what a `member` does, answering gates included |
| **Admin** | Also what their admin role reads | Also every admin action |

**Admin** is offered only to a person who is `admin` on a project, or a factory admin. It carries the admin role they have: on the projects they administer, and for a factory admin on every project and on the factory itself (pools, scheduler, versions, halting, invitations). Without it, a factory admin's token reaches only the projects they have a role on.

Why factory admins' own tokens and not a token of the factory's: the audit log keeps naming who acted, and there is one page and one rule for all.

A token covers every project its person has a role on, those added later included. There is no list of projects to pick and no finer permission: one set of rights for people and their tokens is simpler to build and to reason about.

An agent that only looks, such as one diagnosing a run, gets a Read token: with Read and write it could answer the gates meant for its person.

It expires after 30 days, 90 days (default) or 1 year. There is no token without an end: unlike a pool token it is bound to no machine, so a copy works anywhere.

The one exception: a token never makes another token, of the API or of a pool. Why: a leaked one could otherwise outlive its own revocation.

The token is random and shown once; only its hash is stored. A long-lived session JWT was rejected: revoking one needs a stored row anyway, and it would carry all of the person's rights.

Removing a person's account on Supabase does not stop their tokens, as it does not end their session cookie: the tokens work until they expire or are revoked, with the roles GitHub still gives and any factory admin flag. This is accepted until people can be [banned](backlog.md).

They are made and revoked on [the API tokens page](ui-settings.md#api-tokens).

fact makes one by itself for each session of a [chat](chat-access.md), limited to the projects the person allowed there. It is not on that page, and ends with the session.

### The change stream is per subscription

A client of the stream names the topics its page shows, a project or a run, and receives only their hints.

A topic of a project the person may not read is not found. One of a project they may read but that is neither listed for them nor public is refused.

Hints about no project go to factory admins.

### Local dev

`fact dev` runs the same checks against a local provider: it generates a token and gives it to the UI's sign-in URL.

That token is a factory admin, and nothing is resolved from GitHub.

Auth is never switched off, and local dev needs no Supabase.

## Every route declares a policy

Beside its class, each route declares one policy, which says what the caller may do: read, write or administer a project, run the factory, or only be signed in.

Every decision is one function, `can(viewer, project, action)`.

| Action | Needs |
| --- | --- |
| Read a project | `viewer`, or a public project |
| Act in it: start runs, answer gates, plan | `member` |
| Pause and resume it, set its visibility, delete it, check GitHub and sync labels, abandon onboarding | `admin` |
| Register a project | `admin` on the home repository, read from GitHub at that moment |
| Operate the factory | A factory admin, or the service |

**A hidden resource is not found.** A project, run, task or artifact the viewer may not read answers 404, never 403, which would tell a probe which private names exist. Someone who may read it but whose role is too low gets 403.

A resource requested through another project's path answers 404 too. A mismatch between the path and the resource is the likeliest hole, and one declaration per route closes it.

A person's own session and the change stream need only a signed-in account. Under a factory-admin policy, roles would lock everyone else out of signing in.

The policies and classes of every route are held in a snapshot a test compares, so a new or loosened route is a reviewed change.

## Access comes from GitHub, one way

A person's role on a project is their effective permission on the project's home repository, read from GitHub and stored in fact's database. The project's other repositories are ignored.

| On GitHub | In fact |
| --- | --- |
| `admin` | `admin` |
| `write` or `maintain` | `member` |
| `read`, on a private home | `viewer` |
| `read`, on a public home | No role: everyone has it, and public access is the project's visibility |

A member may do in fact whatever a maintainer may do on GitHub, and fact never grants more than GitHub does.

Every check reads the stored table, never GitHub.

GitHub is asked at sign-in, by webhooks about members and teams, when a project is registered, and by a background refresh of rows past their time to live. The refresh is there because a delivery can be lost and some changes send none.

A removal deletes the row at once.

Access fails closed: a `member` or `admin` row past its maximum age with no successful refresh stops counting. A GitHub outage then locks people out of acting, and never lets a revoked person in. A `viewer` row keeps its last known role.

There is no role UI, no invitation to a project and no teams: GitHub's collaborators and teams are those. An [invitation](#sign-in-is-github-by-invitation) lets a person sign in and gives no role. Each row records its source, so roles managed in fact could come later without changing the checks.

Registering a project requires `admin` on its home, or anyone could claim a repository the App reaches. An email sign-in, or GitHub not answering, is a refusal. The person's role on the new project is recorded as `admin`.

New project lists only the repositories the person is `admin` on.

A factory admin is never refused and sees every repository the App reaches. GitHub is still asked whether they are `admin` on the home, and their role on the new project is recorded when it confirms it, so a project they registered is listed for them as for anyone.

Why: [Access comes from GitHub, one way](../adr/2026-12-02-access-comes-from-github-one-way.md).

## Sign-in is GitHub, by invitation

People sign in with GitHub, which gives their GitHub identity. The login page offers nothing else.

**Factory admins have a page of their own**, `/admin/login`, with GitHub and a sign-in link by email. A signed-out browser that opens any page under `/admin` goes there.

Why: whoever runs the factory must be able to get in when GitHub sign-in is broken, and an email field on everyone's login page leads invited people into a sign-in that is refused.

Sign-ups are off on Supabase: an account exists only because a factory admin invited the person.

**Invite beta-tester**, a page of [Admin](ui-settings.md#admin) (`/admin/invite`) listed where the factory can send invitations, asks for one email address, the primary one of the person's GitHub account. Sending it creates their account on Supabase, confirmed, and sends them fact's invitation, whose button opens the login page. The link carries no credential, so it neither expires nor signs anyone in.

Inviting an address that already has an account sends the email again. Accounts are listed and removed on Supabase's dashboard: a page of people waits until there are enough of them to need one.

Why accounts and not a list of invitations in fact's database: the account already is the approval, and a second list would have to be kept in step with it. The API holds a Supabase secret key for this; it already holds that database's credentials.

A GitHub account that was not invited is refused with a message that says which email address must match, and a **Keep me posted** link to the [site's signup](site.md#signup). Nothing in the UI asks to join the beta: the owner invites whom they choose.

The account is the approval: whoever has one and signs in with GitHub gets a session, with or without a role on a project. Without a role they see only public projects, and may register a project of their own, which needs `admin` on its home.

Why: a newcomer has no project yet, so asking for a role first would keep them from ever adding one.

An account with neither a GitHub identity nor the factory admin flag gets no session.

A new collaborator also needs an invitation before GitHub's access shows them their projects.

The first factory admin's account, which nobody can invite, is created on Supabase's dashboard. The admin flag is set there only.

## Factory admins reach everything, listed nowhere

A factory admin may open any project of any organization by link.

Home, the Inbox, notifications, search, the runs list and the stream list only the projects they have a role on, plus the internal ones. Their UI stays theirs.

Every write records the person who did it, by user id and never anonymized, in an audit log. The service and runners are never actors.

An action by a factory admin on a project they have no role on also records that it was done as a factory admin.

Factory problems go to factory admins.

## Organizations are rows, not a UI

There is one organization, `default`, which owns every project.

There is no organization page, switcher or invite, no teams and no organization config. A project's config stays in its `.fact/`.

In a local environment every project is internal: it can never be public, and every route answers 404 for anyone who is not a factory admin.

Project names share one namespace across organizations, as GitHub's owner names do. A project's URL stays `/projects/<name>` for good, and several tenants change no URL. An organization's own pages go under `/orgs/<org>`.

The rows exist before the feature because organization admins replace the factory admin flag later, and adding the owner once the policies exist would rewrite every caller.

## Public projects

A project can be public: anyone, signed in or not, reads it, read only. An open source project's factory can then be followed by anyone, and fact's own is the showcase.

An admin sets the visibility from the Danger zone. It is never in `.fact/project.yaml`, so a merged PR cannot publish a project.

A project can be made public only while every one of its repositories is public on GitHub. That is checked then and only then. A repository made private later is not tracked, and the admin who made the project public owns that.

### What is public

Everything project-scoped and read-only is public, its whole history included: tasks, runs, step logs, agent transcripts, chats, the Improve tab and the Inbox with its gates and notifications.

The Inbox shows how fact works with people, and holds nothing that the issues, conversations and transcripts do not already show.

Agents echo whatever they read or run, so a secret may reach a log. The confirmation says so, and that making the project private again cannot recall what was already seen. Scrubbing is a safety net, not a guarantee: [secrets](secrets.md).

**What a page of a public project shows, a visitor can read**, however fact stores it: as a row or as a file. How something is stored never decides who may read it, and the only exceptions are the ones listed below.

A run's files are public with it: logs, transcripts, prompts, large inputs, diffs and whatever else its steps stored, read in the page or downloaded. Why: a public project's code is public too, every text file is scrubbed before it is stored, and hiding a file would only break the page that shows it.

Never public: Settings, onboarding, usage, the runners' machines and the project's [problems](project-problems.md).

A person is shown by their GitHub login, never by an email. A factory admin who signed in by email is shown as "factory admin".

### What an anonymous visitor may do

An anonymous visitor passes only reads with no side effect on a public project. A private, internal or unknown project answers 404 whatever the route.

Nothing global is anonymous: no project list, Home or search. Only direct links to a project work.

An anonymous read never makes fact call GitHub. It is served from what fact already holds, and only a member's read refreshes a task.

Nothing is marked read or unread by a visitor.

A visitor reads a run's files through the same routes as a signed-in person. An artifact's key is no secret, since the run's id is in every URL, so the project check is the protection: a file of a private project's run, or one that belongs to no run, is not found.

A visitor's stream names one public project, receives only its hints, and closes once the project is private again. Anonymous connections are capped, and Cloudflare limits requests per address, signed in or not ([the rule](../guides/deploy-accounts.md#rate-limit)). Public pages have no address of their own to limit apart: a link to a run then opens the same for everyone.

Responses for a public project are never cached, so making it private takes effect at once.

### Public view

Every page of a public project carries a banner for a visitor: "Public view, read only. Sign in to interact."

Every action stays visible but disabled, with a tooltip saying why. Settings, onboarding, the project switcher and the banner of the project's problems are absent.

A signed-in person never sees less than a visitor does.

A signed-in `viewer` reads as a visitor does, but keeps the project switcher and notifications. Their banner says that access comes from GitHub and that write access to the repository lets them act.

A `member` has every action and the Inbox. Settings, the Danger zone and the admin actions need `admin`.

The search box lists no action or page the role cannot use.

## fact is never an admin

The GitHub App has no `Administration` permission and never asks for one, so fact changes no repository setting, only reads them and advises: [GitHub](github.md).

A run that a GitHub rule stops ends `needs_human`. fact writes only its own labels on the task repository.
