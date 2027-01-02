# Asking a person

How a run asks a person, how they answer, and how what people say reaches the agents: gates, questions and instructions.

## What a run needs from a person

A gate says what it needs, its human need:

| Need | What it asks | The answer |
| --- | --- | --- |
| Action | Work only a person can do: accounts, secrets, their own machine | Done, with optional instructions |
| Instruction | A decision or information | Text, or one of its choices |
| Retry | Checks are out of fixes | Try again, with optional instructions, or Stop |
| None | A choice the workflow puts | Two buttons the workflow names, such as Deploy and Don't deploy, else Approve and Decline |

An agent gives only the first two. Retry is fact's own: nothing is approved there, and a person who only wants another
try has nothing to say.

The cards and their buttons are in [the inbox](ui-inbox.md).

A person asked for an action does it and answers Done. The session then resumes, told it was done, to check what it can
and carry on. A run that then has nothing to change ends `nothing_to_do` ([runs](runs.md)).

A loop out of attempts after the PR is open (CI, base merges) opens no gate. The run ends `needs_human`, and the task's
hold says why.

## Asking on the task

A person is asked on the task itself, never only in fact.

1. A session that is `blocked` gives its human need and what it asks. An agent never waits inside its step: it ends the
   step, and the gate waits.
2. fact posts it on the issue, saying to answer by mentioning the App, and adds `fact:needs-human`.
3. The run goes into a [long wait](runs.md).

A session blocked with a blocker and no question asks the blocker as it stands. One that says nothing ends the run
`needs_human` with no gate.

### Answering on the issue

Only a maintainer's comment that mentions the App (`@sofact-dev`) answers, so people can discuss on the issue without
waking the run. An `answer` session reads the question and every such comment since the gate opened, and decides:

- `continue`: the blocked session resumes with its instructions, and `fact:needs-human` goes;
- `ask`: it replies on the issue and the run keeps waiting;
- `stop`: the run ends `needs_human`.

An `answer` session that fails changes nothing: the run waits for the next mention, or the inbox.

### Answering in fact

An answer in the inbox works for any gate and wins over the conversation on the issue. It is the only way for an
internal task, which has no issue.

### Sessions that talk to people

`answer` and `review_reply` ([reviews](reviews.md)) are one library step: collect the maintainers' comments since a
point, run a session with a prompt, post its replies and return its decision.

The session is read only, enforced and not only asked. If it leaves a commit or a changed file, every clone goes back to
where it started, nothing is pushed, its replies are not posted and the step fails.

### A run that fails while it asks

A question outlives its run. When a run ends `failed` with a gate open, whatever made it fail, the gate still waits for
its answer:

- Its card stays where it was, the same card with the same choices, and the run it links says that it failed.
- The task keeps `fact:needs-human`, so nothing starts it before the answer.
- The answer releases the task and goes, with the question, to its next run as
  [instructions](#instructions-for-the-next-run). That run starts from the pushed branch with the handoff note, like any
  other.
- Nobody reads the issue for the run any more, so fact comments there that the run failed and that the answer is given
  in fact.

Any other end closes its gates.

Why: the person was asked something and still has to say it. Closing the question with the run left a held task that no
longer said what it needed. Nothing else of the run is kept for it: the branch and the handoff note are what every new
run starts from.

## Question formats

A question is open text, a yes or no, or a call to action such as "merge the base by hand, then continue". It may come
with 2 to 4 options when the task leaves something open, in the shape every [chat's
questions](planning-sessions.md#what-the-agent-asks) have.

The card lists the options as a chat does, the recommended one marked, and one click answers. The issue's comment
numbers them, so a mention that says "2" answers too. Free text always works.

## Talking it through

Every gate has **Chat**: an interactive session about its task and run, with an agent that has the task, the run's state
(its steps, outputs and PRs) and the task's whole conversation.

It is a [chat](ui-chats.md#chats) like any other, on the project's chat workflow, as an internal task of the project.
Chat [starts it](planning-sessions.md#starting) with the click, and the agent says what it would answer and why, and
leaving it and coming back continues it. The gate stays open and can still be answered without it.

The agent looks up the run's logs and transcripts itself, [through fact's API](chat-access.md). It reads the code on the
run's branch and changes nothing on it. A change made there would have to pass the checks and the review again; what
should change goes to the run as instructions instead.

Its usual outcome is the gate's answer: the instructions the person and the agent agreed on, which resume the run as an
approval with a note does. The person sends it with the [chat's main button](ui-chats.md#an-answer). When the talk shows
that the task itself is wrong, it can [end in a plan](planning-sessions.md#a-plan) instead.

A yes or no is often too thin to unblock a run.

## The task's conversation

Every question and every answer joins the task's conversation, across all its runs, wherever it was given: the inbox, a
mention, an interactive session, a note on a gate, an instruction. Each message keeps its source and its author.

Later sessions of the task read it whole, so nothing a person said is asked again.

A note on an approval is an instruction to the next session, and wins over the task's text where they disagree.

## Instructions

An instruction is text a person sends to a running run. It reaches one session, once: the one running now, or else the
next.

- It arrives as a new message at the earliest point the harness allows, after the tool calls in flight or as the turn
  that follows. Nothing is interrupted and no work is lost.
- The workflow keeps each instruction in its state, and the session's own events are the proof it was taken, so a
  worker's restart neither loses nor repeats one.
- The run shows each as queued or delivered.

An answer to a question goes to the run that asked, or to the task's next run when that one
[failed](#a-run-that-fails-while-it-asks). The reason of a stop only explains, and reaches the next run in its handoff
note.

## Instructions for the next run

With no run going, a person gives instructions with Done, Reschedule or Run now. fact keeps them, with their author and
time, and every agent session of the task's next run receives them; no later run does.

They are not written into the task's body, nor posted as an issue comment: agents never read issue comments, which
anyone can write.

Mark ready takes none. A person changes a task through a planning session.
