# Reviews

How a PR's review on GitHub drives its run: whose word counts, what an approval, a change request and a comment do, and
when a run gives its branch up.

A change set routed `human_review` ([change sets](change-sets.md)) waits for a maintainer, who reviews on GitHub as
usual. People already review there, so fact adds no place of its own to approve a PR.

Reviews are read every 60 s, and sooner when a webhook wakes the wait. A wait for review is a long wait, so the run
holds no compute ([runs](runs.md)). All of a run's waits for review share 30 days.

## Who is asked for a review

When a run first says its PRs are ready for a person (`prs_ready`), fact also requests a review on GitHub, on each of
those PRs, from the first of these that names someone:

- the people the task is assigned to in its tracker, all of them;
- the logins in `reviewers` of the project's [`project.yaml`](project-config.md#what-projectyaml-sets);
- the repository's owner, when that is a person's account;

With none of them nobody is asked: an organization cannot review.

The task's assignees are read when the review is requested, so assigning it while its run goes still counts. Why they
come first: whoever took the task is closer to it than the project's default.

Why a request at all: on a phone, GitHub's app lets a person submit a review only when it was requested from them.
Without the request they have to ask themselves first.

It is asked once per run and PR. A PR fact merges itself asks nobody, and neither does a push fact makes later. After
changes were requested, only that review's author is [asked again](#changes-requested).

The request changes nothing else. Any maintainer's approval counts, asked or not, and one is enough.

It is best effort: a login GitHub refuses, such as one without access to the repository, is logged, the others are still
asked, and the run goes on.

## Only maintainers count

fact acts on a review or a comment only when its author has `write`, `maintain` or `admin` permission on the repository.
Anyone else's, and any bot's, is ignored: never handled and never shown to a session. The same holds for every comment
fact reads, on a PR or an issue.

On a public repository any GitHub account can approve, request changes or comment, and GitHub's API lists those reviews
like a maintainer's. An outsider could otherwise merge a PR or write an agent's instructions.

It is checked in fact and not left to branch protection. A ruleset that requires approvals would refuse fact's own
merges unless the App bypasses it, and a bypass removes the protection.

### What an outsider is told

Each review or comment by a person who is not a maintainer gets one fixed reply from `fact[bot]`: only people with write
access can steer fact, and this was not taken into account.

It applies to a PR fact waits on, and to a comment on an issue that mentions the App. The reply goes in the thread of an
inline comment, and elsewhere links what it answers.

No agent writes it, it wakes no run and notifies no one. A hidden marker keeps it to one reply per action across polls
and restarts.

## Approved

A PR is approved when a maintainer's latest review, submitted during this run, approves it, on whatever commit. A later
review that requests changes takes it back.

Once CI is green on the PR's head, fact merges it with the step's `merge_method`, whatever its `auto_merge` says. It is
a reviewed merge, not an auto-merge.

### An approval holds through fact's pushes

Base merges, resolved conflicts and CI fixes fact pushes after an approval need no new one. At most 5 base merges follow
an approval (`max_approved_syncs`), then the run ends `needs_human` with its PR open.

With concurrent runs the base moves while a PR waits. If each base merge asked for a new approval, an approved PR would
conflict again before it merged, over and over. The person reviewed the change; what fact adds afterwards is mechanical.

When the PR merged at another commit than the approved one, fact comments with a link to what it pushed after the
approval, so that part can be read.

Any other refusal, such as branch protection, notifies a person, and the run waits.

## Changes requested

Each review that requests changes is handled once, as a whole:

1. A `review_reply` session reads the review's body and comments, and every other maintainer's comment on the PR since
   fact last pushed, whether it mentions the App or not.
2. It replies to each: it acknowledges, pushes back with reasons, or asks for more. fact posts the replies in their
   threads, since the session holds no GitHub token. It never resolves a thread, which is the reviewer's call.
3. It decides. `implement` sends the run back through the whole chain with the review as its steering: implement,
   checks, review, learn, push, CI. Once CI is green the change is [described
   again](change-sets.md#described-again-from-the-final-diff). `reply` changes nothing.
4. fact asks the reviewer for another review, and the PR waits again.

A reviewer who accepts the push-back approves.

A PR that went through a round stays `fact:needs-review` and is never classified again: only an approval merges it.

## Commented

Each review that only comments gets a reply-only round: the same conversation, whose only decision is `reply`. It never
changes the code. A comment that asks for a change is told what would change, and that a review requesting changes gets
it done.

Nobody is asked for a review and nobody is notified. The PR waits again.

A person who only asks something should get an answer without having to approve or request changes. The review's state
says what they want, and fact trusts it.

- When an approval and an unanswered comment review arrive together, the approval wins and no round starts.
- A plain comment outside a review starts nothing. The next round takes it in.

## A head fact did not push

A run's own commits are what it pushed, and each branch's head when it first prepared its workspace. An earlier run's
work, or a person's between two runs, is therefore its starting point.

Any other head means someone took the branch over. The run ends `needs_human` at once, naming the repository, the
branch, the commit and its author. Its PR stays open, the task is held, and nothing is merged or built on.

fact checks it wherever it reads a branch's head:

- a fresh workspace after a long wait, before any step runs on it;
- each poll of CI, green or red;
- each round of the review wait, before any review;
- a checkpoint's push.

A run must never sit for weeks on a branch someone else took over, nor take their commit for its own. A person releases
the task, and the next run starts from the branch as it is.

## When the run ends

Each PR lives its own life: it merges as soon as it is approved and green. The run, and the task's closure, wait for all
of them. The change set ends `merged` when every PR merged, else `closed`.

A person may also merge or close a PR themselves.

A wait that outlasts its 30 days fails the run.

## Reviews over several repositories

The review loop assumes one repository. Two questions are open:

- whether several PRs with changes requested share one `review_reply` session, which their shared workspace suggests;
- what a session does when the review of one PR needs a change in a repository whose PR has already merged. Until it is
  designed the session must not make that change, and answers `blocked`; later it may open a new PR that joins the
  change set.
