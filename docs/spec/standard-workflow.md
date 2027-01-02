# Standard workflow

How fact's stock workflow takes a task to merged PRs. A project that extends `stock` runs it, and one with other needs
writes its own ([workflow SDK](workflow-sdk.md)).

```mermaid
flowchart LR
    I[implement] --> C[lint, test]
    C -- failed, max 3 fixes --> F[fix] --> C
    C -- passed --> R[review]
    R -- findings --> AR[address review] --> C2[lint, test]
    R -- clean --> U[learn]
    C2 --> U
    U --> P[open PRs] --> CI{CI}
    CI -- failed, max 2 fixes --> FC[fix CI] -- push --> P
    CI -- green --> D[describe the change] --> CL[classify]
    CL -- auto_merge --> MG[merge]
    CL -- human_review --> W[wait for review]
    W -- approved, CI green --> MG
    W -- changes requested --> RR[review reply]
    RR -- reply only --> W
    RR -- implement --> I
```

Everything up to a clean, reviewed change happens before any PR is opened.

## Planning comes first

The refresh, the questions, the plan and the split into tasks all happen in [planning](planning.md). A run starts once
its task holds an approved plan.

The workflow has no plan gate: the label `fact:ready`, which planning or a person sets, is the approval.

## The steps

1. **Implement** works the task to its acceptance criteria.
2. **Checks** run the project's lint and test commands. fact runs them, and an agent never reports them. Failures go to
   a fresh fix session, at most 3 ([change sets](change-sets.md)).
3. **Review** is an agent session that reads the change against the project's checklist (`.fact/prompts/review.md`),
   which always asks whether the change meets the task's acceptance criteria. It changes nothing.
4. **Address review** runs when the review asks for changes, then the checks loop again. There is one round.
5. **Learn** brings the repository's docs and context files in line with the change. An agent's context lives in the
   repositories, so every change keeps it current.
6. **Ship** opens the PRs, gets CI green, describes the change again from its final diff, classifies the change set,
   then merges it or waits for a person.

Each agent role is a session of its own, in the same sandbox and on the same branches. Merging needs no agent.

### Claude Code or Codex, whichever the machine has

The whole stock workflow runs with Claude Code or Codex, whichever the machine running it has. A project whose pools
hold different accounts, such as a friend's Codex beside its own Claude, so uses every pool with no workflow code of its
own, and one with a single provider needs no other.

| Provider | Default | Compared with, by an [experiment](experiments.md) |
| --- | --- | --- |
| Claude Code | Opus | Sonnet |
| Codex | Astra (`gpt-6.3-astra`) | Sol (`gpt-6.2-sol`) |

Claude Code comes first on a machine that has both. This holds for the standard, chat and report workflows. In a chat
the person may pick any of the four models.

Scorers, and the reports on experiments and comparisons, run on Claude alone. Why: scores compare runs with each other,
so one model has to judge them all.

An experiment on a provider's models is read only by a run whose code is written on that provider, so its arms never mix
the two. A run that moves to a pool of the other provider goes on with that one's default or variant.

