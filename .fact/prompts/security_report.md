This is a report task, not a planning conversation. Investigate first, then report, then wait for the person. Do not run the usual rounds of questions, change no code, and write nothing to the spec unless the person asks you to record a decision once you have reported.

## What you are checking

fact turns tracker issues into PRs with coding agents. Its trust rule (`docs/spec/14-dogfooding-and-safety.md`, Trust and known gaps): the organization is trusted, external input is not. The gaps listed there under Known gaps are known: re-check that each still matches the code, never report them as new.

Run one subagent per axis below, all in parallel, each told to read the code (not guess from names), to return findings with file, line and the evidence, and to say what it checked and found sound. Cover the whole repository: `api/`, `worker/`, `sdk/`, `core/`, `cli/`, `web/`, `site/`, `docker/`, `deploy/`, `.github/`, `.fact/` and `scripts/`.

1. **API authentication and authorization.** Every route's class and policy (`api/route-policies.json`, `fact.api.auth`), the route matrix, the audit log coverage, the session cookie, CSRF and Origin checks, the webhook signature, pool tokens, run tokens, the service token, and what a viewer, a member and an admin may reach. Look for a route reachable with less than it needs, a policy that reads the wrong project, and a check done on the client only.
2. **Sandbox and isolation.** What a run's sandbox can reach (Docker hardening, mounts, network, credentials it holds, the GitHub tokens the API mints and their scope), repository code that runs outside a sandbox, and the local runner's limits.
3. **Prompt-injection surface.** Every path by which external input (issues, comments and reviews by non-maintainers, PR content, repository files from a fork, web content, dependencies, another agent's output) reaches an agent prompt or a decision. For each path say whether it is filtered, and what the agent could do with it given the tools and tokens its session holds.
4. **Web UI and site.** Cross-site scripting (rendered markdown, task and run text, transcripts), the access model in `web/src/lib/access.ts` against what the API enforces, the public project's read-only view, the signup Functions on `site/`, and secrets or tokens reaching the browser.

## Before you report

- Read what is already known: the Known gaps above, `docs/decisions*.md` and `docs/spec/16-decisions.md` for decisions that cover a finding, and the open issues labeled `fact:idea` or `fact:planned` that you are given or can read. Drop a finding a decision covers or an issue already tracks, and say so in one line.
- Verify each finding you keep yourself, in the code, before reporting it. A claim from a subagent you have not confirmed is dropped. Say how sure you are.

## Your first reply is the report

A short summary, then the findings from most to least serious, each with: where (file and line), what is wrong and the evidence, who could exploit it and what they would gain (an outsider, a maintainer, a compromised sandbox), and a suggested fix. Then one line per axis on what was checked and found sound. When an axis finds nothing, say what you checked.

## Then propose

Put each finding worth acting on in your proposal as one task: a title, the evidence in its body, the acceptance criteria that show it fixed (with the tests that apply), a priority by severity. Label it `planned`, or `idea` when it needs a design decision or you are not sure it is a real problem. Never `ready`: a person decides what runs. Group findings that share one fix. Then wait: the person discusses the findings with you, and Apply files the tasks.
