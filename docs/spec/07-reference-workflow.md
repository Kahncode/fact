# Reference workflow: issue to PRs

```mermaid
flowchart LR
    I[implement] --> C{lint + test}
    C -- fail, max 3 --> F[fix_checks] --> C
    C -- pass --> R[review]
    R -- findings --> AR[address_review] --> C2{lint + test}
    R -- clean --> U[learn]
    C2 --> U
    U --> P[open PRs] --> CI{CI}
    CI -- fail, max 2 --> FC[fix_ci] --> CI
    CI -- green --> CL[classify]
    CL -- auto_merge --> MG[merge]
    CL -- human_review --> W[wait for review]
    W -- approved, CI green --> MG
    W -- changes requested --> RR[review_reply]
    RR -- reply only --> W
    RR -- implement --> I
```

The standard workflow is code, lint and test, agent review, classify, then PRs. Every failure before the PR and every CI failure starts a new agent session in the run's sandbox. Merging needs no agent: it is automatic or yours, depending on the classification. It starts once the Planning phase has produced an approved plan; incident workflows can add a preview deploy on the same base.

**fact's own workflow merges first, for now (decided 29 Nov 2026).** Until 1.0, fact's `Standard` does not wait for a review: `ChangeSet(on_green="merge_all")` still classifies every change set, but merges one routed `human_review` as an auto-merge (the same path, a refused merge included), and the merged PR gets one comment mentioning the repository owner with classify's reasons (a high risk, a one-way door, a signal such as a schema or security path) so they review it after the fact. A change set routed `auto_merge` gets no comment. Why: the owner approved everything anyway, and waiting for them held tasks back and cost base syncs; what matters is knowing about the risky changes without blocking the flow. The review flow below still applies to a project whose workflow uses `on_green="merge"` or `"wait"`, and to a merge GitHub refuses.

**Review follows GitHub's review flow (decided 27 Nov 2026).** A PR routed `human_review` waits for its reviewer, read from GitHub (polled every 60 s until webhooks):

- **Only maintainers count (decided 27 Nov 2026)**: fact acts on a review or a comment only when its author has `write`, `maintain` or `admin` permission on the repository (`GET /repos/{owner}/{repo}/collaborators/{username}/permission`). On a public repository any GitHub account can approve, request changes or comment; GitHub shows such a review as non-binding, but the reviews API lists it like any other. Everything else is ignored, never handled and never passed to a session, as if it did not exist. Bots, fact's own replies among them, never count either. The same rule holds for every comment fact reads, on a PR or an issue (the `answer` mentions below included).
  - fact tells the outsider, once per action: each review or comment by a non-maintainer that fact sees (a review or comment on a PR it waits on, a comment mentioning the App on an issue) gets one reply from `fact[bot]`, saying that only people with write access to the repository can steer fact and that it was not taken into account. A review or a conversation comment gets a PR or issue comment that links it; an inline review comment gets a reply in its thread. A hidden marker per action (`<!-- fact:ignored <id> -->`) keeps it to one reply across polls, retries and restarts. No agent writes it, it wakes no run and notifies no one.
