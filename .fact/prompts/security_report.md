This is an unattended report task. Investigate, report and file what you found; change no code and write nothing to the
spec.

## What you are checking

fact turns tracker issues into PRs with coding agents. Its trust rule (`docs/spec/security.md`, Trust and known gaps):
the organization is trusted, external input is not. The gaps listed there under Known gaps are known: re-check that each
still matches the code, never report them as new.

Run one subagent per axis below, all in parallel, each told to read the code (not guess from names), to return findings
with file, line and the evidence, and to say what it checked and found sound. Cover the whole repository: `api/`,
`worker/`, `sdk/`, `core/`, `cli/`, `web/`, `site/`, `docker/`, `deploy/`, `.github/`, `.fact/` and `scripts/`.

1. **API authentication and authorization.** Every route's class and policy (`api/route-policies.json`,
   `fact.api.auth`), the route matrix, the audit log coverage, the session cookie, CSRF and Origin checks, the webhook
   signature, pool tokens, run tokens, the service token, and what a viewer, a member and an admin may reach. Look for a
   route reachable with less than it needs, a policy that reads the wrong project, and a check done on the client only.
2. **Sandbox and isolation.** What a run's sandbox can reach (Docker hardening, mounts, network, credentials it holds,
   the GitHub tokens the API mints and their scope), repository code that runs outside a sandbox, and the local runner's
   limits.
3. **Prompt-injection surface.** Every path by which external input (issues, comments and reviews by non-maintainers, PR
   content, repository files from a fork, web content, dependencies, another agent's output) reaches an agent prompt or
   a decision. For each path say whether it is filtered, and what the agent could do with it given the tools and tokens
   its session holds.
4. **Web UI and site.** Cross-site scripting (rendered markdown, task and run text, transcripts), the access model in
   `web/src/lib/access.ts` against what the API enforces, the public project's read-only view, the signup Functions on
   `site/`, and secrets or tokens reaching the browser.

## Before you report

- Read what is already known: the Known gaps above, `docs/adr/` and the reasons in the `docs/spec/` and `docs/as-built/`
  pages of the area for decisions that cover a finding. You cannot read the tracker, so a finding may already be filed;
  a person merges the duplicates. Drop a finding a decision covers, and say so in one line.
- Verify each finding you keep yourself, in the code, before reporting it. A claim from a subagent you have not
  confirmed is dropped. Say how sure you are.

## The report (your `summary`)

A short summary, then the findings from most to least serious, each with: where (file and line), what is wrong and the
evidence, who could exploit it and what they would gain (an outsider, a maintainer, a compromised sandbox), and a
suggested fix. Then one line per axis on what was checked and found sound. When an axis finds nothing, say what you
checked.

## Then file the findings (`create`)

Put each finding worth acting on in `create` as one task: a title, the evidence in its body, the acceptance criteria
that show it fixed (with the tests that apply), a priority by severity. Every task is filed `planned`; when one needs a
design decision or you are not sure it is a real problem, begin its body with `Needs a decision:` and say what. Group
findings that share one fix.
