# Glossary

The words fact uses, in its code, its UI and its docs. How a thing behaves is on the page linked or in the
[index](README.md); how to name a new one is in the [naming guide](../guides/naming.md).

## Terms

### Projects and configuration

- **Project**: one product fact works on, with its repositories, workflows and config.
- **Repository**: one GitHub repository of a project. Every branch, PR and CI run belongs to one.
- **Home repository**: the repository that holds a project's `.fact/` folder.
- **Confirmed repository**: one a project admin who administers it on GitHub has confirmed for the project. Only a
  confirmed repository gets a run's tokens.
- **Onboarding**: the state of a project from the moment a person adds it until its home's default branch holds a valid
  `.fact/`, when it goes *live* (`active`). Nothing of it is loaded or scheduled meanwhile.
- **Project registry**: the list of projects a factory serves, with their home repositories. It is data in the database.
- **Project config**: what a project decides about how its tasks run, in `.fact/` in its home repository ([project
  config](project-config.md)).
- **Base**: a `.fact/` tree that a project's own is laid over (`extends`).
- **Stock**: fact's own `.fact/`, offered as a base.
- **Factory settings**: what a deployment of fact decides (its machine, processes and scheduler policy), in `fact.yaml`.
- **Your agent**: the coding agent a person runs in their own checkout. fact gives it prompts and docs, and never runs
  it. Not one of fact's agents, which run in a sandbox on a runner.
