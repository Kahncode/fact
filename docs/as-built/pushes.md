# Pushes

How a run's commits leave its workspace: the push and its token, the secret check before every push, the checkpoint at
the end of each step that writes, path limits, and the commits a run owns. What a push becomes on GitHub is in [Change
sets](change-sets.md); a planning session's landing is in [Planning](planning.md).

## Where a push runs

Every git command on a run's clone, the push included, runs through `Runner.exec`: on the host with the `local` runner,
in the run's container with `docker`. Nothing of the clone is read on the host with `docker`, and no control activity
opens a clone. Why: [The worker never runs where the agent
runs](../adr/2026-11-28-the-worker-never-runs-where-the-agent-runs.md).

The PR is opened by another activity, which reads the pushed branch's head from GitHub, never from the clone.

Git runs by its absolute path, with the clone's hooks off and, on `docker`, the agent user's and the system's git config
too ([Runners](runners.md), Git in a clone), so a `git`, a hook or a credential helper the agent installed never sees
the write token.

## What a push refuses

The workflow's input names the branch to push, never the clone's `HEAD`. An agent can switch branches in its clone, so
reading the branch there would let it choose what a write token pushes.

`push_branch` refuses, without a retry:

- the repository's default branch, and a branch name that is blank or starts with `-`;
- a clone on another branch, or on a detached `HEAD`;
- a clone whose `remote.origin.url` is not exactly the URL fact cloned from, with no normalising;
- a clone whose own git config sets something that could start a program, redirect the transport or weaken TLS while git
  holds the token: any `http.*`, `url.*`, `credential.*`, `include.*`, `includeIf.*` or `gpg.*`, any `lfs.*` but the
  keys git-lfs writes itself, proxies, push URLs, and the programs of a remote (`UNSAFE_KEYS` and its neighbours in
  `fact.worker.git_push`).

The config check exists because `-c` on the command line cannot take back every setting of the clone's `.git/config`.

fact never force-pushes. A push the remote rejects as not a fast-forward means someone else pushed to the branch, so it
is never retried.

GitHub refuses a push holding a file over its size limit (`GH001`), and would refuse every later push of the branch, so
it is never retried either. fact knows it by the line that names each file, "this exceeds GitHub's file size limit"
(`PushTooLargeError`, with each file, its size and the limit). `GH001` alone does not tell: GitHub also prints it as a
warning for a large file it accepts, in a push that may fail for a reason that passes.

## The URL

Every command that gets the write token names the repository's URL, never a remote. Once pushed, fact sets
`origin/<branch>` to the commit itself, since a push to a URL updates no remote-tracking ref.

An agent can repoint `origin` at another repository the token covers, at a local path, or at an ssh URL whose transport
starts a program of its choice. Naming the URL decides where the token goes. The check on `origin` is still needed,
because later steps read `refs/remotes/origin/*`, which means the run's own repository only if `origin` is that
repository.

## The write token

Only a push, and a planning commit's fetch and branch delete, get a write token: `contents: write` and `workflows:
write`, for the run's repositories alone. GitHub refuses an App's push that touches `.github/workflows/` without
`workflows`.

A token is minted for each push and never cached or shared. It is revoked as soon as the step's pushes end, pushed or
not, so one caught in the sandbox is worth nothing afterwards. A revocation GitHub does not confirm is a warning on the
step, and the token then lasts until it expires, an hour at most.

The token reaches git through that command's environment alone: as `GITHUB_TOKEN`, and as an HTTP header for
`https://github.com/` set with `GIT_CONFIG_COUNT`. It is redacted from every output line. It is never in the URL or in
argv, which process lists and error output show, nor in a git config file, which stays on disk where the agent can read
it.

The same environment empties `credential.helper`, `core.askPass` and `GIT_ASKPASS`. A rejected token then fails the push
instead of prompting, or pushing as the user of a VS Code terminal.

Without a GitHub App the push gets no token. A token the API refuses for good (another project's run, a repository
outside the project, an ended run) fails the push without a retry.

## LFS and hooks

The LFS objects upload first, then `git push --no-verify` runs. LFS objects upload explicitly, so the repository's
pre-push hooks never run. A project's checks belong in `pre-commit` hooks or in check steps.

fact uploads only the LFS objects the pushed commits add, those of earlier unpushed commits included: the push's range
(the same as the secret check's) is read with git alone (`fact.worker.git_lfs`: `rev-list --objects` for blobs under
1024 bytes, then `cat-file --batch-check` and `cat-file --batch`), and every blob that is an LFS pointer names one
object. They go to `git lfs push --object-id <url> <oid>...`, at most 100 per command, which skips any the remote
already has. A push whose commits add no LFS object runs no git-lfs at all.

Why not `git lfs push <url> <branch>`: given a URL rather than a remote's name, git-lfs cannot tell what the remote has,
so on every push it goes through every LFS object of the branch's history. fact names the URL for safety (see above), so
it reads the range itself.

The upload is skipped where git-lfs is not installed: nothing was cleaned into LFS there.

## Timings

