# Integrations

The issue tracker is where work starts and where its status is reported; GitHub is where code lands and humans review. Task ingestion is modular: markdown task files in the repository bootstrap fact until GitHub Issues is live; GitHub Issues is the first tracker, Linear the second, and others plug in behind the same interface.

**Task source interface**: `list_ready()`, `get(issue)`, `comment(issue, text)`, `set_labels(issue, add, remove)`, `advance_status(issue, status)`, `write_context(issue, section)`, `link_prs(issue, prs)`, `close(issue)`. Issue keys carry their source, for example `gh:acme/app#123` or `lin:APP-123`, and branch names use a safe form such as `fact/gh-123`. In code: `fact.core.tasks.TaskSource`, chosen per project by `source_for`, with `deps_done(task)` and `mark_done(worktree, key)` besides the methods above. Two sources implement it: the file source (`task:M1-02`) and the GitHub Issues source (`gh:owner/repo#12`, `GitHubIssuesSource`, M2-09); the file source only logs its write-backs (its state lives in the task file), the GitHub Issues source writes them (M2-11). A run reports status changes through the `report_status` control activity: `run_started`, `gate_opened`, `gate_answered`, `prs_opened`, and the ends `merged`, `closed`, `stopped`. A `failed` or `needs_human` end reports nothing yet, so `fact:running` stays on the issue (target: see Status below).

**Where a project's issues live** (set in `.fact/project.yaml`):

- Single-repository project: that repository's own GitHub issues.
- Multi-repository project: a repository you point at to hold the tasks, by default the project's home config repository. Any repository of a project may hold tasks and reference the others' issues (decided 28 Nov 2026; the edge cases wait for the multi-repository design).
- Or a Linear team or project.

**GitHub Issues (first task source)**

