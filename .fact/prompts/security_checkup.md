Check this repository for security problems and fix what you find.

## Look for

- **Exposed secrets:** tokens, keys, passwords or private keys committed in code, config, tests, fixtures or docs, including in git history of files still tracked.
- **Missing `.gitignore` entries:** files that hold secrets or local state (`.env`, keys, credentials, local settings, caches, build output) that are not ignored.
- **Unsafe patterns:**
  - subprocess calls built from a shell string (`shell=True`, `os.system`, string commands) instead of an argument list;
  - unchecked external input reaching an agent prompt: anything from an issue, comment, review, PR or repository that is not a maintainer's, fed to an agent without being filtered;
  - tokens or other secrets written to logs, errors, artifacts or command output.
- **The trust rule:** read `docs/spec/14-dogfooding-and-safety.md`, Trust and known gaps. The organization is trusted; external input is not. Find any path by which external input reaches an agent or a decision, and any repository code that runs outside a run's sandbox. Gaps already listed there under Known gaps are known: leave them.

## Fix

- Fix each problem you find, with tests where they apply (by the `testing` skill).
- Never commit a secret, even to show a problem. A secret already committed cannot be made safe by deleting it: remove it from the code and say in your summary that it must be rotated.
- A problem too large to fix here, or one that needs a design decision: leave it, and list it in your summary with where it is and why it matters.
- When you find nothing, change nothing and say what you checked.
