# Deploy: the accounts

How to set up what the hosted factory needs outside Railway: Supabase, Resend, the GitHub App and Cloudflare. The order
of the whole deploy is in [Deploy fact](deploy.md#the-order).

## The hosted factory's dashboards

The addresses a person's task links to. Their ids are not secrets: each page asks for a sign-in. Add a service's address
here once the person gives it.

| Service | Address | Pages under it |
| --- | --- | --- |
| Supabase | `https://supabase.com/dashboard/project/juugrbhsylzxssvmfrbs` | `/settings/general`, `/settings/api-keys`, `/auth/smtp`, `/auth/templates` |
| Railway, the project | `https://railway.com/project/4be40f54-a951-4add-963a-33af0675afd1?environmentId=493aaff1-d374-4b4a-b1f6-74a240513296` | |
| Railway, a service | `https://railway.com/project/4be40f54-a951-4add-963a-33af0675afd1/service/<service id>?environmentId=493aaff1-d374-4b4a-b1f6-74a240513296` (its deployments) | `/variables`, `/settings`, before the `?` |
| Cloudflare, the `sofact.dev` zone | `https://dash.cloudflare.com/43ca24a78c1a6e1033f9022acf87efb9/sofact.dev` | `/dns/records` |

Railway's service ids, in `production`:

| Service | Id |
| --- | --- |
| `api` | `02b68c69-7b36-48d5-8a0c-e8c221588b0f` |
| `temporal` | `bf9b0aef-bb44-49a8-acec-c6a3e6947d42` |
| `temporal-db` | `c6f953c4-52d1-412e-83ef-f5a12cee79e2` |
| `temporal-ui` | `6bb8ce07-cd21-4d95-b074-76472c81d850` |
| `cloudflared` | `12bee4f7-aedc-4ddb-9b57-2b181125d58e` |

`foreman` is not listed: Railway gives it its id when a deploy creates it. Until it is added here, open it from the
project's page.

## The Supabase project

1. Create a project on the Pro plan, in the region nearest Railway's, with a strong database password. Note its
   reference `<ref>`: the project's URL is `https://<ref>.supabase.co`.
2. In **Connect > Session pooler**, copy the URI, `postgresql://postgres.<ref>:<password>@<pooler host>:5432/postgres`.
   It is `FACT_DATABASE_URL`.
3. In **Project Settings > API Keys**, copy the publishable (or legacy `anon`) key. It is
   `FACT_SUPABASE__PUBLISHABLE_KEY`.
4. The day after the project is created, check in **Database > Backups** that a daily backup is listed. Pro keeps 7. It
   is the factory's one backup ([Backup and recovery](operate-hosted.md#backup-and-recovery)); nothing else needs
   turning on.
5. Set the logs to errors only: open
   `https://supabase.com/dashboard/project/<ref>/settings/general?featurePreviewModal=supabase-ui-log-volume-control`,
   turn on **Log volume control**, then in **Project Settings > Logs** select **Errors Only**. Supabase then keeps
   Postgres errors and the API gateway's 4xx and 5xx responses, and drops the other gateway events; Storage and Auth
   logs are still kept. fact never reads Supabase's logs, and log ingest is billed past the plan's quota.

Use the session pooler, never the direct connection, which is IPv6 only: Railway has no outbound IPv6. Never use the
transaction pooler (port 6543), which breaks the scheduler's advisory locks.

The API sends the publishable key when it reads a signing-in account's GitHub identity from Supabase. Without it
Supabase refuses that read, so a new GitHub account gets no role, and no session unless it is a factory admin.

### Artifacts: Supabase Storage

The hosted factory keeps logs and transcripts in Supabase Storage, through its S3 API.

1. In **Storage > New bucket**, create `artifacts`, private.
2. In **Storage > Settings > S3 Connection**, copy the endpoint and region, and create an **S3 access key**. They are
   the `FACT_ARTIFACT_STORE__S3__*` [variables](deploy-railway-variables.md#api), set on `api` only.

Runners never get these keys: they upload and download through presigned URLs the API issues for their own runs.

Without these variables the API keeps artifacts in `<data_dir>/artifacts`, on its volume. Existing artifacts are not
moved.

### Signing keys

fact accepts only asymmetrically signed JWTs (`ES256` or `RS256`), checked against the public keys at
`https://<ref>.supabase.co/auth/v1/.well-known/jwks.json`. It never holds a shared JWT secret.

If the project still signs with the legacy shared secret, open **Project Settings > JWT Keys**, create an asymmetric
signing key (ECC P-256 recommended), wait until the JWKS lists it, then rotate to it.

### Sign-in: sign-ups off

Sign-ups are off, so the accounts that exist are the allowlist: a factory admin creates one by inviting the person from
the UI ([Accounts and signing in](deploy.md#accounts-and-signing-in)), or on the Supabase dashboard. Nothing else
approves a person: with sign-ups on, anyone with a GitHub account could sign in. How a session works is in
[Auth](../as-built/auth.md).

1. In **Authentication > Sign In / Providers**, turn off **Allow new users to sign up**. Keep **Confirm email** on.
2. Enable the **Email** provider: it sends the sign-in links.
3. Enable the **GitHub** provider with the client ID and a client secret of the fact GitHub App (its **General** page,
   **Client secrets > Generate**). A separate GitHub OAuth App with the same callback URL also works.
4. In **Authentication > URL Configuration**, set **Site URL** to `https://app.sofact.dev`, and add
   `https://app.sofact.dev/login**` to **Redirect URLs**: both login pages, `/login` and `/admin/login`, send Supabase
   back to `/login`, with `?redirect=` naming the page to open.

With sign-ups off, a GitHub sign-in works only for an account that already exists with the same email address.

## Email through Resend

fact sends its own invitations through Resend's API. Supabase's built-in email is rate-limited and for testing only, so
its own emails go through Resend's SMTP.

1. In Resend, add the domain `sofact.dev`. In Cloudflare, **DNS > Records**, create the records Resend lists (DNS only,
   not proxied), and wait until Resend shows the domain verified.
2. Create a Resend API key with **Sending access** only. It is `FACT_EMAIL__RESEND_API_KEY` on `api`, and the SMTP
   password below.
3. In Supabase, **Project Settings > API Keys**, create a secret key (or use the legacy `service_role` key). It is
   `FACT_SUPABASE__SECRET_KEY` on `api`: inviting creates the account with Supabase's admin API. Never put it anywhere
   else: it bypasses every rule of that project.
4. In Supabase, **Authentication > Emails > SMTP Settings**, enable custom SMTP:

   | Field | Value |
   | --- | --- |
   | Host | `smtp.resend.com` |
   | Port | `465` |
   | Username | `resend` |
   | Password | The Resend API key |
   | Sender address | Such as `no-reply@sofact.dev` |
   | Sender name | `fact` |

5. Give the deploy access to Supabase's sign-in emails ([Supabase's sign-in emails](#supabases-sign-in-emails)).

The invitation's sender is `fact <no-reply@sofact.dev>` (`email.sender`, `FACT_EMAIL__SENDER` to change it), on the
domain Resend verified.

fact's invitation and Supabase's sign-in emails share one layout (`fact.api.invitations.emails`). The **Site URL** is
`https://app.sofact.dev` ([Sign-in](#sign-in-sign-ups-off)).

Without the two keys, fact cannot invite: Admin lists no **Invite beta-tester**, `POST /api/v1/invitations` answers 503,
and everything else works.

### Supabase's sign-in emails

Every deploy sets the subject and HTML of Supabase Auth's six sign-in emails (*Invite user*, *Magic link*, *Confirm sign
up*, *Reset password*, *Change email address*, *Reauthentication*) through Supabase's Management API, as its last step
([Deploys](deploy-railway.md#deploys)). Never edit them in the dashboard: the next deploy puts the committed ones back.

They are generated and committed in `deploy/supabase/emails/`: an HTML file each and `subjects.json`, which names each
one's subject and file. After changing them in `fact.api.invitations.emails.supabase_templates`, run `uv run python
scripts/supabase_emails.py`; a test fails when the committed ones differ. *Invite user* opens `{{ .SiteURL }}/login`,
never Supabase's confirmation link: a person invited from the dashboard by mistake still lands on the GitHub sign-in.
*Magic link* is the factory admins' email sign-in, so its button carries Supabase's link. The other four, which fact
never asks for, say that fact has no password and nothing changed, and link to the login page alone.

The deploy needs two values, in the GitHub environment of the deploy (`production`; **Settings > Environments >
production**):

| Name | Where | Value |
| --- | --- | --- |
| `SUPABASE_ACCESS_TOKEN` | **Environment secrets** | A Supabase access token, below |
| `SUPABASE_PROJECT_REF` | **Environment variables** | The project's ref: the `<ref>` of `https://<ref>.supabase.co`, also in **Project Settings > General > Project ID** |

To create the token, in Supabase, **Account > Access Tokens**, generate a scoped token: that project alone, with **Auth
config** and **Project settings** read and write, and an expiry. Supabase offers nothing narrower: the token can change
any sign-in setting, so it stays in that environment, which admits `main` only.

The token expires. Before it does, or once a deploy fails with HTTP 401 or 403, generate a new one the same way, replace
the `SUPABASE_ACCESS_TOKEN` secret, and run the failed job again: a deploy whose API already runs the commit still sets
the emails ([Deploys](deploy-railway.md#deploys)). Then delete the old token.

## The GitHub App

The App's base permissions and events are those of [the development App](development.md#github-app-for-development);
their reasons are in [GitHub](../spec/github.md). In **Settings > Developer settings > GitHub Apps > the App**, set for
the hosted factory:

1. **General > Callback URL**: `https://<ref>.supabase.co/auth/v1/callback`, only when the App is Supabase's GitHub
   provider. Leave **Request user authorization (OAuth) during installation** off.
2. **General > Webhook**: active, **Webhook URL** `https://api.sofact.dev/api/v1/github/webhook`, **Secret** the webhook
   secret. Keep the development App's events subscribed.
3. **Permissions & events > Account permissions > Email addresses**: read-only. Supabase's GitHub sign-in reads the
   account's email address through the App; without it every GitHub sign-in fails.
4. **Permissions & events > Organization permissions > Members**: read-only. Then subscribe to the **Member**,
   **Membership**, **Team** and **Team add** events, which GitHub offers only with that permission.
5. **General > Post installation > Setup URL**: `https://app.sofact.dev/github/installed` (`https://<web
   host>/github/installed`). After an install or a change of the App's repositories, GitHub sends the person there, and
   fact takes them back to the page whose link they followed, or to Home after a change made on GitHub.
6. **General > Post installation > Redirect on update**: on. Adding a repository to an account that already has the App
   installed is an *update*: without the redirect, fact's **Install the GitHub App on it** link would leave the person
   on GitHub.
7. Check that the App is installed on every repository the projects use.

Changing a permission asks each installation to accept it again, on the App's **Install App** page.

The access events tell fact that a collaborator or a team changed on a repository, and fact reads that person's role
again at once. The role itself needs only **Repository permissions > Metadata**, which every App has. A repository owned
by a personal account has no teams, and still sends the Member event.

### Check the webhook

**Advanced > Recent Deliveries** shows the ping answered `202` once `api` is up. A delivery whose signature does not
match is refused (401).

GitHub does not redeliver a failed delivery by itself: **Recent Deliveries** redelivers one, with the same delivery id.
One the API never received, or failed to handle (`webhook_failed` in its log), is handled again; one already handled
does nothing.

A lost delivery loses nothing: the task sync and the runs' polls recover it, and a `.fact/` change is found within
`worker.config_fallback_seconds` (300).

### Check the access permissions

1. On **Permissions & events**, **Members** reads `Read-only` and Member, Membership, Team and Team add are ticked.
2. Each installation (**Install App**, the gear) shows no pending permission request.
3. Add yourself as a collaborator to a test repository, or change your role. **Recent Deliveries** lists a `member`
   delivery answered `202`, and the `api` log shows `webhook_access` with your user in `resolved`.

A missing permission shows as `access_permission_missing`, an error saying what to grant, in the `api` or `foreman` log.
The person's role then stays unresolved, never granted.

A `member` or `admin` role not read again within `access.max_age` (6 h) stops counting. The task sync reads again every
role older than `access.ttl` (15 min), so it corrects a lost delivery at its next pass.

## Cloudflare

### DNS

In **sofact.dev > DNS > Records**:

| Name | Record | Target | Proxy |
| --- | --- | --- | --- |
| `app` | CNAME | What Railway shows for the `api` service's `app.sofact.dev` domain | Proxied |
| `api` | CNAME | What Railway shows for its `api.sofact.dev` domain (the same) | Proxied |
| `temporal` | CNAME | The `temporal` service's TCP proxy host ([Connect a runner](connect-a-runner.md#once-for-the-factory)) | DNS only: Cloudflare's proxy does not pass raw TCP |

Add the `TXT` records Railway asks for to verify `app` and `api`.

Set **SSL/TLS > Overview** to **Full (strict)**: Railway serves its own certificates.

Turn off **Security > Settings > Browser Integrity Check** and **Security > Bots > Bot Fight Mode** for the zone. Both
answer `403` (error 1010) to clients that are not browsers: the runners, the GitHub App's deliveries and your `curl`
commands.

Both hosts reach the same `api` service. Browsers use `app.sofact.dev`; the webhook, the runners, CI and the health
check use `api.sofact.dev`. `app.sofact.dev` answers those clients too, so one still set to it keeps working.

### Rate limit

One rule under **Security > Security rules > Rate limiting rules**, `fact public reads`, blocks an address for 10
seconds past 200 requests in 10 seconds. It matches:

```
(http.request.uri.path contains "/api/v1/projects/") or (http.request.uri.path contains "/stages/") or (http.request.uri.path eq "/api/v1/stream")
```

- It counts everyone, signed in or not: the Free plan's one rule sees the path and the address only. A person opening
  pages as fast as they load stays well under it; a script that reads in bulk must pace itself.
- It leaves out the webhook, `/api/v1/runner/` and `/api/v1/runs/<id>`, which runners call all through a run. Widening
  it to `/api/v1/` would refuse their calls.
- Blocking starts a few seconds after the limit is passed, so a short burst gets through.

### Static files

Cloudflare keeps the UI's static files, `/brand/*.png` included, past a deploy. After a deploy that fixes an image,
purge them in **Caching > Configuration > Purge Cache**.

### Temporal's UI behind Access

`temporal-admin.sofact.dev` is for factory admins only. It is reached through a Cloudflare Tunnel to `temporal-ui`,
guarded by Cloudflare Access.

1. **Create the Tunnel.** In Cloudflare Zero Trust, **Networks > Tunnels > Create a tunnel**, choose **Cloudflared** and
   name it `fact-temporal-ui`. Skip the install step: Railway runs the connector.
2. **Give `cloudflared` its token.** Copy the token the install step shows (the string after `--token`) into the
   `cloudflared` service's `TUNNEL_TOKEN` on Railway, under **Variables** or with `railway variables --service
   cloudflared --set "TUNNEL_TOKEN=<token>"`. The service redeploys, and the tunnel shows **Healthy**.
3. **Delete any older `temporal-admin` DNS record.** One pointing at a Railway domain no service holds answers
   `Application not found`.
4. **Add the public hostname.** On the tunnel, **Public Hostname > Add a public hostname**: subdomain `temporal-admin`,
   domain `sofact.dev`, service `HTTP`, URL `temporal-ui.railway.internal:8080`. Cloudflare creates the proxied CNAME
   itself.
5. **Guard it with Access.** **Access > Applications > Add an application > Self-hosted**, domain
   `temporal-admin.sofact.dev`, with an **Allow** policy whose rule is **Emails** listing the factory admins' addresses.
   Login methods: GitHub or the **One-time PIN**.
6. **Check it.** In a private window, `https://temporal-admin.sofact.dev` asks you to sign in with Access, and refuses
   an address outside the policy. `curl -sI https://temporal-admin.sofact.dev` answers a redirect to
   `<team>.cloudflareaccess.com`, never the UI. Signed in as an admin, the UI lists the `default` namespace.

A run's page offers **Open in Temporal** to factory admins alone, as `fact.production.yaml` sets `temporal.ui_url` to
this address. fact never posts a Temporal link: every run link it posts goes to the run's page under `ui.url`,
`https://app.sofact.dev`, and without `ui.url` it posts none.
