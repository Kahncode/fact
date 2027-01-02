# Codex subscription sign-in on a runner

What Codex offers for signing in with a ChatGPT plan on a machine nobody watches, as of December 2026. Read for [A
subscription or an API key](../spec/harnesses.md#a-subscription-or-an-api-key).

- Codex has no equivalent of `claude setup-token`: no long-lived token printed for a headless machine.
- A ChatGPT sign-in is cached in `~/.codex/auth.json` (or the OS credential store), holding access and refresh tokens.
  OpenAI says to guard it like a password.
- On a headless machine, OpenAI's guidance is `codex login --device-auth` (device code, which a ChatGPT workspace admin
  can turn off), or signing in where a browser is and copying `auth.json` over.
- For trusted CI runners, OpenAI documents letting Codex refresh `auth.json` during a job and keeping the refreshed file
  for the next one. A copy that is not written back goes stale once its refresh token is used.
- A secondary source reports short session lifetimes (tokens expiring in hours) and sign-in alerts when `auth.json` is
  copied between machines.
- An API key (`codex login --with-api-key`, or the key in the environment) bills per token and is OpenAI's
  recommendation for CI.

What this means for fact: a Codex subscription is a file the CLI rewrites, not a variable, so sessions that run at once
on one machine share it, and each refresh must reach the machine's copy.

Sources: [Codex authentication](https://developers.openai.com/codex/auth),
[openai/codex#9253](https://github.com/openai/codex/issues/9253), [Codex CLI authentication
flows](https://codex.danielvaughan.com/2026/04/01/codex-cli-authentication-flows-credential-management/).

## What the Codex source does

From `openai/codex` at `52baeae` (2026-12-23), paths under `codex-rs/`.

- **The file.** `$CODEX_HOME/auth.json` holds `auth_mode`, `OPENAI_API_KEY` and `tokens` (`id_token`, `access_token`, a
  JWT, `refresh_token`, `account_id`), plus `last_refresh` (`login/src/auth/storage.rs`, `login/src/token_data.rs`).
  `cli_auth_credentials_store` picks `file` (the default), `keyring`, `auto` or `ephemeral`. The file is replaced
  atomically, mode 0600.
- **When it refreshes.** Before use, when the access token's `exp` is within 5 minutes, or when it has no `exp` and
  `last_refresh` is over 8 days old. On a 401 it first reloads the file from disk, then refreshes once
  (`login/src/auth/manager.rs`). The call is `POST https://auth.openai.com/oauth/token` with `grant_type=refresh_token`,
  and the new tokens are written back.
- **Rotation.** A new `refresh_token` in the answer replaces the stored one. `refresh_token_reused`,
  `refresh_token_expired`, `refresh_token_invalidated` and `invalid_grant` are permanent ("Please log out and sign in
  again"), cached for that credential unless the file on disk has changed since.
- **Several processes on one file.** A commit takes `auth.json.lock` beside the file (5 s timeout) and compares and
  swaps, so a refresh never overwrites a newer file. A symlinked `auth.json` is followed and the lock sits beside its
  target, so homes that link one file share its lock; hard links are refused. The lock is not held during the network
  call, and a process reloads the file before it refreshes, skipping the refresh when the file changed. Two processes
  that both reloaded before either committed still send the same refresh token, and the second gets
  `refresh_token_reused`.
- **Separate copies.** Nothing coordinates them: the first refresh rotates the token and every other copy fails at its
  next refresh. OpenAI's CI/CD page: one `auth.json` per runner, never shared across concurrent jobs.
- **Tokens by variable.** `CODEX_ACCESS_TOKEN` and `codex login --with-access-token` take a personal access token
  (`at-`, ChatGPT Enterprise only, granted by an admin, 7 to 90 days) or an agent identity, not a ChatGPT login. An
  access-token-only mode (`chatgptAuthTokens`) exists, never refreshed by Codex: it relies on an external provider that
  only the app-server integration wires in.
- **Commands.** `codex login --device-auth` (beta, enabled in ChatGPT's security settings) and `codex login status`
  exist.
- **Not settled by the source.** The access and refresh tokens' lifetimes, whether the server allows any grace for a
  reused refresh token, and whether `codex exec` can use an external token provider.