- **Approved (revised 29 Nov 2026)**: a maintainer's latest review, submitted during this run, is `APPROVED`, on whatever commit; a later `CHANGES_REQUESTED` review takes it back. Once CI is green on the PR's head, fact merges the PR with the `ChangeSet` step's `merge_method`, whatever its `auto_merge` says: an approved PR is a *reviewed merge*, not an auto-merge. The approval holds through every push fact makes after it: a merge GitHub refuses as conflicting or out of date takes the base (conflicts resolved by a session), CI is fixed if it fails, and fact merges again without asking for a new approval, at most 5 base merges (`ChangeSet(max_approved_syncs=5)`); past that the run ends `needs_human` with its PR open. When it merged at a commit other than the approved one, fact comments on the PR with a link to what it pushed after the approval, so the unreviewed part can be read afterwards. Any other refusal (such as branch protection) notifies a person and the run waits.
- **A head fact did not push**: before acting on an approval or a review, fact checks that the PR's head is a commit one of the run's pushes left there. Otherwise someone else took the branch over (fact's workspace does not have their commit), and the run ends `needs_human` with its PR open, without merging or building on it.
- **Changes requested**: each new `CHANGES_REQUESTED` review by a maintainer is handled once, as a whole. One `review_reply` session reads that review's body and comments, and every other maintainer comment on the PR since fact last pushed, mention or not (the whole review is for fact, unlike an issue, where only comments mentioning the App answer), and replies to each one: it acknowledges, pushes back with reasons, or asks for more. fact posts the replies as `fact[bot]` in their threads (the session holds no GitHub token) and never resolves a thread; that is the reviewer's call. The session then answers `implement`, with instructions, or `reply`, when nothing needs to change. `implement` sends the run back through the whole chain with the review as its steering: implement, checks, agent review, learn, push, CI. `reply` changes nothing. Either way fact then re-requests a review from whoever requested changes, and the PR waits again. A reviewer who accepts the push-back simply approves.
- `COMMENTED` reviews and plain comments start nothing on their own; the next `CHANGES_REQUESTED` review takes them in.
- A PR that went through a review round stays `fact:needs-review` and is never classified again: only an approval merges it.
- Concurrent runs make conflicts likely, as `main` moves while a PR waits. fact does not queue its own merges (decided 29 Nov 2026, `16-decisions.md`): each run resolves its conflicts itself, until the project uses GitHub's merge queue (`QueueMerge`, `06-workflow-authoring.md`).
- A person may also merge or close the PR themselves.

Each PR of a change set lives its own life: it is merged as soon as it is approved and green, independently of the others. The run, and the task's closure, wait for every PR: the run ends once each one is merged or closed (`merged` if all were merged, else `closed`), within the 30-day review timeout.

**Multi-repository review is not designed yet.** The review loop assumes one repository. Open: whether several PRs with changes requested share one `review_reply` session (the shared workspace suggests yes), and what a session does when the review of one PR needs a change in a repository whose PR is already merged (today it must not: it answers `blocked`; later it may open a new PR that joins the change set).

**Asking on the task (decided 27 Nov 2026).** A person is asked on the task itself, never only in fact:

- An agent that is `blocked` because it needs information gives a `question` in its structured answer. fact posts it on the issue, saying to answer by mentioning the App, adds `fact:needs-human` and opens a gate. Only comments that mention the GitHub App (`@sofact-dev`; `fact` is taken on GitHub) answer it, so people can discuss on the issue without waking the run: each new mentioning comment from a maintainer goes to an `answer` session, which reads the question and the mentioning comments since the gate opened and decides: `continue` resumes the blocked session with its instructions and removes `fact:needs-human`; `ask` replies on the issue and keeps waiting; `stop` ends the run `needs_human`. A `blocked` answer without a `question` asks its `blocker` as the question, the same gate. One with neither ends the run `needs_human`.
- A loop that runs out of attempts (checks, base sync, CI) ends the run `needs_human` and opens no gate; the run-end hold comments why on the issue.
- Approving or rejecting in fact's Inbox still answers any gate and wins over the conversation; it is the only way to answer for internal tasks, which have no issue. The UI replaces it.
- `review_reply` and `answer` are one library step, `converse`: collect the maintainers' comments on an issue or PR since a point (bots and people without write access left out), run a read-only session with a prompt, post the replies it wrote and return its decision.
- `Standard` has no plan gate (M6, decided 1 Dec 2026): a planning run approves through the labels it sets.
- **Kinds of question (30 Nov 2026).** A question is open text, a yes/no or a call to action ("merge the base by hand, then continue"), or comes with 2 to 4 `choices` in the agent's structured answer when the task leaves something open ("X or Y"). An agent never waits for an answer inside its step: it ends the step `blocked` with the question (and its choices), and the gate waits. The Needs you card shows choices as buttons, one click answers; the issue comment lists them numbered, so a mention replying "2" answers too; a free-text answer always works.
- **Talking it through (30 Nov 2026).** Any gate (an agent's question, `needs_human`, checks out of fixes) can be opened as an interactive session about its task and run: a conversation with an agent that has the task, the run's state (steps, outputs, the PRs) and the task's whole conversation. It works like a planning session (`08-planning.md`, v1) and is resumable: leaving and coming back continues it. Its outcome is the gate's answer: the instructions the person and the agent agreed on, which resume the run as an approval with a note does.
- **The task's conversation (30 Nov 2026).** Every question and every answer, wherever it was given (the Inbox, a mention on the issue, an interactive session, a note on an approval or a rejection, an added instruction), joins the task's conversation, across all its runs, and each message keeps its source and author (the trust rule, `14-dogfooding-and-safety.md`). A later session of the task, an `answer` session and an interactive session read the whole conversation, so nothing a person said is asked again. A note on an approval is an instruction to the next session, and wins over the task's text where they disagree.

Mentions of the App that start a session outside a review (a mention on a PR or an issue at any time) come later, with webhooks.

Today (issue 95): built as above for every agent session `AgentSteps.session` runs, except `classify` and the `converse` sessions themselves (`fact.sdk.asking`). The issue is polled every 60 s (`wait_for_answer`); each poll that finds new maintainer mentions starts one `answer` session. An `answer` session that does not pass, or gives no usable answer, changes nothing: the run waits for the next mention or the Inbox. Approving in the Inbox resumes the blocked session with its note as the instructions.