The step's log gives how long each part of a push took: the clone's guards, the secret check, LFS and `git push`. A
checkpoint's log also gives the token (getting it and revoking it), the commit of what the clone holds and, for a
planning checkpoint, reading the work branch's changes.

## The secret check

Every push first checks the commits it would send, which are those of the branch that no `origin` remote-tracking branch
has. That range covers a new branch and a resumed one alike. A check that cannot run fails the push: nothing is pushed
unchecked. Its duration is in the step's log.

**betterleaks** scans the range in git mode: fact's git lists its commits, and betterleaks reads them from the clone's
objects itself, with fact's own config and every way a repository has of changing findings turned off. Merges are left
out, and a file over 512 MiB is skipped, as git shows no diff of one. A finding by a rule alone is pushed, with
`outputs.warning` on the step and one `secret_scrubbed` notification.

**Exact values**: the secrets the runner holds, the read tokens it gave the run and the push's own token are searched,
in their encoded forms, in the lines the commits add and in their messages. A match refuses the push. The commits stay
in the clone, and the error names the commit, the file and line, and the secret by name, never its value. fact searches
these itself because only fact knows them.

A merge is read as its combined diff, so only a line new to every parent counts, such as one written while resolving a
conflict. What the parents brought was checked in their own commits.

A push refused for a held secret ends the run `needs_human`.

On `docker`, the betterleaks binary is the pinned Linux one, in a Docker volume mounted read-only in each run's
container. A volume and not a bind mount, because a bind mount would show the container a host path, and the daemon may
be remote; read-only, so the agent cannot replace it. The volume is filled once per version and platform. `fact
cleanup`, and a runner by itself, remove those of versions no remaining version pins (on an installed runner, the
versions still installed), and `fact reset` removes them all ([the factory CLI](factory-cli.md), What a runner removes
by itself). On `local` it is the host's pinned binary.

What fact counts as a secret is in [Secrets](secrets.md).

## Checkpoints

Every `Agent` and `Script` step that writes (the default) ends with a checkpoint: it pushes each clone's task branch
that has commits the run has not pushed. It runs whatever the step's outcome. A stop waits for it, since it is shielded
from the cancellation, so a stopped run or a lost workspace loses no commit.

