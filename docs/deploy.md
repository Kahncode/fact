# Deploying fact

How to set up a hosted factory (`docs/spec/19-cloud.md`). The deployment is put together by hand for now; each part
gets its section here as it is built. Today this covers sign-in and GitHub's webhooks.

## Sign-in: Supabase Auth

People sign in to the hosted UI with Supabase Auth, with GitHub or an email link. The UI sends the Supabase access
token once to `POST /api/v1/auth/session`; the API verifies it against the project's JWKS (signature, issuer
`https://<ref>.supabase.co/auth/v1`, audience `authenticated`, expiry) and sets its own session cookie, which every later
call and stream uses. Signing out (the header's **Sign out**) clears that cookie and ends the Supabase session.

**Accounts are created only on the Supabase dashboard.** Sign-ups are off, so the accounts that exist are the
allowlist; the UI never creates one (the email link is sent with `shouldCreateUser: false`).

### 1. Signing keys

fact accepts only asymmetrically signed JWTs (`ES256` or `RS256`), verified with the public keys Supabase publishes at
`https://<ref>.supabase.co/auth/v1/.well-known/jwks.json`; it never holds a shared JWT secret.

- Supabase dashboard, **Project Settings > JWT Keys**: if the project still signs with the legacy shared secret,
  create an asymmetric signing key (ECC P-256 recommended), wait until the JWKS lists it, then rotate to it.

### 2. Turn sign-ups off

- **Authentication > Sign In / Providers**: turn off **Allow new users to sign up**. Keep **Confirm email** on.
- **Email** provider: enabled (it sends the sign-in links).
- **GitHub** provider: enabled, with a GitHub OAuth App's client ID and secret. In that OAuth App (GitHub, Settings >
  Developer settings > OAuth Apps), set the **Authorization callback URL** to
  `https://<ref>.supabase.co/auth/v1/callback`. With sign-ups off, a GitHub sign-in only works for an account that
  already exists with the same email address.
- **Authentication > URL Configuration**: **Site URL** `https://app.sofact.dev` (the UI's origin), and add
  `https://app.sofact.dev/login**` to the **Redirect URLs**, since the login page sends Supabase back to itself.

### 3. Email through Resend's SMTP

Supabase's built-in email is rate-limited and for testing only, so its emails go through Resend:

- In Resend, verify the sending domain (`sofact.dev`: the DNS records it lists) and create an API key with
  **Sending access** only.
- Supabase, **Authentication > Emails > SMTP Settings**: enable custom SMTP with host `smtp.resend.com`, port `465`,
  username `resend`, password the Resend API key, sender address such as `no-reply@sofact.dev` and sender name `fact`.
- Optionally edit the **Magic Link** template under **Authentication > Emails > Templates**.

### 4. Create accounts

- **Authentication > Users > Add user > Send invitation** (or **Create new user** with **Auto Confirm User**): enter
  the person's email address. In M5 every account is an admin.
- They sign in at `https://app.sofact.dev/login` with an email link to that address, or with GitHub if their GitHub
  account's email is the same.
- To remove someone, delete the user there. A session cookie the API already set stays valid until it expires (30
  days), or until `FACT_SESSION_SECRET` is rotated, which signs everyone out.

### 5. Configure fact

The API (Railway service variables):

| Variable | Value |
| --- | --- |
| `FACT_SUPABASE__URL` | `https://<ref>.supabase.co`; the JWKS URL and the issuer derive from it |
| `FACT_SESSION_SECRET` | a long random value (`python -c "import secrets; print(secrets.token_urlsafe(48))"`); it signs the session cookie, and the API refuses to start with `FACT_SUPABASE__URL` but without it |
| `FACT_SUPABASE__AUDIENCE` | optional, default `authenticated` |

The UI, at build time (`pnpm build` in `web/`; both are public values):

| Variable | Value |
| --- | --- |
| `VITE_SUPABASE_URL` | `https://<ref>.supabase.co` |
| `VITE_SUPABASE_PUBLISHABLE_KEY` | the project's publishable (or legacy `anon`) key, **Project Settings > API Keys** |

A UI built without them has no Supabase sign-in: its login page asks for the one-time link `fact dev` prints, as in
local dev, which needs no Supabase at all.

## Artifacts: Supabase Storage

Hosted, logs and transcripts are kept in Supabase Storage through its S3 API (`docs/spec/19-cloud.md`, Credentials
stay where they belong). Runners never get these keys: they upload and download through presigned URLs the API issues
for their own runs.

1. In the Supabase dashboard, **Storage > New bucket**: `artifacts`, private.
2. **Storage > Settings > S3 Connection**: copy the endpoint and region, and create an **S3 access key**.
3. Set, on the API only:

| Variable | Value |
| --- | --- |
| `FACT_ARTIFACT_STORE__S3__ENDPOINT_URL` | `https://<ref>.supabase.co/storage/v1/s3` |
| `FACT_ARTIFACT_STORE__S3__REGION` | the project's region, such as `eu-central-1` |
| `FACT_ARTIFACT_STORE__S3__BUCKET` | `artifacts` |
| `FACT_ARTIFACT_STORE__S3__ACCESS_KEY_ID` | the access key id |
| `FACT_ARTIFACT_STORE__S3__SECRET_ACCESS_KEY` | its secret |

Without them the API keeps artifacts in `<data_dir>/artifacts`, as `fact dev` does. Existing artifacts are not moved.

## GitHub webhooks

Hosted, the GitHub App's deliveries keep the task mirror current and wake waiting runs (`docs/spec/19-cloud.md`,
Webhooks); GitHub stays the state, and the task sync and the runs' polls stay as slow fallbacks.

1. In the App's settings (**Settings > Developer settings > GitHub Apps > the App > General**), turn **Webhook** on:
   URL `https://<host>/api/v1/github/webhook`, a long random **Secret**
   (`python -c "import secrets; print(secrets.token_urlsafe(32))"`), and keep the events of
   `docs/spec/12-integrations.md` (GitHub App) subscribed.
2. Set, on the API and on the control worker (both read `github_webhooks`: the API to accept deliveries, the runs it
   starts to poll at the fallback intervals):

| Variable | Value |
| --- | --- |
| `FACT_GITHUB_WEBHOOKS` | `true` |
| `FACT_GITHUB_WEBHOOK_SECRET` | the App's webhook secret (the API only); a delivery whose signature does not match is refused (401) |

While `FACT_GITHUB_WEBHOOKS` is off (local dev), the route refuses every delivery and runs poll as before. GitHub does
not redeliver a failed delivery by itself: **Advanced > Recent Deliveries** in the App's settings redelivers one with
the same delivery id. A delivery the API never received, or one whose handling failed (GitHub or Temporal was down:
the API forgets its id, `webhook_failed` in its log), is handled again; one already handled does nothing. The task sync
prunes the delivery ids older than 30 days.
