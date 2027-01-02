# Deploy: Railway

How to create the hosted factory's Railway project, how its deploys happen, how to deploy a commit by hand and how to
change the configuration. The variables each service needs are in [Service variables](deploy-railway-variables.md). The
order of the whole deploy is in [Deploy fact](deploy.md#the-order).

## The Railway project

The project is code: `.railway/railway.py` declares every service, its build and its variables, and the Railway CLI
makes the environment match it. It is Infrastructure as Code because Railway's older per-service config files no longer
apply to new services, and Python keeps the repository to one language and one lockfile.

Run the CLI through `scripts/railway_config.py`, which gives it this repository's `railway-sdk` (the `deploy` dependency
group). Anything after the script's name goes to `railway config`.

1. **Create the project.** Run `railway login`, then `railway init --name fact` (or **New Project > Empty project** on
   the dashboard). Its environment is `production`. Install Railway's GitHub App on `Kahncode/fact` (**Account
   Settings > Integrations**), so its services can build from the repository.
2. **Link this checkout**: `railway link --project fact --environment production`.
3. **Plan**: `uv run --group deploy python scripts/railway_config.py plan`. It changes nothing and lists what an apply
   would create, change and delete. Read every `Delete` line: an apply deletes whatever the file leaves out, a service,
   a volume or a variable.
4. **Add the custom domains.** Railway does not register one from its configuration, and the plan fails on one it does
   not know. Add `app.sofact.dev` and `api.sofact.dev`, port 8000, on the `api` service's **Settings > Networking**
   first; the file's `domains` then match them.
