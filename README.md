# fact

fact is a software factory: a service that turns tracker issues into reviewed GitHub PRs using coding agents, with
Temporal running every workflow durably. It is for developers who would rather steer the work than type it, on any
GitHub project, including one that spans several repositories.

You write an issue and mark it ready. fact runs your project's workflow on it: an agent implements it in a sandbox,
checks and a second agent review the change, and a PR opens. You are asked only when something needs you. Every step can
be inspected: its logs, the agent's transcript, its time and its cost.

fact builds itself, on this repository. It is before version 1.0: expect breaking changes and database resets.

## Run it locally

You need:

- [uv](https://docs.astral.sh/uv/), which installs Python
- [git LFS](https://git-lfs.com)
- Node.js 22 or later, with pnpm (`corepack enable`)
- the [Temporal CLI](https://docs.temporal.io/cli#install), with `temporal` on your PATH
- Docker, running: agents work in containers

Then, in a clone of this repository:

```
uv run python scripts/setup.py
uv run fact dev
```

`fact dev` starts Temporal, the API, the workers and the web UI, and prints the UI's address (http://localhost:5173).
Ctrl-C stops them all.

To let it work on a repository, fact needs two credentials in a `.env` file, copied from `.env.example`:

- a GitHub App of yours, which reads issues and opens PRs: [how to create
  it](docs/guides/development.md#github-app-for-development)
- `CLAUDE_CODE_OAUTH_TOKEN`, from `claude setup-token`, which the agents use

## Your first task

1. In the UI, choose **New project** and pick a repository your GitHub App can reach. fact looks at the repository and
   opens a PR with its settings, a `.fact/` folder. Merge it.
2. Connect a runner when the project asks for one. A runner is the machine that does the work, and it can be this one.
3. Open an issue on the repository: what you want, and a checklist of acceptance criteria.
4. Find it in the project's Tasks tab, choose **Mark ready**, then **Run now**.

Follow the run on its page. When something needs you, it is in the Inbox.

After that, fact starts every ready task by itself, in order of priority.

## Make it yours

A project's workflow is Python code in its `.fact/` folder. It can use fact's own workflow as it is, change a prompt, or
replace the whole process. `.fact/` in this repository is the one fact uses on itself.

## Learn more

- [The documentation](docs/README.md): the design, how the code works, and the guides
- [Dogfooding](docs/guides/dogfooding.md): pinning a version and running fact on its own tasks
- [Deploy](docs/guides/deploy.md): hosting it on Railway and Supabase
- [Development](docs/guides/development.md), and [`AGENTS.md`](AGENTS.md) for the rules every change follows
