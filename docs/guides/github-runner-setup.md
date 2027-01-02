# GitHub runner setup

How to run a project's fact runs on GitHub-hosted runners, one Actions job per run, instead of a machine of yours. For
public repositories only. How it works is in [GitHub runners](../as-built/github-runners.md).

## Adding the workflow to a project

1. Copy `worker/src/fact/worker/templates/fact-runner.yaml` to `.github/workflows/fact-runner.yaml` in the project's
   home repository, on its default branch. If the `github` pool sets another `workflow`, use that file name. Keep its
   `run-name`: fact finds the job it started by it.
2. In the repository, under **Settings > Secrets and variables > Actions > Variables**, set the variables it reads. None
   is a secret.

   | Variable | Value |
   | --- | --- |
   | `FACT_API_URL` | The factory API's URL, reachable from GitHub |
   | `FACT_TEMPORAL_ADDRESS` | The factory's Temporal frontend, `host:port`, reachable from GitHub |
   | `FACT_REPOSITORY` | Optional: where fact is installed from (default `Kahncode/fact`) |
   | `FACT_ENV` | Optional: the factory settings overlay to read (default `production`) |

3. Under **Secrets**, set each secret the project's harnesses and scripts reference (`secret("NAME")` in
   `.fact/workflows/`), and what the harnesses fact ships sign in with: for Claude Code `CLAUDE_CODE_OAUTH_TOKEN`, made
   with `claude setup-token`, or `ANTHROPIC_API_KEY`; for Codex `CODEX_API_KEY`. A step that needs a secret that is not
   set pauses the pool: set it, then **Resume** the pool.
4. Give the GitHub App **Actions: Read and write** on the repository, so fact can start and cancel the job.
5. In the project's `.fact/project.yaml`, declare a pool with `type: github` and `max_concurrent_runs` (required: how
   many jobs run at once, well below your account's limit, which the project's CI shares) under `pools`, with a higher
   `priority` than the project's other pools, and merge it on the default branch. The next run starts a job. With a
   lower priority, a job starts only while no other pool can take the run.

To check that the App and the workflow are in place, call `POST /api/v1/projects/{project}/github/check` and read its
`runner` field.

To go back, give another pool the highest `priority`, such as one served by your machine, or remove the `github` pool.
The next run starts there.

## What to know

fact's own credentials are never Actions secrets: the job gets its run's from the fact API, in exchange for its GitHub
identity token. Its only permissions are `id-token: write` for that, and `contents: read`.

The workflow passes every Actions secret of the repository to the job, which gives each only to the command that
references it.

The Actions log of a public repository is public, so the job prints only the run id, step names, outcomes and exit codes
there. The full log is on the run's page.

GitHub ends a job after 6 hours. fact starts no step in the last 30 minutes (the pool's `job_deadline_margin`), and the
run ends `needs_human`.

fact alone starts this workflow, once per run. Never start it by hand.