5. **Apply**: `uv run --group deploy python scripts/railway_config.py apply`. It creates every service and volume. The
   file names no branch for the services Railway has, and Railway refuses to create one without: for a new project, pass
   `first_deploy=True` to each `from_repository` call first ([A new service](#a-new-service)).
6. **Deploy each service once** at a commit of `main`, for `temporal`, `api`, `foreman`, `temporal-ui`, `cloudflared`
   and `deploy-cron`: `railway redeploy --service <service> --commit <sha> --yes`. From then on CI does it.
7. **Set the secrets** listed in [Service variables](deploy-railway-variables.md), on the dashboard (**Variables**) or
   with `railway variables --service <service> --set "NAME=value"`. Each change redeploys the service.
8. **Back up `temporal-db`**: turn on Railway's daily backups (**Backups**, daily) and nothing more, no other schedule
   and no copy elsewhere. Recovery never depends on them ([Backup and recovery](operate-hosted.md#backup-and-recovery)).

The file declares each secret with `preserve()`: an apply keeps the value Railway holds and never sees it.

`temporal` refuses to start until its certificate is set, `api` until its database URL is, and `cloudflared` until its
tunnel token is. `deploy-cron` fails each hour until its GitHub token is. Their first deploys fail, which is expected.

Once the variables are set, the services come up in this order by themselves:

1. `temporal-db`;
2. `temporal`, whose log ends with the `default` namespace registered;
3. `api`, its migrations first, then `/health` answers;
4. `foreman`, the always-on service, which passes over each project due as soon as it is up (`foreman_pass_done` in its
   log, one per project).

### A new service

Railway refuses to create a GitHub source with no branch. Declare a service the project does not have yet with
`from_repository(..., first_deploy=True)`: its source names `main`, behind Wait for CI and a watch path on its
Dockerfile, until the apply that creates it has run. A later PR drops `first_deploy`, and the deploy that applies it
removes the trigger. Merge that PR only after a deploy has created the service: changes waiting for the same deploy are
applied as one, which would create it with no branch.

### What not to do

Never rename a service. Its private host is its name (`api.railway.internal`, `temporal.railway.internal`), which
`fact.production.yaml` names. A changed name is a deleted service and [a new one](#a-new-service), with nothing running
between the apply and the new one's first deploy. Only one that no other service calls and that keeps nothing of its
own, such as `foreman`, can be replaced so.

Never give a service a private name in the file: Railway does not report the default back, so the plan would never
settle.

Never create a service from Railway's Temporal or Postgres template. They add variables fact does not read (`DBNAME`,
`VISIBILITY_DBNAME`, which `deploy/temporal/start.py` would take as the database names), a public TCP proxy on Postgres
and one on Temporal's port 7233. If one was used, check that the first apply's plan deletes them.

## Deploys

A commit of `main` reaches production within the hour once its CI is green: every hour, at minute 23, the newest green
commit of `main` is deployed by itself ([The hourly deploy](#the-hourly-deploy)). A version bump goes sooner, as soon as
its CI is green: CI's `deploy` job runs on a push to `main` that moves the version in the root `pyproject.toml`, a patch
included, once every CI job but the Windows tests is green. To get a commit out before the hour, run `Deploy` by hand
([Deploying by hand](#deploying-by-hand)).

The job applies the pushed commit's `.railway/railway.py` ([Changing the project](#changing-the-project)), then deploys
that commit with `railway redeploy --commit`: to `api` always, and to the services other than `foreman` only when what
their image is built from changed since the commit the API runs (`IMAGE_SOURCES` in `scripts/railway_deploy.py`). Once
the API runs the commit, it deploys `foreman`, always too. Its last step sets Supabase's sign-in emails to the commit's
(`scripts/supabase_deploy.py`, [Supabase's sign-in emails](deploy-accounts.md#supabases-sign-in-emails)): it sends only
what differs from what Supabase has, and checks it holds.

When that step fails, the new version is live and the job is red, with the HTTP status and what to do: on 401 or 403,
[replace the token](#the-supabase-token). Then use **Re-run failed jobs**: a job whose API already runs its commit
deploys `foreman` again, sets the emails and does nothing else. A job never does either when the API runs a later
commit, which they would undo, and never sets the emails when a service's deploy failed or the API never ran the commit.

The commit is deployed explicitly because an apply never moves one: Railway's Infrastructure as Code holds configuration
only. An apply also keeps a key the file no longer names, a branch trigger included. Railway's own deploys on a push
were rejected, as they would neither wait for CI nor keep pushes in order.

`foreman` is an always-on service with no healthcheck: its deploy counts once `railway redeploy` succeeds. It goes after
`api`, once the API runs the commit: `api`'s pre-deploy migrates the database, and the foreman's new code would fail on
the schema before. When a migration or the API's deploy fails, the foreman keeps running the old commit too. When its
own deploy fails, the job is red with the API on the new commit: **Re-run failed jobs** deploys it again, as does the
next commit's deploy, but the hourly deploy does not, since the API already runs the commit. While Railway replaces it,
each pass holds its project in the database, so the old and the new instance never pass over the same one; the old one
stops at its next safe point on SIGTERM, and a project whose pass it had to cut gets a new one at once.

`temporal` is redeployed only when its image changed, since its restart drops every worker's connection.

A push that keeps the version deploys nothing until the hour, and a red CI deploys nothing at all. After a version bump
whose CI was red, fix the job and use **Re-run failed jobs** on the bump's CI run, or let the hour deploy the green fix
that follows.

Deploys never overlap: CI's `deploy` and the `Deploy` workflow share the concurrency group `railway-production`. GitHub
cancels a pending job of the group when another queues, so CI's `deploy` also deploys the newest version bump whose
deploy was canceled with the rest of its CI green. With no later bump, the hourly deploy picks it up, as any green
commit.

A commit older than the one the API runs is skipped, so pushes deploy in order.

### The hourly deploy

The `deploy-cron` service runs `scripts/deploy_cron.py` at minute 23 of every hour, and exits. It chooses what a run by
hand with no commit named would ([With no commit named](#with-no-commit-named)): the newest green commit of `main` after
the one the API runs, never an older one. It starts `Deploy` with that commit, for `production`; with nothing new it
starts nothing, so GitHub shows a run only for a deploy. Its log on Railway says what it chose, or why nothing.

It holds one secret, a GitHub token that can start workflows ([`deploy-cron`](deploy-railway-variables.md#deploy-cron)),
and none of production's: the deploy runs in `Deploy`, whose job holds those and the concurrency group. A `schedule` of
the workflow did this before, but GitHub ran it every 6 hours on average.

Two rules hold for the hour alone (`scripts/deploy_schedule.py`):

- **It never queues behind another deploy.** While a job of the `railway-production` group runs or waits (CI's `deploy`,
  a `Deploy`'s `deploy <sha>`), it starts nothing and the next hour looks again. GitHub keeps one waiting job per group
  and cancels the one before when another queues, so queueing could cancel a version bump's deploy.
- **It never tries again a commit whose last deploy failed**, by CI's `deploy` job of its push or a `Deploy` job named
  after it, whichever ended last: a commit that cannot start would disturb the factory every hour. It deploys the newest
  green commit before it instead, when one is after the deployed commit, and a newer green commit once one is pushed. A
  person may run `Deploy` with that commit by hand; once that deploy succeeds, it counts as the commit's last.

To keep a commit out, revert it on `main`. The hour is `deploy-cron`'s `cronSchedule` in `.railway/railway.py`.

### A breaking deploy

A deploy whose upgrade is breaking (`API_COMPAT` differs from the running commit's, or a migration between them says
`breaking = True`) stops the factory's runs first, with nobody involved
([upgrades](../as-built/upgrades.md#a-breaking-hosted-deploy)). `scripts/breaking_deploy.py` asks the API to prepare it:
nothing new starts, and every open run stops gracefully, or is terminated after `upgrade.stop_limit` (10 minutes). Once
no run is open the deploy goes on, and once a project's runner serves the new version, its runs' tasks start again.
Every page shows that fact is upgrading meanwhile.

A deploy that fails before the API runs the new commit withdraws the upgrade, and the tasks start again on the version
still running; one that fails after it (`foreman`'s deploy, the Supabase emails) leaves the upgrade to the new version.
One that died part way leaves an upgrade that withdraws itself within the hour.

The job proves who it is with its GitHub OIDC token (`id-token: write`), which the API accepts only from this
repository, on `main`, in the GitHub environment `production` (`upgrade.deploy_environment`). There is no secret to set.
When the API does not answer, nothing is prepared and the deploy goes on, since deploying is how the factory comes back.

The wait for the runs takes up to 20 minutes before the deploy's own, so the deploy steps' time limit is 55 minutes.

### The Railway token

CI holds `RAILWAY_TOKEN`, a Railway project token for `production`, as a secret of the GitHub environment `production`.
That environment's deployment branch rule admits `main` only, so no PR's code runs with it.

The `Railway plan` workflow runs a PR's own `.railway/railway.py`, so it has its own environment, `railway-plan`, with
its own copy of the secret and the owner as required reviewer. Its `compare` job, which decides whether a push needs a
new plan, runs before that approval: it has no environment, so it cannot read the token.

### The Supabase token

Beside it, the environment `production` holds the secret `SUPABASE_ACCESS_TOKEN`, a Supabase access token scoped to that
project's Auth configuration, and the variable `SUPABASE_PROJECT_REF`, for the deploy's last step. CI's `deploy` and the
`Deploy` workflow read them; `railway-plan`, which runs a PR's code, never does. The token expires: [Supabase's sign-in
emails](deploy-accounts.md#supabases-sign-in-emails) says how to create and renew it.

## Deploying by hand

Use it to go back to an older version, or to deploy a commit before the hour does. It works while the API is down.

On GitHub, **Actions > Deploy > Run workflow**, from `main`, with the environment and the commit's SHA, or no SHA for
the newest green commit (below). It deploys the services CI's deploy would and, once the API runs the commit, sets
Supabase's sign-in emails to the commit's, as CI's deploy does; the runners follow within a minute or so. When the API
already runs the commit, it only deploys `foreman` and sets the emails: run it again after either failed.

It is a GitHub workflow and not a button in fact's admin page: a button would put a way to use the Railway token on the
public API, and would be gone when the API is down, which is when it is needed.

It refuses:

- a commit that is not on `main`, or whose CI on `main` was not green (a push of only docs has no CI run);
- a commit missing a migration the running version has: there are no downgrades. Fix forward, or [restore the
  database](operate-hosted.md#restore-the-factory-database);
- a commit with a lower `API_COMPAT`, unless you tick **Deploy even if API_COMPAT goes back**. The older API may refuse
  the workers still finishing runs on the newer version; ticked, the deploy is breaking and stops the open runs first,
  as [a breaking deploy](#a-breaking-deploy) does.

When the API is down its version is unknown, so the last two are not checked. The migration before the deploy still
fails on a database newer than the code.

Moving forward, it applies the commit's `.railway/` first, as CI's deploy does. Going back, it applies none, so an old
commit cannot revert the project's configuration. When the API is down and cannot say what it runs, `.railway/` is
applied only if the commit has `main`'s newest.

**Going back does not hold.** Within the hour, the hourly deploy deploys the newest green commit of `main` over it, as
does the next version bump. Revert the bad change on `main` first.

### With no commit named

Leave the SHA empty to deploy what the hour would, without its two rules of its own: the newest commit of `main` after
the one the API runs whose CI on `main` is green, by the rule of CI's own deploy (`ci_green` in
`scripts/railway_deploy.py`). Its `choose` job (`scripts/deploy_choice.py`) passes over a red commit, one whose CI still
runs and a push of only docs, which has no CI run; a red `test-windows` alone does not make a commit red. It looks at
the newest 100 commits of `main` at most. When the API cannot say what it runs, it chooses the newest green commit.

The run's summary says which commit was chosen, or why there is nothing to deploy. With nothing to deploy, the API
running that commit or a later one included, the run ends green and its deploy job is skipped. The deploy job is named
after its commit (`deploy <sha>`), so a later run can tell what was deployed and how it ended.

The `choose` job runs outside the `railway-production` concurrency group and without the `production` environment: it
reads only CI's runs and the API's public version, never a production secret. Once the deploy job holds the group, it
checks again that the chosen commit is still ahead of the one the API runs, and does nothing when another deploy went as
far or further meanwhile. A commit the hourly deploy chose is checked the same way (`chosen`). It refuses what a commit
named by hand is refused, and it never goes back.

### Adding an environment

`production` is the only environment. To add one:

1. Create a GitHub environment of its name, admitting `main` only, whose `RAILWAY_TOKEN` is a Railway project token of
   that environment, whose `SUPABASE_ACCESS_TOKEN` secret is a Supabase access token scoped to that environment's
   Supabase project, and whose `SUPABASE_PROJECT_REF` variable is that project's ref ([Supabase's sign-in
   emails](deploy-accounts.md#supabases-sign-in-emails)).
2. Add its API's version URL to `VERSION_URLS` in `scripts/railway_config.py`.
3. Add its name to the `environment` options of `.github/workflows/deploy.yaml`.
4. Set that environment's API variable `FACT_UPGRADE__DEPLOY_ENVIRONMENT` to its name, so its deploys can prepare a
   breaking upgrade.

## Changing the project

1. Edit `.railway/railway.py` in a PR.
2. Read the change, then approve the `Railway plan` job: **Review deployments > Approve** on the PR's checks. It
   comments the plan on the PR. A later push asks again only when it changes the PR's `.railway/` change
   ([below](#when-a-push-asks-for-a-new-approval)).
3. Merge. Nothing is applied yet: the next deploy of `main` applies it just before its code, within the hour or with a
   version bump.
4. After that deploy, check that `uv run --group deploy python scripts/railway_config.py plan` reports the configuration
   up to date.

The deploy never applies the PR's own plan, which goes stale once another change lands. It plans the deployed commit's
file again (`scripts/railway_apply.py`), so every change waiting since the last deploy goes out together, and applies
exactly that plan. Railway refuses it if the environment changed in between, and the deploy fails.

Before it stops a run or changes anything, the deploy checks each destructive change of its plan: a deleted service,
volume or variable, a volume or database moved. Each must be in the last approved plan of a merged PR, among those that
changed `.railway/` since the commit the API runs. Otherwise the deploy fails and names the change. A PR merged while a
new plan waited for its approval counts as having none, and so does a plan that expired. A change pushed to `main`
without a PR has no plan, so it goes out only if it destroys nothing.

When a deploy fails on such a change, open a PR that edits `.railway/`. If the change is wanted, its plan shows it, and
merging confirms it. If not, declare in the file what must stay. Plans are kept for 90 days.

Never change a setting on the dashboard, secret values aside: it is drift, which the next plan lists. The next deploy
reverts it, or fails when that destroys something, such as a variable added there.

Temporal's TCP proxy is `TEMPORAL_PUBLIC = True` in the file. To turn it off, set it to `False` in a PR, as any other
change. If, after the deploy that applies it, the proxy is still there, delete it under the service's **Settings >
Networking** too, then check that the plan is up to date.

### When a push asks for a new approval

You approve a PR's plan once for each version of its `.railway/` change. On each push, the `compare` job
(`scripts/railway_plans.py`) takes the PR's newest successful run whose plan has not expired, and compares the PR's
`.railway/` change at that commit with the one now, each against its merge base:

- **The same change**: `plan` is skipped and nothing waits. A merge of `main` is such a push, also when `main` changed
  other lines of `.railway/`.
- **Another change, no such plan, or a comparison that failed**: `plan` runs and waits for your approval.

Only runs on the PR's own commits since it was opened count, never those of an earlier PR from the same branch. The
comment on the PR stays the approved plan's: the deploy plans again anyway.