- Trigger: open issues labelled `fact:ready` in the project's task repositories, as the task mirror holds them (below); `start_next` picks from the mirror and re-reads each candidate with the GitHub App's token before starting it.
- Reading (M2-09): type from the `type:*` label other than `type:epic`, whatever the label order (`type:incident` runs as `bug` until incidents get their own type), complexity from `complexity:*`, acceptance criteria from the checklist under an "Acceptance criteria" heading. Dependencies are GitHub's blocked-by links plus `Depends on #3, owner/other#4` lines. A dependency is done when its issue is closed as completed (or closed before GitHub recorded a reason), or when it is a merged PR; closed as not planned or duplicate is not done, nor is an issue the App cannot read. Sub-issues, parents and epics (issue 47): an issue runs only when it and every ancestor carry `fact:ready`, its open sub-issues are dependencies (a closed one, whatever its close reason, is not), every ancestor's blocked-by links and `Depends on` lines are its dependencies too (issue 124), and a ready parent with nothing open runs if it has a work type and is closed without a run if not; see Parent issues and sub-issues in `08-planning.md`.
- Status: progress shows as the issue's native status (below), comments with the run and PR links, and `fact:needs-human` on an issue that waits for a person. Target (decided 26 Nov 2026; issue 73 built the run-end and failure-cap holds, issue 95 the gate's question and its answer on the issue, the rest is not built yet): a run start only comments the run link; an open gate adds `fact:needs-human` and comments its question, and its answer removes it (decided 27 Nov 2026: answered by the conversation on the issue, `07-reference-workflow.md`, or through `fact gate`); a run end that holds the task adds it and comments why and how to release it (decided 27 Nov 2026: `stopped`, `needs_human`, `pr_opened`, `closed`, and the `failed` run that reaches `concurrency.max_failed_runs` in a row; a `failed` run below the cap adds nothing, the scheduler retries it); a blocker closed without completing adds it to the issue it blocks. Adding it never removes `fact:ready`. No other code removes it, run ends included; a person removes it by hand, or starts the task with `fact run`, which removes it first. `fact:running` is retired: the runs table already knows what runs, and the label cost two API calls per run and went stale on every unreported end. Today, M2-11: a run start adds `fact:running`, comments the run link and moves the status to In progress (issue 92); an open gate adds `fact:needs-human` and comments what it needs (since issue 95 a blocked agent's question, with how to answer: mention `@<slug>` or `fact gate`), its answer removes the label, whether a person gave it with `fact gate` or an `answer` session read it from the issue (`continue`; `stop` answers it too, then the `needs_human` end holds the task again); a loop out of attempts opens no gate; opened PRs are listed in one comment and move the status to In review, and each PR body links the issue back (`Closes owner/repo#n`, or `Part of owner/repo#n` in a multi-PR change set), which shows the PR in the issue's Development sidebar; since issue 73 a `stopped`, `needs_human`, `pr_opened` or `closed` end adds `fact:needs-human` (removing `fact:running`, keeping `fact:ready`), comments the end, why the task is held and how to release it, and sends `task_held`; the scheduler's tick does the same once for an issue that reaches the failure cap; the scheduler skips an issue carrying the label, and `fact run` removes it before starting; a `merged` end closes the issue and removes both labels.
- Issue status (decided 27 Nov 2026): GitHub's native issue statuses (public preview since 23 Nov 2026: Backlog, Todo, In progress, In review, Done, Not planned, Duplicate; a fixed set per repository, read from `GET /repos/{owner}/{repo}/planning-statuses`, on the REST issue as `status`, set with the GraphQL `setIssueStatus` mutation, which the App's installation token may call) carry the task status (`05-domain-model.md`). fact only pushes it forward and never reads it to decide anything; labels stay the trigger (`fact:ready`), the plan gate (`fact:planned`) and the hold (`fact:needs-human`). Who moves what: whoever plans sets Backlog on an issue created or left `fact:planned` and Todo on one created or set `fact:ready` (the planning skills until M6, then the planner, which sets it when it creates the issue); the scheduler never touches Backlog or Todo. A run moves it on two events, through `report_status`: `run_started` moves Backlog, Todo or no status to In progress, and `prs_opened` moves In progress to In review (GitHub often does it already when the linked PR opens; writing it again is harmless, and it covers `Part of` PRs and PRs in other repositories). Each move reads the status first and moves only forward: never back, never over a status a person set further on, and never to Done, Not planned or Duplicate, which closing the issue sets (closing as completed reads Done). A run end leaves the status where it is: a held, stopped or failed task has started, so it stays In progress or In review, and `fact:needs-human` says it waits for a person; a merge closes the issue, which reads Done. A failed status write logs and never fails the run, like every task write-back. Built in issue 92 (`advance_status`, `fact.core.tasks.github_writes`). GitHub also moves statuses itself (linking a draft PR, assigning a person or an agent, syncing with a GitHub Project's Status field); fact leaves those alone.
- Factory context: written into the issue body between `<!-- fact:context:start -->` and `<!-- fact:context:end -->`, so your own text stays untouched. The last start marker followed by an end marker delimits the section; with no such pair, a fresh pair is appended and stray markers stay. The body is re-read before each write and saved only when it changed. Nothing writes context yet.
- Closing: a single-PR change set closes its issue through GitHub: the PR body carries `Closes owner/repo#n` (always fully qualified, since the task repository can differ from the code repository), so GitHub closes the issue when the PR merges, even after the run that opened it stopped or failed. The factory still closes the issue itself (as completed) once the whole change set is merged, which covers multi-PR change sets (their PRs carry `Part of owner/repo#n`, which links without closing), a run ending `no_changes`, and a parent without a work type with no open sub-issue left; closing an issue GitHub already closed does no harm.
- Access: the fact GitHub App covers issues, PRs and checks.

**Task mirror and task sync (decided 28 Nov 2026)**

The task mirror is a set of tables in the factory database: every issue carrying a `fact:*` label in a project's task repositories, and a minimal row (state, close reason) for each issue one of them references as parent, blocker, sub-issue or dependency. A row holds the key, title, state, close reason, labels, priority, work type, parent, sub-issues, blockers, the parsed `Depends on` lines, the stored effective priority and what it waits on, `updated_at`, `synced_at` and `relations_synced_at`; not the body (the UI links to the tracker for the text). Runs reference their task's row. The mirror is a cache, never the truth: fact picks and shows tasks from it, and re-reads a task before acting on it. Webhooks are the main way in; the sync job is a slow backstop that eventually recovers.

- **Webhooks (hosted):** `issues` (including `deleted` and `transferred`), `label`, `sub_issues` and GitHub's issue-dependencies event (whichever GitHub sends; checked before M5) hydrate the issues they name, then call `start_next`.
- **Write-through:** every write-back fact makes (`report_status`: labels, comments that change nothing, closing, holds) updates the mirror in the same activity once GitHub accepts it, so a merged run closes its task and frees its dependents at once; a later webhook or sync confirms or overwrites it, and the tracker always wins.
- **Hydrate:** a task is re-read from the tracker, with its relations, before every start and when a person opens or acts on it in the UI. A task found deleted leaves the mirror.
- **Sync job** (`python -m fact.api.sync`, in the API package, not the CLI): a time-boxed process that exits on its own, so two never overlap. Hosted, a Railway cron starts it every hour and it stops after 55 minutes; locally `fact dev` starts the same module every 2 minutes with a short time box (local is best effort). Each pass:
  1. **Changes:** for each task repository, `GET /repos/{repo}/issues?state=all&since=<cursor>` (no label filter, with an `ETag`), upserting issues that carry a `fact:*` label and the rows they reference, deleting rows whose label went, then moving the repository's cursor.
  2. **Relations:** GitHub does not bump `updated_at` when a blocked-by link or a sub-issue is added (checked 28 Nov 2026), so `since` cannot see relations. The pass re-reads relations, state and existence of mirrored rows, oldest `relations_synced_at` first, in GraphQL `nodes(ids: [...])` batches of 100 (`parent`, `subIssues`, `blockedBy`, `stateReason`), until its time box; a node gone is a deleted issue, removed from the mirror. It also frees slots held by runs that ended.
  3. **`start_next`** for every pool.
- **Rate limits:** GitHub limits each App installation on its own (5,000 REST requests an hour, more with many repositories or users; GraphQL has its own points budget), so every customer brings its own budget and there is nothing to buy. The sync skips an installation whose remaining budget is under a floor until its reset, and paces its requests against GitHub's secondary limits. Conditional requests answered `304` and webhooks cost nothing.
- **Resync** is a cursor reset (and `relations_synced_at` cleared) for one repository, an admin action; registering a repository starts it with no cursor, so its first pass reads it whole. There is no scheduled full reconcile.
- The mirror and sync do not depend on the tracker: Linear plugs into the same tables, through its own changes, relations and webhooks.

**Linear (second task source)**

- Trigger: the factory picks up only issues labelled `fact:ready`, in a Linear team or project mapped to a factory project. Issues without it can be written, planned and refined freely. v0 polls the Linear API every 30 s; webhooks come with hosting. Triage then picks the project's workflow for the issue.
- Planning sets Backlog or Todo with `fact:planned` or `fact:ready`, as on GitHub.
- On start: comment with the run link; move the issue to In Progress (forward only, as on GitHub).
- On PRs opened: comment with the PR links; move to In Review.
- On merge of the whole change set: move to Done.
- On failure or a waiting gate: comment saying what is needed.

**Labels**, with the same names in every task source (label groups in Linear, plain labels in GitHub):

| Group | Labels | Set by | Meaning |
| --- | --- | --- | --- |
| fact | `fact:ready` | You, or the planner for leaf issues | The factory may pick this issue up (a sub-issue also needs every ancestor ready, and waits on every ancestor's dependencies) |
| fact | `fact:planned` | The planner | Planned, not approved; a parent stays `fact:planned` until you approve its plan by setting it `fact:ready` (see `08-planning.md`) |
| fact | `fact:needs-human` | The factory; removed by you or `fact run` | Waiting on a person; the factory will not touch the issue until a person answers. Every issue the scheduler will not start for a reason only a person can lift carries it |
| fact | `fact:running` | The factory (retired, see Status) | A run is in progress |
| fact | `fact:auto-merge`, `fact:needs-review` | The factory, on PRs | How classify routed the PR's change set; a PR carries exactly one (see Classify in `06-workflow-authoring.md`) |
| Type | `type:incident`, `type:bug`, `type:feature`, `type:chore`, `type:epic` | You or the planner | Picks the workflow in triage; one work type per issue. `type:epic` is for people, marks a parent holding a plan, and can sit beside a work type; fact ignores it. A parent without a work type is closed when its sub-issues are |
| Complexity | `complexity:trivial`, `complexity:standard`, `complexity:complex` | You or the planner | How large or risky the change is; the default is standard |
| Priority | `priority:urgent`, `priority:high`, `priority:medium`, `priority:low` | You or the planner | Orders ready tasks within a project (see `08-planning.md`); the default is medium |

Linear has native priority (Urgent, High, Medium, Low, or No priority, which counts as medium) and fact reads that instead of a label. GitHub's native Priority issue field and native issue types (both org-oriented; `Kahncode/fact` is a personal repository) are not read for now; mapping them (Priority field values one to one, Bug→`bug`, Feature→`feature`, Task→`chore`) is a later option, listed in `16-decisions.md`.

`uv run fact github labels sync <owner/repo>` creates these labels on a repository (and fixes colour, description and case of existing ones; it never deletes labels).

Removing `fact:ready` from an issue with a run in progress does not stop the run; stopping it in the UI does.

**GitHub**

- Auth: a fact GitHub App from v0, installed on your repositories (contents, pull requests and issues read and write; checks and metadata read). PRs and comments are authored by `fact[bot]`, so you can review and approve them yourself.
- Branch `fact/<ISSUE-KEY>` in every touched repo; the factory never pushes to a default branch.
- PR description: the issue, the spec, what changed, test results, the run link, cost, and links to the sibling PRs.
- CI: poll the check runs and commit statuses of the PR's head commit until all finish; failures go to a fresh `fix_ci` agent session with the failing jobs' links and log tails, whose fix is pushed to the same PR before CI is awaited again (`until_ci_green`, see `06-workflow-authoring.md`).
- Comments: a PR comment that mentions the factory sends a signal to the run, which starts an address-comment session.
- Merge: done by the factory, with no agent, when the change set is classified auto\_merge and CI is green; otherwise you merge. The factory's own repo is classified like any other (`14-dogfooding-and-safety.md`).

**GitHub App setup (v0)**

| Setting | Value |
| --- | --- |
| Homepage URL | `https://github.com/Kahncode/fact` |
| Callback URL, OAuth during installation, device flow | Callback URL http://localhost:8000/github/callback (a placeholder GitHub requires; unused); OAuth during installation and device flow off |
| Webhook | Off in v0, which polls the same events through the API; on once fact is hosted (M5, `https://app.sofact.dev/api/v1/github/webhook`, with a webhook secret), or locally through a smee.io forwarding channel. Deliveries update the task mirror and wake `start_next` and waiting runs; GitHub stays the state (`19-cloud.md`) |
| Contents | Read and write |
| Pull requests | Read and write |
| Issues | Read and write |
| Checks, Commit statuses, Actions | Read-only |
| Metadata | Read-only (mandatory) |
| Workflows | Read and write (agents may change any file, including `.github/workflows/`) |
| Everything else, organization and account permissions | No access |
| Events | Subscribed now, delivered once the webhook is on: Issues (including deleted and transferred), Issue comment, Label, Sub issues, Issue dependencies (if GitHub offers it), Pull request, Pull request review, Pull request review comment, Pull request review thread, Check run, Check suite, Status, Workflow run, Push |
| Installable by | Only this account |

After creating it: generate a private key (kept outside any repository), note the App ID, and install it on selected repositories only (Kahncode/fact first). The worker reads `FACT_GITHUB_APP_ID` (the App ID or the Client ID; GitHub accepts either as the JWT issuer) and `FACT_GITHUB_APP_PRIVATE_KEY_PATH` (a relative path resolves from the folder holding `fact.yaml`) from `.env`. Installation tokens are minted per repository and can reach only that repository. `uv run fact github check <owner/repo>` verifies the setup.