A checkpoint is only a push. It records no output and touches no PR. It is recorded as a `checkpoint` step only when
there was something to push, or a [file too large for GitHub](#files-too-large-for-github) to warn of.

A clone has new commits when its branch's head is not one the run pushed, not `origin/<branch>` as git last saw it, and
not already on `origin/<default branch>`. The pushed heads alone would not do: a resumed branch nobody committed to
would be pushed again after every step, and each would record a checkpoint. A retry drops the `origin/<branch>` test, so
a clone an earlier attempt pushed is reported too.

| What happens | Result |
| --- | --- |
| A push is not a fast-forward | the branch was taken over: the run ends `needs_human` |
| A held secret is in the commits | the run ends `needs_human` |
| A file is over GitHub's size limit | one try: the run ends `failed`, its summary and handoff note naming each file, its size and the limit; a planning run goes on |
| The clone is refused (`origin`, config) | a warning on the checkpoint step at once; the run goes on |
| Any other failure | retried; on the last attempt a warning, and the run goes on |

Each checkpoint also reports the clones with uncommitted changes, and a clone whose status git cannot read counts as
one. A file the checkpoint's own commit left out as too large does not count. A long wait's checkpoint that leaves one
ends the run `failed`, since the teardown would lose them ([Run lifecycle](run-lifecycle.md)).

A step declared `writes=False` never checkpoints. If it moved a branch's head, its step gets `outputs.warning`.

When fact commits a clone's uncommitted work, it leaves out files too large for GitHub
([below](#files-too-large-for-github)).

A dry run pushes nothing ([Experiments and benchmarks](experiments-and-benchmarks.md)).

### WIP commits

The end checkpoint first commits what each clone holds uncommitted: tracked changes, and untracked files `.gitignore`
does not exclude. It is one commit, made without hooks and pushed like any other, secret check included. No step
inherits another's uncommitted work, and a session that a crash, a timeout or a usage limit ends loses no edit.

- `wip: <stage> #<attempt> ended <outcome>, uncommitted work`: the step did not pass. The [handoff
  note](run-lifecycle.md) names the commit as unfinished work for the next run, until a later push to that repository.
- `wip: <stage> #<attempt> passed with uncommitted work`: the step passed, and gets `outputs.warning`, since its prompt
  asked it to commit.

A clone with a merge or a rebase in progress, or off its task branch, is left as it is: a commit there would record
conflict markers, or be one no push takes. A commit that fails is logged and leaves the clone dirty.

Under a path limit no WIP commit is made: the limit's refusal and reset win.

A long wait's checkpoint (`CheckpointInput.before_wait`) makes one even under a path limit, `wip: <stage> #<attempt>
before a wait, uncommitted work`, since the workspace goes. The handoff note names it as unfinished work like a failed
step's.

A session paused at its step's time or turn limit is checkpointed the same way before it resumes ([Agent
sessions](agent-sessions.md#a-limit-pauses-the-session)), under a path limit too. Its WIP commit reads `ended
stopped_by_monitor`.

### Files too large for GitHub

No commit fact makes of a clone's uncommitted work holds a file over 100 MB (100 MiB, GitHub's limit): a lint step's
fixes, a WIP commit, a planning checkpoint or a landing's commit. `commit_pending` stages everything, unstages the files
whose staged blob is over the limit (`fact.worker.large_files`) and commits the rest, or nothing when nothing else is
staged. It measures what git stores, so a file Git LFS tracks is committed as its pointer whatever its size on disk.

The step warns, naming each file and its size; a WIP checkpoint with nothing to push records its step for the warning.
The files stay in the clone until the workspace is torn down, and do not make it dirty, so they never end a run before a
long wait.

Why: GitHub refuses every push holding such a file, so one committed memory dump lost a run's work. A large file an
agent commits itself, or stages in a merge fact concludes, is not covered. The stock workflows also turn crash dumps off
([Sandboxes](sandboxes.md#a-workflows-arguments)).

### Planning checkpoints

A planning session's checkpoint commits what each clone holds (`docs: planning checkpoint`) and pushes the session's
work branch, fast-forward only ([Planning](planning.md)). A file over GitHub's size limit does not end the session: the
step says it, and so does the conversation, to the person and, with the next message, to the agent, which can take the
file out of the commits not pushed yet. The next checkpoint pushes again.

## Files edited

A step that writes reads each clone's head as it starts. Its end checkpoint, after any WIP commit, lists what the step's
commits changed since: each file with its status, added and removed lines, and diff. It comes from git and not from the
transcript, because agents make most edits through shell commands and each harness edits through different tools, while
git sees every change.

The list is the artifact `runs/<run>/<stage>/<attempt>/changes.json`, scrubbed like any other. A file's diff is cut with
a notice past 50 kB, and all of them together past 200 kB. The step's row holds only the counts (`files_changed`,
`lines_added`, `lines_removed`) and the key (`changes_ref`).

A step that changed nothing, or whose clone git cannot read, records nothing. Neither does a long wait's checkpoint, a
paused session's or a planning one.

## Path limits

`Agent(paths=[globs])` limits what a step may change. The step's checkpoints list the paths its commits touch since its
start (each commit's and the net change, a rename as both its paths) and the uncommitted and untracked ones.

A path outside the globs resets every clone to its head at the step's start and cleans it. Nothing is pushed, the
checkpoint step ends `failed_error`, and so does the agent step, with `outputs.outside_paths`. Only the step's local
commits go: a clone that a checkpoint pushed during the step (a long wait's, a paused session's) is reset to that pushed
commit instead.

Those two checkpoints refuse nothing: they undo what the step changed outside its globs, then commit and push the rest.

The start heads are read by an activity, not taken from what the run pushed, so a reset never drops the commits of an
earlier step whose checkpoint failed. The limit is checked by the checkpoint and not by the agent activity, because a
worker stop skips the activity's end while the checkpoint still pushes.

`Interactive(paths=...)` limits each turn of a session the same way, and `Interactive(chat_paths=True)` limits a chat's
to the planning paths and the home's `.fact/` ([Planning](planning.md#a-fact-change)).

A long wait's checkpoint during a limited step refuses nothing (`undo_outside` in `fact.worker.path_limit`). Each path
outside the globs gets back its content at the step's start, or at the newest commit a long wait pushed since, and is
removed if it had none. When the step's own commits touch such a path, they are undone first with `git reset --soft`,
their other changes kept in the files. The rest is committed and pushed, so no pushed commit holds a path outside the
limit. A read-only step gets back everything it changed, as its refusal does, and the work another step left uncommitted
before it is pushed.

### Read-only sessions

A session that answers people (`converse`: a review reply, an answer on the task) or describes the final change
(`redescribe`, [change sets](change-sets.md#described-again-once-ci-is-green)) runs under a limit that allows no path
(`fact.sdk.read_only`). Any commit or file change is refused and undone the same way, and its answer is dropped: a
`converse` session posts none of its replies.

Such a session also records the tree of each clone's files at its start, uncommitted ones included. Only what it changed
since counts, and a reset puts those files back unstaged, so it never takes away work another step left uncommitted
before it.

Limits nest: a read-only session that answers a limited step's question gives the outer limit back when it ends.

## Heads a run owns

A run owns the commits it pushed and each task branch's remote head when it first prepared its workspace. The latter
makes a resumed branch's earlier commits its starting point. `Run.pushed_heads` holds what `push_branch` returned, never
the head GitHub reads back, so a push landing in between is foreign.

Any other head means someone else pushed to the branch. The run ends `needs_human`, naming the repository, the branch,
the commit and its author. fact never builds on, overwrites or merges a commit it did not push.

fact checks the head wherever it reads one: on a fresh workspace after a long wait, before any step runs; at each poll
for CI, green or red; at each round of the review wait; before it acts on a review; and at a checkpoint whose push is
not a fast-forward.
