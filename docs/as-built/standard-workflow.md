# fact's Standard workflow

What `.fact/workflows/standard.py` does with a task, from the first session to the merge. It is fact's own workflow, and
the one a project extending the `stock` base runs. Its steps are explained in [workflows](workflows.md) and its PR half
in [change sets](change-sets.md) and [CI and review](ci-and-review.md); the intended design is
[standard-workflow](../spec/standard-workflow.md).

The class declares the steps and their order, and the framework runs the rest of the run around them. Why: [The
framework owns the lifecycle, the project owns the
graph](../adr/2026-11-27-framework-owns-the-lifecycle-project-owns-the-graph.md).

There is no plan gate: the `fact:ready` label is the approval.

fact's route hook sends every task to it. Every session, the framework's own included, but those an experiment moves,
runs Claude Code on Opus when the machine that runs it can use it, else Codex on Astra, `gpt-6.3-astra` (`OPUS_OR_ASTRA`
of `.fact/workflows/_harnesses.py`, [a list of harnesses](agent-sessions.md#chosen-from-what-the-machine-has));
`standard.yaml` sets only prompts and fix limits. A run forced onto a variant of the `coder` experiment
(`.fact/project.yaml`, all at probability 0: `codex_sol` and `codex_astra`, Codex on the model their payload names, and
`pi`) runs implement, the checks' fixes, address and `ship`'s sessions on that variant's harness, in `rework` too, and
review and learn on the workflow's ([experiments and benchmarks](experiments-and-benchmarks.md)).

Half of the trivial and standard runs have their code written by their provider's other model: Sonnet on Claude Code
(the `sonnet_coder` experiment), Sol, `gpt-6.2-sol`, on Codex (`sol_coder`). The variant runs implement, the checks'
fixes and address, in `rework` too. Review, learn and every session of `ship` stay on the workflow's harness, since a
harness given to `ship`'s call would move classify as well. A complex run reads `sonnet_coder_complex` or
`sol_coder_complex` instead, at probability 0, so it codes on the other model only when a person forces it. A run with a
`coder` variant reads none of them.

The experiment is read as each of those sessions starts, once its machine is known (`Standard._provider_coder`, a
chooser). So a run is exposed to a provider's experiment only when that provider writes its code, and one that moves to
a pool of the other provider goes on with that one's variant or default, exposed to its experiment too.

## The path of a run

1. The framework prepares and sets up the workspace before the first step that needs it. A failed setup ends the run
   `needs_human`. A resumed branch behind its base takes the base once it is set up, and setup runs again only when that
   merge changed a file setup reads.
2. `implement` works the task to its acceptance criteria.
3. `checks` runs lint, which fixes and commits what it can, then test, each its own stage, and `fact_check` when the
   change touches `.fact/`. Failures go to a fix session, at most 3.
4. `review` reads the change against the acceptance criteria and the repository's rules. It writes nothing.
5. `address` runs when a criterion is unmet or a finding is medium or high. It fixes them, then the checks loop again.
   There is one review round.
6. `learn` updates the docs on the branch. It may change only `docs/**` and `**/*.md`.
7. `ship` opens the PR, gets CI green, describes the change again from its final diff, then merges it or waits for a
   person.

A writing session ends with a checkpoint that pushes its commits to the task branch ([pushes](pushes.md)).

## When a step does not pass

Every agent step but `learn` is required. One that does not pass ends the run: `needs_human` when the agent is blocked,
`failed` when it errored, hit a limit or gave an answer that does not parse.

A `learn` that does not pass leaves the docs as they were, and the run goes on. One that changed another path is
restored to where it started and pushes nothing.

Out of fixes, `checks` asks a person at the `needs_human` gate. Try again loops the checks, with the person's note for
the next fix session; Stop stops the run. No PR exists yet.

Out of CI fixes (2), or still in conflict after 5 base merges, the run ends `needs_human` with its PR open and no gate.
The run's end says which stage gave up, and so does the hold on the task.

A session blocked on a question, or on something only a person can do, asks on the task and resumes with the answer
([agent sessions](agent-sessions.md)). A person who answers stop ends the run `needs_human`.

## The PR's text

The title and summary are the `implement` session's. An `address` session replaces them only when it answers a `title`,
which it does when its change alters what the PR does. Fix and `learn` sessions never write them.

Once CI is green, `ship`'s `redescribe` session (`describe_change.md`) reads the final diff and replaces the title, the
summary, the assumptions and the criteria's verdicts, and fact updates the PR. It runs again after a rework ([change
sets](change-sets.md#described-again-once-ci-is-green)).

The body fills `.fact/templates/pr_body.md`, else the default template: the summary, the assumptions, the task with its
criteria as last judged, the checks. The framework adds the run link and the issue it closes.

## A run without a change

A run whose `implement` changed nothing, such as a design or an investigation, runs no check, `review`, `address`,
`learn` or `ship`. It pushes nothing and opens no PR.

It files its follow-ups and ends `succeeded` with its `tasks` output, or `nothing_to_do` when it left none.

## Merging

Once CI is green a classify session rates the change, and `ship` merges it, squashed, whatever the rating
(`on_green="merge_all"`). When the rating asked for a review, the reasons are in the PR's `## Review` and nobody is
told.

Four things still wait for a person before the merge: a change touching one of the project's
`review_before_merge_paths`, an acceptance criterion `redescribe` found unmet, a change both the classify session and
the [classifier](#the-classifier) ask a review for, and a CI job waiting for someone to approve its deployment.

fact's own `review_before_merge_paths` (`classify:` in `.fact/project.yaml`) are the CI, deploy and Docker files, which
run with production secrets, the code that guards secrets and sign-in, and `api_compat.py`. It lists no
`always_review_paths`.

An ambiguous spec does not ask for a review by itself (`review_spec_ambiguous=False`): the classify session weighs it. A
classify session without a valid answer does.

A change set that waits, or whose merge was [refused](change-sets.md#merge), is labelled `fact:needs-review`.
`prs_ready` goes out with the reasons, a review of each PR is [requested on GitHub](ci-and-review.md#who-is-asked), and
each PR follows GitHub's review flow:

- an approval merges that PR once CI is green on its head. It holds through fact's own pushes, so a CI fix or a base
  merge needs no second approval, up to 5 base merges;
- a review requesting changes gets a `review_reply` session whose replies fact posts. When that session decides to
  implement, the run goes through implement, checks, review and learn again on the same PR, then CI, and the change is
  described again, never classified again. The reviewer is asked again either way;
- a Comment review gets replies only, and the PR waits again.

All of a run's waits for review share 30 days. After that the run fails.

The base is merged into the run's branch only when GitHub says the PR conflicts or is out of date, never because the
base moved on.

A CI fix that commits nothing still reads CI again, since a person may have re-run it, and counts as a fix. A fix during
which the branch took the base is not counted: CI is read on the new head, and a fresh fix follows if it is red.

A PR whose head is a commit the run did not push ends the run `needs_human`: someone else took the branch over.

## The classifier

`ship`'s classifier asks a decision model on OpenRouter (`CLASSIFIER_MODEL` in `_classifier.py`, beside `standard.py`)
the classify session's three questions, each a probability of yes, about the task, its criteria and the whole diff. The
PR's `## Review` compares the two; a change both ask a review for [waits for a person](change-sets.md#the-classifier).
Neither is told that size is a risk.

It needs `OPENROUTER_API_KEY` on the runner. Without it, or when the call fails, the answer is invalid or the change is
over the model's context, the section says so. The diff is never cut: one surely over the context (a token per 4
characters) is not sent, and a nearer miss is OpenRouter's refusal.

The script holds a key and reads a clone the run's agents wrote. So it is inline in the workflow's code, never a file of
the clone, runs as `python3 -I` outside the clones, and takes the key out of its environment before it starts git, with
external diff, textconv and fsmonitor off.

It reports what the call used as soon as the reply is read, before its answers are checked, since a call whose answer is
no use is billed too: the model, the tokens and the cost OpenRouter's reply gives. On a provider's own key (`is_byok`)
that cost is OpenRouter's fee alone, so the provider's is added, and without it the cost is unknown. A reply without
usable usage reports nothing and still gives its answer.

A project extending `stock` gets it too, on its own key.

## How it ends

| Outcome | When |
| --- | --- |
| `succeeded` | Every PR is merged (change set `merged`), or closed, one of them unmerged (`closed`); or the run only filed follow-ups. |
| `nothing_to_do` | It produced nothing, or the agent said there was nothing to do. |
| `needs_human` | An agent stayed blocked, setup failed, or CI or the base merge gave up. |
| `failed` | A session errored or gave no valid answer, or the wait for review ran out. |
| `stopped` | A person stopped it. |

The framework sends `run_failed` for `failed` and `needs_human`. The workflow itself sends two, at the end of `steps()`
(`_tell`): a warning with the agent's reason when there was nothing to change, whoever started the run, and an info
linking the PR when fact merged every PR of a run a person started. Everything else that happens at a run's end, the
handoff note included, is in [run lifecycle](run-lifecycle.md).