When one provider's usage runs out, the workflow [goes on with the
other](runner-pools.md#a-usage-limit-pauses-a-harness-not-the-pool) on a machine that has both, until the reset. A
project changes the order in its own workflows.

This is the workflow's default and not an [experiment](experiments.md): an experiment compares variants on purpose,
while this choice only follows the machine.

An agent step that does not pass ends the run, except `learn`.

## Learn changes only the docs

`learn` may change only `docs/**` and `**/*.md`, which the framework enforces ([workflow SDK](workflow-sdk.md),
`paths`). One that changes anything else is undone, pushes nothing and fails.

It is not required, so the run then goes on with the docs as they were.

## Markdown limits

The documentation rules fact gives its agents limit every Markdown file:

- **A line** holds at most 120 characters, like a line of fact's Python code. One that cannot break is exempt: a table
  row (600 characters at most), a code block, front matter, a single link or word.
- **A file** holds at most 36,000 characters, which is 300 lines of 120. Lines are not counted.

Why: with a limit on lines alone, agents packed a page's text into a few huge ones. Git merges by line, so any two
changes to one of them conflict, and runs kept taking their base again. A limit on size gains nothing from packing.

The rule is in the prompt of every session of the stock workflow that writes files, and of chats.

**The Markdown check** enforces it, and a project chooses to add it:

- `fact-markdown` runs with nothing but `uv`, like [`fact-check`](workflow-versions.md#checking-a-projects-workflows),
  or as a reusable GitHub Action in the project's CI. It reads the repository's tracked Markdown files, prints one line
  per problem and fails when there is any. A project can leave out files, such as generated ones.
- `fact-markdown --fix` breaks each line over the limit and changes no other. What the page shows stays the same: a line
  it cannot break safely is left and reported. A file over its size is for a person or an agent to cut or split.

fact never runs it on a project by itself. Why: a project that joins with long docs would have every run fail on text
the run did not write. A project turns it on once `--fix` has run on its files.

The check can read only the files a change touches, and fact's own repository runs it that way in CI, once its files are
within the limits. Why: a page another change left over a limit must not fail work that never opened it.

## The PR text comes from the sessions that write the change, then from the final diff

`implement` answers the first title and summary. `address_review` answers new ones only when its change alters what the
PR does: a new behaviour, a dropped part, a different approach. Otherwise the earlier text stays.

`learn` never touches the PR's text.

The PR opens with that text. Once CI is green, a read-only session [describes the change
again](change-sets.md#described-again-from-the-final-diff) from the final diff: title, summary, assumptions and a
verdict per criterion. It does so again after a rework, so the description matches the code that merges.

## A run without a change ships nothing

A design or an investigation changes no code: what it delivers is a follow-up. When `implement` leaves no change, every
step that checks, reviews, documents or ships one is skipped: no push, no PR, no CI, no review.

The run still files its follow-ups. It ends `succeeded` with the tasks it filed, which closes its task, or
`nothing_to_do` ([runs](runs.md)).

## How it merges

Once CI is green, [classify](change-sets.md) routes the change set:

- `auto_merge`: fact merges it, and tells a person only when one started the run ([below](#what-it-tells-a-person));
- `human_review`: the PRs wait for a maintainer, through GitHub's own review flow ([reviews](reviews.md)).

### fact's own project merges first, until 1.0

fact's own `Standard` uses `on_green="merge_all"`. A change set routed `human_review` merges like any other, and nobody
is told: classify's reasons are in the PR's `## Review`, for whoever looks.

Waiting for an approval that always came held tasks back and cost base merges. A comment mentioning the owner after each
such merge was tried and removed on 31 Dec 2026: most of them named only a path, and none was read.

Four things still wait for a person: a path listed to be reviewed before the merge, such as the deploy files or the code
that guards secrets and sign-in ([security](security.md)), an acceptance criterion the final change does not meet, a
change both the classify session and the classifier ask a review for, and a deployment approval.

An ambiguous spec does not force a review on its own there (`review_spec_ambiguous` is off): before 1.0 fact makes broad
breaking changes on purpose, so that signal flagged nearly every PR.

At 1.0 `merge_all` becomes `merge`, and every change classify routes to a person waits for one first.

## What it tells a person

Beside what fact always sends (a failure, a gate, PRs to review), the workflow sends a
[notification](workflow-sdk.md#a-workflow-tells-a-person) of its own at two ends:

- **Nothing to change**, whoever started the run: a `warning` with the agent's reason, so a person who disagrees can
  reopen the task.
- **fact merged the change of a run a person started**: an `info` linking the PR, since they asked for it and may be
  waiting.

It sends none when a person merged or closed the PR or stopped the run, as they know, nor when the scheduler's run
merged, which is routine.

## Other workflows in a project

A project has as many workflows as it needs, and its [`route` hook](workflow-routing.md) picks one per task. An incident
and a feature can follow different paths:

| Stage | Feature | Incident fix |
| --- | --- | --- |
| Implement, checks | Yes | Yes |
| Deploy a preview | No | Yes, with the project's own command |
| Gate | None | "Verified on preview", with the preview's link |
| PRs, CI, review, merge | Yes | Yes, with a more urgent notification |

A preview deploy is never left to an agent. Each project configures it as a step with its own conditions, since some get
previews from external tools when a branch is pushed.
