# App copy

The glossary and patterns every human-facing text in the app draws from (`web/src`, and the texts the API and worker write that the Inbox and GitHub show), and the record of the 1 Dec 2026 review against [voice.md](voice.md). New copy follows sections 1 to 3.

## 1. Rules

- The app is the instrument: **state, cause, action**, recommended action first, machine detail beside it, no jokes on technical context.
- **"you" is the person the app is talking to; "human" is the role.** Statuses, holds, cards and notifications that ask someone to act say **Needs you**, even on a task that is blocked on a person. Metrics and charts, which count what happened whether or not it was you, say **human** ("Needed a human", "No human action").
- "fact" is lowercase everywhere. fact never says "I" or "we" in the app.
- American spelling everywhere: UI, code, comments, docs, prompts, tests. Identifiers a library or GitHub defines stay as they are (`CancelledError`, GitHub's `cancelled` conclusion, `aria-labelledby`).
- Sentence case for labels, headings and columns. Anything with a period is a full sentence that starts with a capital: no lowercase fragments after a label or colon ("Needs you. The run was stopped.", never "Needs you: the run was stopped."). Buttons are verbs, with no article.
- Dates and times follow the browser's locale (`Intl` with the default locale); the app never pins a format. Server texts that must carry a time say it in UTC ("until 2026-12-01 18:01 UTC").

## 2. Glossary

| Term | Means | Not |
| --- | --- | --- |
| **task** | a unit of work in the task tracker, or an internal one fact keeps | issue (in the UI), ticket |
| **task tracker** | where tasks live (GitHub Issues today); the UI never says "GitHub issue" | |
| **run** / **workflow** / **stage** / **step** / **attempt** | one execution; the code that defines it; a named part of it; one attempt at a stage that ran; the nth time a stage ran | job, pipeline, phase |
| **gate** | a step that waits for a person. In the Inbox it reads **Question** | approval, checkpoint |
| **Needs you** | the state and the card for anything waiting on a person | Needs Human, needs a human |
| **inbox** | where what needs you collects, called the inbox everywhere (headings, loading, errors, empty states, labels) | notifications, "what needs you" |
| **held** | a ready task the scheduler will not start, with a stated reason | blocked |
| **paused** | a whole project that starts no new tasks | held, stopped |
| **Waiting for** / **Waiting on** | for a person or an event (you, review, CI); on another task | Waiting on you, Waits on |
| **parent** | a task whose sub-issues are being worked. It is not waiting or blocked: it reads **Parent** with "n open sub-issues" | Waits on its sub-issues |
| **PR** | in running text, tables and metrics; **pull request** in headings, buttons and accessible labels | change set (outside workflow settings) |
| **harness** | the agent runtime a step runs on (Claude Code today), with its model | |
| **handoff note**, **instruction** | what a run leaves at its end for the next run of its task; text a person sends a running run's agent: the agent step running now gets it, else the next one | |
| **project**, **home** | a registered home repository plus its `.fact/`; the repository that holds `.fact/` | repo |
| **factory** | the running fact instance, only where a message names the machine side ("a factory problem") | server |
| **cost / unknown cost** | known cost in USD; a cost neither reported nor estimated is "unknown", never $0 | |

## 3. Patterns

| Case | Pattern | Example |
| --- | --- | --- |
| Loading | `Loading the <thing>…` | Loading the inbox… |
| Load error | `Could not load the <thing>.` plus **Try again** | Could not load the runs. |
| Action error | `Could not <verb> the <thing>: <reason>` | Could not delete the project: a run is open |
| Empty | `No <thing> <state>.` or `Nothing <verb>.` | No project matches. |
| Needs you card | `Needs you.` then full sentences, then the actions | Needs you. The agent has a question. |
| Confirmation | what goes, what stays, that it cannot be undone | |
| Button | verb + object, no article | Run now, Mark ready, Add instruction |

## 4. Where the Needs you reasons appear, and the call on each

The card reads "Needs you." then the sentences below, with its actions beside it (`components/needs-you/`). One card, shown in the inbox's opened item, at the top of the task's page, the run's page and the panel of the step that waits.

| Where | Shown when | Was | Now |
| --- | --- | --- | --- |
| `held.tsx`, no run | a task carries `fact:needs-human` and no run held it (a person, or the planner, added it). Buttons: **Done** | do what the task says below. | Do what the task says, then choose Done. (the description sits under the card in the inbox and on the task page, so "below" told nothing; the action is now named) |
| `held.tsx`, with a run | a run's end held the task (stopped, needs a person, PR open or closed, failure cap). Buttons: Open the last run, **Reschedule**. The reason is the server's `HELD_ENDS` text | the last run needs a human. (fallback) | The last run ended and the task is held. The server's reasons are capitalized and end in a period ("The run was stopped.", "The run needs you.", "The last 3 runs failed in a row."); in a title they stay a clause ("<task> is held: the run was stopped") |
| `held.tsx`, with a run a loop ended | the run ended `needs_human` with an `end` (`RunDetail.end`: one of the framework's loops ran out). Buttons: Open the last run, Open the step, **Reschedule** | The run needs you. | The stage's label in bold, then how it ended: "**Wait for CI** still not passing after 2 attempts.", "**Wait for CI** timed out.", "**Checks** did not pass." Stage-neutral, as the limit counts fix sessions, resolve sessions or base merges by stage |
| `gate.tsx` | the run's agent asked a question; the question is in the card. Buttons: Answer, Stop | the agent asks a question. | The agent has a question. |
| `needs-you.tsx`, error | a worker or version problem (`error` item). Button: Open what to fix | fix what it says; it ends by itself once fixed. | Fix what the error says. It clears by itself once fixed. |
| `needs-you.tsx`, review | a change set waits for review. Buttons: the PRs, Open the run | the pull request waits for your review. | The pull request waits for your review. |
| `needs-you.tsx`, deployment | an approved PR waits for a deployment approval. Buttons: Approve `<environment>`, Open the run | (none) | The approved pull request waits for a deployment approval. |
| `refusal.tsx` | GitHub refuses the factory a repository. Button: Check access | GitHub refuses the factory one of the project's repositories: check ... | GitHub does not let fact reach one of the project's repositories. Check the GitHub App's access to them. |

## 5. What changed

Commits on `docs/web-copy-review`:

1. **American spelling** in `web/src` (the only British string in the UI was "Centre the view"; the rest were identifiers, comments and tests), then in code comments, docs, prompts and tests across the repository.
2. **Web copy**:
   - Needs you everywhere a person is asked to act: run and step outcomes, holds, the task state filter ("needs you"), task status details, inbox rows, the Run now refusal. Metrics keep "human" in sentence case ("Needed a human", "Human review", "No human action", "Human action"); the merge buckets read "Auto merged" and "Human review", by classification, not by who merged (`docs/spec/ui-insights.md`, Names).
   - Waiting for a person or event, waiting on another task: "Waiting for you", "Waiting on", "Waiting on parent", "Waiting on other tasks".
   - A parent whose only open dependencies are its own sub-issues reads **Parent** with "n open sub-issues" and is grouped under "Parents with open sub-issues", not "Waits on #12, #13". The state filter's "blocked" now reads "waiting".
   - The inbox is the inbox: Home loads "the inbox", the Inbox page too, the pane is an "Inbox item".
   - Loading messages always `Loading the <thing>…`; action errors name the thing and the action.
   - Messages with state, cause and action: the Paused banner, the Danger zone's pause and delete rows, "Terminate at once".
   - New project's button says what it does, **Create project**; "Average" is spelled out in Insights; "No cost reported" is one label.
   - Dates follow the browser, the chart axis too (tests pin one locale so they read the same anywhere).
3. **Server texts**: the held reason "the run needs you", the run-less held title "<task> waits for you", a script step's "needs you (exit code 2)", and a run's notification titles name the task by its title, then what it needs ("Export runs needs your answer", "Export runs: PR #7 is ready for your review"), never a gate's id or a stage (`fact.core.notification_titles`).

## 6. Left alone, and open

- **Classification panel** (Route, Risk, Door): it is going away.
- **Empty states with no next step** ("No runs match", "No project matches", "No open tasks"): worth a line with the action, once the filters and planning views settle.
- **The Projects table and project switcher say "Needs you"** for the count of inbox items waiting on a person: a state, so it stays. Say if you want "Inbox" there.
- **fact[bot]'s comments** (the steering reply, the question prompt, the review-after-merge mention) already read in the instrument voice and are unchanged.
- **Playwright scenarios** were updated by string only and not run here (they need a browser install and the seeded API).
