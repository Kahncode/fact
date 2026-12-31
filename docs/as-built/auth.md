# Auth

Who a request is and what it may do: route classes and policies, project roles, public projects, sign-in, the session cookie and the audit log. The credentials of runners and of runs are in [runner credentials](runner-access.md); the target is in [access](../spec/access.md).

## Deny by default

Every route declares exactly one class and one policy as dependencies, on the route or its router. `auth.mount` refuses a router with a route that does not, or with a `read` policy on a method other than GET or HEAD.

The class says which credentials reach the route. The policy says what the caller may do there.

The credential is the Bearer token, else the session cookie. None, or one that is not valid, is 401. A valid credential of a class the route does not accept is 403.

A credential that is not valid is never taken as anonymous, except on a public route.

## Route classes

| Class | Accepts |
| --- | --- |
| `USER` | a person's session cookie or [API token](#api-tokens), or the service |
| `RUNNER` | a pool token, a run token, a GitHub job's OIDC token, or the service |
| `SERVICE` | the service |
| `POOL` | a runner's pool token, a person, or the service: a pool's pause only |
| `WEBHOOK` | a GitHub delivery's signature |
| `PRESIGNED` | the URL's own signature |
| `PUBLIC` | anyone |

Public are `GET /health`, `GET /health/factory`, `GET /api/v1/version`, `GET /api/v1/temporal/jwks` and the [docs for agents](api.md#the-docs-for-agents). They only read and have no side effect.

The service credential is the factory itself: the foreman. It also passes `user` and `runner` routes, because the factory's processes read the same runs and projects as the UI. This keeps one class per route without doubling routes.

A person's session passes only `user` and `pool` routes. A write it authenticates must carry the API's own `Origin`, else 403. An API token is no cookie, so no `Origin` is asked of it.

A `webhook` route takes no token or cookie. Its credential is `X-Hub-Signature-256`, the HMAC SHA-256 of the body with `github_webhook_secret`, checked only while `github_webhooks` is on; anything else is 401.

## Policies

A policy (`api/src/fact/api/auth/policy.py`) is a dependency that carries its data, so a test reads each route's policy from the app.

| Policy | Who passes |
| --- | --- |
| `public()`, `webhook()`, `presigned()`, `service()` | as their class says; `presigned()` checks the signature again |
| `runner()` | a runner or the service; `run=True` also a run token, the route checking the run; `pool=True` only pool tokens |
| `github_job()` | a GitHub runners job's OIDC token alone |
| `deploy_job()` | fact's own deploy job's OIDC token alone: from the repository the factory is deployed from, on `main`, in the deploy's GitHub environment |
| `signed_in()` | a person or the service, for the session routes |
| `stream()` | a person or the service, or an anonymous visitor of one public project |
| `listed()` | a person or the service; the route narrows its list to the viewer's projects |
| `home_admin()` | a person who is `admin` on the home repository on GitHub now |
| `pool_writer()` | a runner of the path's pool, an admin of its project, or a factory admin |
| `factory_admin()` | a factory admin or the service |
| `account()` | a person's own session: the routes of their API tokens, devices and open tabs; never an API token or the service |
| `project(action, resolver)` | whoever may `read`, `write` or `admin` the project the resolver finds |

A `user` route that names a project, run, task, gate, step or artifact declares `project(...)`: `read` or `admin` on a GET, `write` or `admin` otherwise.

`admin` guards pausing and resuming, visibility, deletion, the GitHub check, label sync, repository setup and confirmations and pool tokens.

`factory_admin()` guards the operator routes: the scheduler, versions, the list of all pools and the kill switch.

`POST /runs` names its project in its body, not its path: its resolver, `by_start`, reads the body's `project`, else its task's ([run start](run-start.md#who-starts-a-run)). A body naming none it can resolve passes only a factory admin or the service.

`home_admin()` guards registering a project and the list of repositories to pick a home from. No role exists yet at that point, so GitHub is read at once with the person's login; no answer is a refusal. The list reads up to 8 repositories at a time on each request.

A factory admin is never refused by the home check and sees every repository the App reaches.

`deploy_job()` guards a breaking upgrade's routes, `/api/v1/upgrade/breaking` ([upgrades](upgrades.md#a-breaking-hosted-deploy)). The token is verified as a GitHub runners job's is (GitHub's JWKS, issuer, audience `github_runners.audience`, expiry), then its `repository`, `ref` and `environment` claims must be `upgrade.repository`'s `owner/repo`, `refs/heads/main` and `upgrade.deploy_environment` (`production`): any other token, and every other credential, the service's included, is 403 (`api/src/fact/api/auth/deploy_job.py`). A job's OIDC token passes no other policy than these two.

Why the job's token: there is no secret to store, renew or leak, and GitHub vouches for which workflow run, ref and environment asked.

`signed_in()` exists apart from `factory_admin()` because a person's own session is not an operator action: a person who is no factory admin must be able to sign in.

## What a project policy decides

`access.can(viewer, project, action)` is the one decision. It reads the viewer's roles, loaded from the database once per request, and never GitHub.

Whoever may not read a project gets 404, never 403, with the same text as for one that does not exist: a 403 would tell a probe that a private name exists. Whoever reads it but has too low a role gets 403.

A resolver finds the project from the project's name, a run id, a task key, a gate through its run, an artifact key's `runs/<run>/` prefix, or a start's body. A nested resource of another project than the path's is 404.

An artifact key with an empty, `.` or `..` segment names no run. Why: the store would resolve `runs/a/../b/x` to run `b` while the prefix reads `a`, so the check would guard the wrong project.

A chat that changes `.fact/` needs `write`, as every chat. Why: who may write can push to `.fact/` already, and the PR follows its repository's rules.

## Roles

A person has one role per project: `viewer` reads, `member` writes, `admin` does the admin actions. A factory admin and the service pass on every project.

No one has a role on an internal project ([Organizations](#organizations)): only factory admins and the service reach it.

`access.listed` decides what a person's lists, search, notifications and stream show: the projects they have a role on. A factory admin also lists the internal projects, and any other project opens for them by link only. The service lists everything.

Notifications about no project (factory problems) are listed only for a factory admin.

Each project in an answer carries `access` (`read`, `write` or `admin`), the most the viewer may do, so the UI never infers it.

On the change stream, a topic of a project the person may not read is 404. One they read but neither list nor is public is 403. The hints themselves are in [artifacts and streams](artifacts-and-streams.md).

## Where roles come from

Roles come from GitHub, one way. Why: [Access comes from GitHub, one way](../adr/2026-12-02-access-comes-from-github-one-way.md).

A person's role is their permission on the project's home repository: `admin` is `admin`, `write` or `maintain` is `member`, and `read` is `viewer` on a private home only, since everyone reads a public one. Anything else is no role. The project's other repositories do not count.

The answers are kept as `project_access` rows. They are read from GitHub at these moments:

- at sign-in, for each active project whose row is missing or older than `access.ttl` (15 minutes);
- after a `member`, `membership`, `team` or `team_add` webhook, for the people and repositories it names, a removal deleting the rows first;
- in each task sync pass, for every row of its project older than `access.ttl`, the oldest first, within the pass's time box;
- at registration, when the registrant's `admin` just confirmed by GitHub is recorded on the new project. Without it they could not open the project they registered. A factory admin is asked for too, and registers without a role when GitHub does not confirm it: the project then opens for them by link, and is listed nowhere.

The sync skips a home whose installation's rate budget is under `task_sync.rate_floor`.

Access fails closed. A `member` or `admin` row older than `access.max_age` (6 hours) stops counting; a `viewer` row keeps counting. A failed GitHub call leaves the row as it was and grants nothing; a missing App permission logs `access_permission_missing`.

The sync skips a [quiet project](scheduler.md#a-quiet-project), whose `member` and `admin` rows would all age out and lock out the one person who can resume it. So `GET /auth/session` first reads again the caller's own rows on quiet projects older than `access.ttl` (`fact.api.project_access.own`).

## Public projects

A public project opens without signing in, read only. A route admits an anonymous visitor only when its policy says so: `project(read, resolver, anonymous=True)`, written `anonymous` in the route snapshot. Every other route answers 401 without a credential.

The flag is an opt-in so that a new read route stays signed in until someone marks it, and the mark shows in the snapshot's diff.

The marked routes are what a project's pages read: the project, its tasks, runs and their outputs, insights, workflows, chats and the [files they show](artifacts-and-streams.md#files-of-a-chat), a run's [artifacts](artifacts-and-streams.md#the-artifact-store) by key, the Improve tab and the project's Inbox. A private, internal or unknown project answers 404.

The project's [problems](project-problems.md#read-from-state), settings, the tracker, GitHub checks, onboarding, pools, the scheduler, lists across projects and every write stay signed in. Marking an Inbox item read is a write, since it is read for everyone.

No anonymous read makes fact call GitHub per request, and none writes a row:

- a task read by anyone who may not write the project comes from the mirror only, and is 404 when the mirror does not hold its body;
- the project's own read leaves out its configuration, its pools and its spend, and does not read its `.fact/project.yaml` ([what each access gets](projects.md#settings-and-workflows));
- the workflows answer read from GitHub is kept in the process for 180 seconds per project, and the config read for experiments and scorers for 30 seconds.

A visitor reads a run's files as they are stored: a step's live output through the run's own output route, every file by its key. Their texts were scrubbed before they were stored, and nothing is scrubbed on read ([secrets](secrets.md#where-it-runs)).

`GET /stream` without a credential takes exactly one topic, `project:<name>` of a public project. It ends at the first hint after the project stops being public.

At most `api.anonymous_stream_limit` (100) such streams are open at once, 429 past it. The count is in memory: a restart loses it with the connections it counted.

Every response about a public project carries `Cache-Control: no-store`, signed in or not, so making the project private takes effect at once.

## Organizations

The table `organizations` holds one row, `default`, which owns every project and is ensured at each API start. No route reads or returns it.

Every project of a development environment is internal (`Project.internal`): hidden from all but factory admins, and never public. No project of any other environment is.

A project gets its organization when it is registered, and each start gives one to any project without.

## API tokens

A person makes API tokens so a program calls the API as them ([access](../spec/access.md#api-tokens)). `fact.api.auth.api_tokens` holds them, in `api_tokens`.

A token is `fact_api_` and 32 random bytes, URL-safe. It is shown once, in the answer that creates it, and only its SHA-256 is stored, with its person (`users.id`), its name, whether it may write, whether it carries Admin, when it was made, when it expires (30, 90 or 365 days later) and when it was last used. Revoking one sets `revoked_at`; the row stays.

Sent as a Bearer token, it is a `user` credential, looked up by its hash. An unknown, revoked or expired one is 401. Each use moves `last_used_at`, at most every 30 seconds.

The request is its person: `with_access` loads their factory admin flag and roles as for a cookie, on every call, so a role lost on GitHub is lost to the token at its next call. A token whose person's `users` row is gone is 401.

Its rights are applied in two places, never per route:

- the route guard (`guard.check`) refuses a Read token, with or without Admin, on any method but GET and HEAD (403);
- without Admin, `api_tokens.narrow` drops the viewer's factory admin flag and the internal projects, and counts each `admin` role as `member`, before any policy reads it. `home_admin()` refuses such a token outright, so it registers no project.

With Admin, the viewer is the person's own.

No token makes a token: `account()` and the pool token creation (`project(admin, by_project(project), session)`) refuse any API token with 403. Why: a leaked token could otherwise outlive its own revocation.

`/api/v1/account/api-tokens` lists the person's tokens not revoked, expired ones included and marked `expired`, never a token nor its hash. It also says whether Admin is offered (`admin_offered`): the person is a factory admin or `admin` on a project, so the UI never infers it. `POST` creates one (201) and answers 403 to Admin for anyone else; `DELETE .../{api_token_id}` revokes one of the person's own (204), 404 for another person's. The service has no person, so it has no tokens (403).

A write made with a token records the token's id and name in its audit entry's `detail`, `api_token`, in `audit.record` itself. Creating and revoking a token are audited too (`api_token.create`, `api_token.revoke`).

The request log masks every field named like `token`, the create answer's included. betterleaks' `fact-api-token` rule scrubs a token from what runs post.

The page is `/account/api-tokens` in the UI, from the user menu's **API tokens**, shown to every signed-in person.

### A chat's token

A chat's agent reads and acts in fact through the API with an API token fact makes for it ([what a chat may do in fact](../spec/chat-access.md)). It is an `api_tokens` row with a `run_id`, the chat's run. `fact.api.auth.chat_tokens` makes it, one per person and run, when the run's runner asks ([runner credentials](runner-access.md#a-chats-token)).

It writes, with the person's admin role, on the projects its chat has: the run's, and those the person allowed in that chat. `api_tokens.narrow` keeps their roles on these alone, so a list across projects shows only them. A factory admin counts as `admin` on them and as nothing elsewhere, so the factory's own controls refuse it (403).

A call about another project asks the person for that project when they can read it, a public one included, and is 404 otherwise. Every write goes through [the chat's gate](#what-a-chats-agent-may-do).

It ends with its run: `api_tokens.use` reads the run's status at each call and refuses the token (401) once it is finished, however it ended. Why at the call: no path that ends a run can forget to revoke. It also expires a day after it was last asked for, so a run that never ends leaves none alive.

Its value is an HMAC of the run and the person, keyed by the API's session secret, and not random. Why: a later turn or a retry gets the same token, while the database still holds only its hash.

The API tokens page and its routes neither list nor revoke it. Deleting the project deletes it with its run.

### What a chat's agent may do

Each write route declares its level for a chat beside its policy, with `chat_act(level, wording)` (`fact.api.auth.chat_acts`):

| Level | The gate |
| --- | --- |
| `EASY` | asks once per route, chat and person |
| `CONSEQUENCES` | asks each time; a route that declares nothing is this |
| `NEVER` | refuses (403): the person does it in fact |

A route whose policy needs `admin` asks each time, whatever it declares. `own=True` also refuses the chat's own run, task or gate, and `starts_run=True` counts toward the 10 runs after which each start asks. A call that starts several runs, such as a comparison, counts as one. `api/route-policies.json` lists every write route with its level, and a test compares it.

`wording` builds fact's words for the call from the database: a sentence and its linked object. Without one, the words are the route's description and its object. A text the agent wrote is said to be there, never quoted. Why: a steered agent cannot describe an action as another.

The gate (`fact.api.auth.chat_gate`) runs in the route's policy, after the person's role allowed the call:

1. It checks the body as the route will, so a call the route refuses (422) is never asked about.
2. It locks the chat's first run, then looks for the same call: method, path, query and body, hashed. An allowed one goes through once, and an open one answers the same request again.
3. Otherwise what the person allowed before in the chat decides (`chat_grants`): that action, or Allow all actions. Allowing either also answers that person's open requests which it covers, the chat locked too (`fact.api.chat_grants`), so none waits for what was allowed since. An admin action, another project and a start past the free ones stay open.
4. When none does, nothing happens. The call is kept in `chat_requests` and answered 428, with the request's id (`needs_person`) and the path to wait at (`wait`).

Why 428: an agent must tell it from a refusal (403), and no other route of fact's answers it.

A call let through is a row too, `acting` until `ChatActMiddleware` records it as `done` or `failed`. A failed call has used its Allow, and asks again. The audit entry is under the person's name, with the chat, the request and how it was allowed (`once`, `chat` or `allow_all`) in its `detail`. When the route wrote no entry, the middleware writes `chat.act`.

A chat is named by its first run (`fact.api.auth.chat_scope`), so what was allowed holds over the runs its messages start. A later chat on the same task starts with nothing allowed.

How the person answers and how the agent hears of it: [a request to act](interactive-sessions.md#a-request-to-act).

## The session cookie

The UI's credential is the cookie `fact_session`: httpOnly, `SameSite=Strict`, `Secure` except on localhost, valid 30 days. It is sent by `fetch` and by `EventSource`, which cannot send a Bearer token.

It is signed, and nothing about it is stored, so it survives an API restart. The key derives from the local token in development, else from `FACT_SESSION_SECRET`.

It names the person's `users` id and their account's id, plus their name, email, avatar and provider when Supabase gave them, each cut to 300 characters.

It is a session only while one `users` row has both ids, checked once per request with the person's roles. Otherwise it answers 401 and the UI opens its sign-in page.

Why both ids: the signature only says the API issued the cookie. After a recreated table, an old `users` id could be another person's row, and would give that person's roles.

Signing out is the one route that accepts such a cookie (`signed_in(stale=True)`), so that it can clear it. A public route reads it as anonymous.

`GET /api/v1/auth/session` says who is signed in, what their messages are signed with (`author`), whether they are a factory admin and may invite ([Invitations](#invitations)), and whether the factory is halted. `POST /api/v1/auth/logout` clears the cookie.

Deleting an account on Supabase does not end a cookie already set: rotating the secret ends every cookie.

## Supabase sign-in

With `supabase.url` set, `POST /api/v1/auth/session` takes a Supabase access token once and sets the cookie. That token is a credential on this route only.

The token is verified against the project's JWKS: `ES256` or `RS256` only, so a shared `HS256` secret never verifies, with the issuer, the audience `supabase.audience` and the expiry checked with 30 seconds of leeway. An unknown key id fetches the key set again, at most once a minute.

The API refuses to start outside development with `supabase.url` and no session secret.

The exchange makes or updates the `users` row, reads the person's roles, and answers 403 without a cookie to an account with no GitHub login and no factory admin flag. One with no role yet gets its cookie, so it can register its first project.

The GitHub login comes from the account's `github` identity, read from Supabase Auth with the token (`supabase.publishable_key` as `apikey`). It never comes from the token's `user_metadata`: the person can write that, and so could claim someone else's login. A failed read keeps the stored login.

`factory_admin` comes from `app_metadata.factory_admin`, which only the Supabase dashboard or its service key can set.

The UI's Supabase URL and publishable key are build variables, so no public route has to serve them.

## Invitations

A factory admin invites a person from Admin's **Invite beta-tester** page (`/admin/invite`), with one email address. `POST /api/v1/invitations` (`factory_admin()`) does two things, both safe to repeat:

1. It creates the account with Supabase Auth's admin API, `POST <url>/auth/v1/admin/users` with `email_confirm: true` and `supabase.secret_key`. An address that already has an account (`422`, `email_exists`) is no error.
2. It sends fact's invitation through Resend's API, from `email.sender`. Its one button opens `<ui.url>/login` and carries no token, so it neither expires nor signs anyone in.

When Supabase or Resend refuses or cannot be reached, it answers 502, naming which. Inviting again creates nothing twice and sends the email again, so it finishes an invitation that failed halfway.

Without `supabase.url`, `supabase.secret_key`, `email.resend_api_key` or `ui.url`, it answers 503: inviting is not set up. `GET /api/v1/auth/session` answers `can_invite` only to a factory admin of a factory that can invite, so the menu shows the entry then alone.

The address is never logged: a failure logs the service and its status code only, since an answer's body may repeat it, and the request log masks every field named like `email` (`fact.api.body_capture`). The audit row, `invitation.send`, records whether the account was new, never the address. Both keys are held secrets ([secrets](secrets.md)), scrubbed from what the API stores.

Why accounts and not a list of invitations in fact's database: the account already is the approval ([access](../spec/access.md#sign-in-is-github-by-invitation)).

The email's layout (`fact.api.invitations.emails`) is tables and inline styles in system fonts, with a plain-text version; a `prefers-color-scheme` block gives the dark colours where a mail client honours it. Supabase Auth's six sign-in emails are the same layout (`supabase_templates`), in `deploy/supabase/emails/` with their subjects in `subjects.json`, written by `scripts/supabase_emails.py`; every deploy's last step sets them on Supabase from the deployed commit through the Management API, sending only the fields that differ (`scripts/supabase_deploy.py`). *Invite user* opens `{{ .SiteURL }}/login`, never Supabase's confirmation link; *Magic link*, the factory admins' email sign-in, carries that link; the other four (*Confirm sign up*, *Reset password*, *Change email address*, *Reauthentication*), which fact never asks for, say nothing changed and link to the login page alone.

## Local sign-in

In `local`, `test` and `dev`, `<data_dir>/local-token` is a service credential. `fact dev` creates it, or the API when it starts first; the foreman and the CLI send it on every call, and the runner never does.

It is a file, not an environment variable, so the environment that agents' processes inherit does not hold it.

`fact dev` asks `POST /api/v1/auth/local/codes` for a one-time code, then prints and opens `/auth/local?code=...` on the UI's Vite origin, whose proxy keeps the host. The code works once, within 10 minutes.

With `--pinned`, `fact dev` prints a second link with its own code on the API's origin, where the built UI is served: a cookie belongs to the host that set it.

The codes are stored hashed in the database, so one still works after an API restart. The person signed in is `local`, a factory admin. Roles are not read from GitHub for a person without a GitHub login.

Both routes exist only in those environments.

## The service token

Hosted, `FACT_SERVICE_TOKEN` is the service credential. `fact.core.local_auth.auth_headers` sends it instead of the local token when it is set, so the foreman uses it.

A runner never holds it ([runner credentials](runner-access.md)).

## Audit log

Every `user` route that writes records who did it, in its own transaction: one `audit_log` row with the time, the person, the project, an action such as `run.stop`, the subject and details.

A write made with an API token also names the token, by id and name, in `detail.api_token`.

A factory admin acting on a project they have no role on is recorded with `via: factory_admin`. The service and runners record nothing there. A pause fact sets on a runner pool is the pool's, in `pool_audit_log` ([database](database.md#pool-audit-entry)).

Any role row counts for `via`, a stale one included: `via` says how the person reached a project they are not listed on, and a stale row still lists it.

Deleting a project records the action with no project, since the project's own audit rows go with it.

A run a person starts also keeps them in `runs.started_by_user`.

`api/tests/test_audit.py` fails on a `user` write route whose own body does not call `audit.record`, unless its `UNRECORDED` list says why.

The call is in the route's own body because a reviewer sees it there in the diff. A decorator or a registry could be declared without anything being recorded.

No route returns the log. Product analytics reads it, for who registered a project and how many messages a chat has had.

## Tests that guard the routes

`api/route-policies.json` is the committed list of every route's method, path, class and policy. `api/tests/test_auth.py` fails when the app differs, so a new route or a loosened policy is a reviewed diff.

The route matrix (`api/tests/test_route_matrix.py`) sends every route as every caller about a public, a private and an internal project. It compares each answer with a table written by hand from the policies (`api/tests/route_matrix_table.py`, its rules in `api/tests/route_matrix_oracle.py`), not derived from `can` or the snapshot: a table computed from the code under test would agree with its mistakes.

Its callers include five API tokens: an admin's Read token with Admin, the same admin's Read and write token without Admin, a factory admin's Read and write tokens with and without Admin, and the admin's token in a chat of the private project.

A route with no row fails, and so does a path parameter with no seeded value. The matrix tells a refusal from any other answer, not a handler's success from its error.

One API serves the whole matrix, reads first and deletions last, since a fresh one per route would cost a minute.

`api/tests/test_route_leaks.py` asks for tasks through the wrong project, looks for hidden projects' names in what a visitor reads, and checks that no GET writes a row. Only a pool token's `last_used_at` may move.