- **Built-in workflow**: a workflow that ships with fact and runs on any project, on the project's runner and at its
  cost: `analyze` and `fire_schedule` ([project config](project-config.md#built-in-workflows)).
- **Project hook**: project code the factory calls outside a run to ask the project a decision. The first is `route`.
- **Organization**: the owner of projects. There is one, `default`, until organizations have config of their own.
- **Organization config**: what an organization would decide for all its projects. It is in the [backlog](backlog.md).
- **System name**: a name starting with `_`, which only the system gives.

### People and access

- **User**: a person's account.
- **API token**: the secret a person's program calls the API with, as that person. Never "API key", which is a model
  provider's.
- **Role**: what a person is on a project: `viewer`, `member` or `admin`, derived from their GitHub permission on the
  home repository ([access](access.md)).
- **Viewer**: whoever makes a request: a signed-in person, a runner, the service, a webhook or an anonymous visitor. It
  is also a role's name; context tells them apart.
- **Project access**: the stored rows of people's roles, which every access check reads.
- **Factory admin**: a person flagged on their account who reaches every project, and is listed on none where they have
  no role.
- **Public project**: one anyone reads, signed in or not. A project is *private* by default.
- **Audit entry**: the record of one action a person took, appended and never changed.
- **Maintainer**: a person with `write`, `maintain` or `admin` permission on a repository. Only maintainers' reviews and
  comments count.
- **Trusted side**: a project's maintainers, the code they merged and the project's config.
- **External**: everything else: what non-maintainers write, dependencies, web content, and whatever an agent made of
  them.

### Tasks

- **Task**: an issue or an internal task that fact may run.
- **Task key**: a task's name across sources: `gh:<owner>/<repo>#<n>` or `fact:<project>/<name>`.
- **Task source**: where a project's tasks come from: its one tracker, or a source its config declares, such as
  schedules.
- **Tracker**: GitHub Issues or Linear, where people write tasks.
- **Internal task**: a task whose source is fact itself, so fact's database is its truth: a scheduled task, or one fact
  created, such as an AI edit's.
- **Scheduled task**: an internal task declared in project config with a schedule and a workflow. It never appears in
  the tracker and is never closed.
- **Schedule**: the cron line of a scheduled task. It is not the scheduler.
- **Due**: said of a scheduled task whose schedule has fired and whose run has not started. It is due or not, never due
  twice.
- **Off**: said of a scheduled task that ignores its fires, until a person turns it *on*.
- **Sanity report**: a scheduled task of fact's own project that checks a hosted provider's usage and costs (Supabase,
  Railway), a script first and an agent only on a finding, and files one idea per cause:
  [telemetry](telemetry.md#sanity-reports).
- **Scheduler**: what picks the next ready task of a pool ([scheduling](scheduling.md)).
- **Status**: where a task stands in the tracker's workflow, for people. fact moves it and never reads it to decide
  anything.
- **State**: the one chain the UI shows: idea, planned, ready, running, paused, needs you, in review, then done or
  dropped ([ui-tasks](ui-tasks.md)).
- **Idea**: a task that needs a planning session before it can be ready.
- **Priority**: `urgent`, `high`, `medium` or `low`; a task without one is `medium`.
- **Parent issue**: an issue with sub-issues, which are its dependencies.
- **Work type**: an issue's `type:*` label other than `type:epic` and `type:human`, such as `type:feature`. A parent
  that has one has work of its own.
- **Epic**: a parent that holds a plan of work, labeled `type:epic` for people. fact ignores the label.
- **Complexity**: a task's level, `trivial`, `standard` or `complex`, which a project's `route` hook may use.
- **Hold**: what keeps a ready task from starting. One only a person can lift is the label `fact:needs-human`.
- **Follow-up**: work an agent leaves for later. A run files its follow-ups as one idea.
- **Human task**: a task only a person can do, such as turning on a repository setting, labeled `type:human`. fact never
  runs it ([planning](planning.md#human-tasks)).
- **Human action (of a run)**: a step a run's agent reports that a person must take for the task's result to work. Each
  becomes a human task. A step the run itself cannot go past is a gate.
- **Dropped**: said of a task closed without being done: not planned, or a duplicate.
- **Task mirror**: fact's copy of its projects' tasks as last read from the tracker. It is a cache, never the truth.
- **Task sync**: the reading that keeps the mirror current. It never starts a run.
- **Foreman**: the always-on service that does what fact must do without being asked: it runs the sync, closes and
  restarts runs, and starts the next ones ([task mirror](task-mirror.md#the-foreman)). It is plain code, not an agent,
  and talks to no one. Not the scheduler, which picks the next task and which the API calls too.

### Workflows and versions

- **Workflow type**: a workflow a project defines, made of steps.
- **Stage**: a named place in a workflow's graph. It is the same stage in every version where its id is.
- **Stage manifest**: a workflow's stages and the edges between them, derived from its stage declarations, which the UI
  draws.
- **Main path**: the stages a run goes through when every step passes the first time. The run graph draws it as its rows
  ([ui-runs](ui-runs.md#run-graph)).
- **Alternative path**: stages a run takes only on a failure or a condition, such as addressing a review, fixing CI or
  replying to a reviewer. It leaves the main path at one stage and returns to it or ends the run.
- **Step library**: the step types fact provides, in `fact.sdk`.
- **Step type**: a reusable building block of a workflow, such as `Agent`, `Checks` or `ChangeSet`, from the step
  library or a project's own.
- **Slot (of a step)**: a named part of a composite step that a project can replace.
- **Lifecycle steps**: the steps the framework adds to every run, whatever its workflow.
- **Config version**: the hash of a project's `.fact/` tree, its base's included.
- **Workflow version**: the shape of a workflow type's stage graph, numbered v1, v2 and so on ([workflow
  versions](workflow-versions.md)).
- **Worker generation**: a pinned version of fact with the workers that serve it, which serve the runs pinned to it
  until they end.
- **Pinned**: said of a run, which finishes on the version it started on.
- **Upgrade**: moving a running factory to a new pinned version, by adding a worker generation.
- **Breaking upgrade**: one the previous generation cannot run beside, so it stops the open runs and starts their tasks
  again.

### Runs

- **Run**: one execution of a workflow for one task. A task has at most one active work run and one active planning run
  ([runs](runs.md)).
- **Work run**: any run of a task but a [planning run](#interactive-sessions): one that does the task.
- **Started by**: a person or the scheduler.
- **Step**: one execution of a step type in a run, per attempt.
- **Executor**: what runs a step: `agent`, `shell`, `github`, `gate` or `notify`. It is not the step type, since one
  step type can record steps of several executors.
- **Outcome**: how a step or a run ended ([runs](runs.md)).
- **Output**: something a run produced: a change set, tasks, a deployment.
- **Checkpoint**: a push of a run's task branch at the end of a step that writes.
- **Handoff note**: what a run leaves for the task's next run.
- **Stopped**: said of a run a person ended where it was. It is never restarted, and a new run of the task resumes from
  its note.
- **Paused (run)**: said of a run that stopped going on until capacity comes back: its pools or its harnesses paused, no
  runner connected, its project's daily budget spent, or its machine disconnected ([runs](runs.md#a-paused-run)). A run
  finishing its step in a paused pool is still running.
- **Slot (of a pool)**: a run's permission to use compute. A run in a long wait holds none.
- **Slots (of a runner)**: how many runs its machine takes at once, shared by every pool it serves.
- **Concurrent**: said of a run that is queued or running. A run waiting on a person is not.
- **Queue entry**: a request for a slot: a run whose wait ended with work to do, or a ready task. It is read by a query
  and never stored.
- **Dry run**: a run from a base commit that touches neither GitHub, nor the tracker, nor a person.

### Changes and reviews

- **Change set**: the PRs a run produces, one per repository it changed.
- **Classify**: the step that decides whether a change set needs a person's review.
- **Approved**: said of a PR whose latest review by a maintainer, during the run, approves it.
- **Reviewed merge**: fact merging an approved PR.
- **Auto merged**: said of a change set fact merged with no person's review.
- **Human review**: said of a merged change set a maintainer approved, or a person merged.
- **Review round**: one review that asks for something, handled as a whole.

### Asking a person

- **Gate**: a step that waits for a person.
- **Human need**: what a gate needs: an action, an instruction or a retry.
- **Question**: what a blocked agent needs to know from a person.
- **Instruction**: text a person gives a task's agents: to the run going, or to the task's next run when none is
  ([asking a person](asking-a-person.md)).
- **Reason**: why a person stopped a run. It explains, and reaches the next run in the handoff note.
- **Notification**: a message fact sends because something needs a person or is worth checking. Routine progress never
  notifies.
- **Read**: said of a notification a person has seen.
- **Resolved**: said of a notification whose request no longer applies. fact resolves it, never a person.
- **Inbox**: the list of unresolved notifications.

### Interactive sessions

- **Interactive session**: a step in which a person and an agent converse, turn by turn, until its outcome is agreed.
- **Chat**: the UI's word for an interactive session a person talks to, such as a planning session, an AI edit or the
  chat of a gate, until it is settled.
- **Settled**: said of a chat that has ended for good: its plan is committed, its task or gate is answered, its `.fact/`
  PR is merged or closed, its task is closed, it is ended with [End chat](planning-sessions.md#end-chat), or it is
  discarded.
- **History** (of chats): the settled chats that were not discarded, the last filter of the Chats list ([chat
  history](chat-history.md)). The UI says History, never Settled.
- **Page** (in a chat): one self-contained HTML file the agent shows in the conversation, such as a mockup, drawn by the
  person's browser ([files in chats](chat-files.md)).
- **Planning run**: a run of the project's chat workflow.
- **Command** (of a chat): what a person starts a message with, `/<name>`: one of the repository's skills, or
  `/compact`.
- **Planning session**: a planning run as a person lives it: a conversation with a proposal growing beside it ([planning
  sessions](planning-sessions.md)).
- **Proposal**: the spec changes and the tasks a planning session would create or edit.
- **Draft**: what a session keeps between its runs: its proposal, conversation, work branch and the agent's saved
  session.
- **Session task**: the internal task of a planning session started without a task.
- **AI edit**: a chat opened to change the project's `.fact/`, which ends in a PR. Any chat can do the same.

### Compute

- **Control plane**: the factory itself: the API, the foreman, Temporal and the stores. It hosts no worker: every run's
  compute is a project's ([fact never computes for a project](../adr/2026-12-23-fact-never-computes-for-a-project.md)).
- **Runner**: a worker process that gives runs their compute, for one or more pools. A *persistent* one lives on an
  enrolled machine; an *ephemeral* one serves one run.
- **Runner home**: the folder of an installed runner: its settings, pool tokens and fact versions.
- **Runner pool**: a named place runs execute, owned by one project.
- **Rootless Docker**: a Docker daemon that runs as the runner's own account, not as root: how a runner on a Linux
  server runs its sandboxes ([connecting a runner](connecting-a-runner.md#docker-on-a-linux-server)).
- **Pool token**: the secret a runner joins a pool with, bound to one machine.
- **Connecting a runner**: joining a machine to a project's pool, with one command made for it.
- **Paused project**: a project fact starts nothing in by itself. Runs going finish, and a person can still start work
  ([pausing a project](scheduling.md#pausing-a-project)).
- **Quiet project**: a paused project with no run or chat open. fact does no background work for it.
- **Paused (pool)**: said of a pool that starts no new task, until a time or until a person resumes it.
- **Paused (harness)**: said of a harness in a pool whose account reached its usage reserve or refused a session: no
  session starts on it there until a time, and the pool's other harnesses go on ([runner
  pools](runner-pools.md#a-usage-limit-pauses-a-harness-not-the-pool)). A project's spent daily budget pauses those
  billed per call.
- **Billed per call**: said of a session whose harness signs in with an API key or a provider's key, not a subscription.
  Its cost is money spent, which the [daily budget](runner-pools.md#budgets) counts.
- **Unavailable**: said of a pool that cannot take a new task, such as a paused one.
- **Runner configuration error**: a machine of a pool not set up for the work it was given, such as a missing secret. A
  project error that pauses the pool until a person resumes it ([runner
  pools](runner-pools.md#a-runner-configuration-error-pauses-its-pool)).
- **Workflow code error**: an error a workflow's code raises. A configuration error of the project that ends the run and
  pauses its pool until a person resumes it ([project problems](project-problems.md#workflow-code-errors)).
- **Pool priority**: the integer that orders a project's pools, the highest taking runs first ([runner
  pools](runner-pools.md#a-projects-pools-have-priorities)).
- **Workspace**: the folder of one run, with a git clone per repository.
- **Sandbox**: where a run's coding work happens. Nothing in it is trusted.
- **Sandbox image**: the environment a sandbox starts from: the project's toolchain and the harness.
- **Stock image**: the sandbox image fact ships. A project uses it as it is, or builds its own on it. Not a *base*,
  which is a `.fact/` tree.

### Agents

- **Harness**: a program that runs one agent session in a sandbox: Claude Code, Codex, Pi, or a project's own.
- **Harness protocol**: the contract between fact and a harness.
- **Session**: an agent step's conversation with its harness, from its prompt to its last answer. A background task may
  wake it after it stopped; its turns, tokens and cost count over the whole session.
- **Turn**: one call to the model in a session: one response, with the tool calls it asks for. Running those tools is
  not a turn.
- **Peak context**: the input of a session's largest turn.

### Problems

- **Refusal**: a project version a worker cannot load.
- **Class (of a refusal)**: where its fix is made: `project`, `access`, `factory` or `machine`.
- **Factory problem**: a `factory` refusal. Nothing in a project fixes it, so it is addressed to whoever runs the
  factory.
- **Project problem**: something that stops a project's work, shown on the project ([project
  problems](project-problems.md)).

### Measuring

- **Measure**: a number about a run: one fact records for every run, or a score.
- **Day summary**: a project's stored numbers for one UTC day, per workflow and version, which Insights reads in place
  of the runs ([ui-insights](ui-insights.md#computed-once-up-to-yesterday)).
- **Score**: a number a scorer gives a finished run.
- **Scorer**: project code that scores finished runs.
- **Scoring run**: one run of a scorer over a batch of runs.
- **Experiment**: a named comparison in project config between variants and the default.
- **Variant**: an alternative a share of the runs gets, with an optional payload of settings.
- **Default**: the project as it is, for a run that gets no variant.
- **Assigned**: said of a run's variant or default, chosen at random when it starts.
- **Forced**: said of a run's variant when a comparison or Run on a task chose it. No experiment's analysis counts a
  forced run.
- **Exposed**: said of a run whose workflow asked for its variant. Only exposed runs whose variant was assigned count in
  an analysis.
- **Benchmark task**: an internal task copied from a task and run dry again and again.
- **Comparison**: the same benchmark tasks run in several setups, to see what each changes against one of them, the
  reference.
- **Setup** (of a comparison): a variant, or the default, on one runner pool.
- **Point**: the results of a benchmark task at one config version and fact version.

### Site

- **Site**: everything on `sofact.dev`.
- **Landing page**: the page that explains fact to someone who has never heard of it.
- **Landing variant**: another landing page for a test, at `/lp/<name>`.
- **Illustration**: a generated pencil image in the brand style, committed to the repository.
- **Master mockup**: `web/design/mockups.html`, every screen of the web app in every state, at desktop and phone width.
  A change to the UI is drawn there first, and the change that builds it keeps it current.
- **Mockup**: an HTML page of a design: the master mockup for the web app, a page of its own for the site. What the
  person approved in it goes to the task that builds it.
