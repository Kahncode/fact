"""
Path limits of the checkpoints (`fact.sdk.checkpoints`): what a step may change, and the step ended when it did not.

A step limited to paths (`Agent(paths=...)`) wraps its sessions in `limit_to` and `unlimit`: `limit_to` reads each
clone's head (the `branch_heads` activity; a read-only one also the tree of its files, `worktree_states`), and every checkpoint until `unlimit` (its own, and a long wait's during
it) passes the paths and those heads to the activity. One that finds a path outside them restores the clones to those
heads and pushes nothing (`fact.worker.path_limit`); `unlimit` returns the paths it refused, for the step to end
failed (`refuse_step`: `failed_error`, the paths in its outputs as `outside_paths`). A read-only session (`fact.sdk.read_only`)
is limited the same way with no path allowed (`limit_to((), read_only=True)`): any commit or any uncommitted or
untracked file is refused. A long wait's checkpoint refuses nothing: it undoes only what the step changed outside the
limit and pushes the rest (`CheckpointInput.before_wait`, `fact.sdk.long_waits`). A chat's turns
(`Interactive(chat_paths=True)`) are limited to the planning paths and to `.fact/**` of the project's home, whose
repository is `fact_home` for the whole chat: each checkpoint then says what the chat changes there (`fact_tree`).
"""

from dataclasses import dataclass, field

from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_contract import BRANCH_HEADS, RECORD_STEP_OUTCOME, WORKTREE_STATES
    from fact.core.enums import StepOutcome
    from fact.core.git_inputs import BranchHeadsInput
    from fact.core.payload_text import limit_text
    from fact.core.step_inputs import StepOutcomeInput
    from fact.core.types import SUMMARY_MAX_BYTES, StepResult
    from fact.sdk.component import Component


@dataclass
class _Limit:
    """The paths a step may change (none, `read_only`), the clones' heads at its start, and what was refused so far."""

    paths: tuple[str, ...]
    since: dict[str, str]
    read_only: bool = False
    planning: bool = False  # read-only: a planning checkpoint keeps it too, a chat that discusses first
    chat: bool = False  # `paths` are the planning paths, and the home's `.fact/` is allowed too
    trees: dict[str, str] = field(default_factory=dict)  # read-only: each clone's files at its start
    outer: _Limit | None = None  # the limit this one runs within (a limited step's question answered by `converse`)
    outside: dict[str, list[str]] = field(default_factory=dict)


class PathLimitSteps(Component):
    """The checkpoints' path limit (`CheckpointSteps` extends it): `limit_to`, `unlimit` and `refuse_step`."""

    fact_home: str | None = None  # a chat that may change its home's `.fact/`: that repository
    fact_tree: str | None = None  # what it changes there, as the last checkpoint read it (`CheckpointResult.fact_tree`)
    limit: _Limit | None = None  # the running step's paths (`Agent(paths=...)`, `converse`); None: any path

    async def limit_to(
        self, paths: tuple[str, ...], *, read_only: bool = False, planning: bool = False, chat: bool = False
    ) -> None:
        """
        Limit every checkpoint until `unlimit` to `paths`, restoring the clones' heads of now when one is outside.

        With `read_only` no path is allowed (`paths` must be empty): any change at all is refused. It also reads each
        clone's files as they are (`worktree_states`), so changes another step left uncommitted before it are neither
        counted nor undone. A planning checkpoint keeps a read-only limit only with `planning` (a chat that discusses
        first, `Interactive(discusses_first=True)`). With `chat`, `paths` are the project's planning paths, maybe none,
        and `fact_home`'s `.fact/**` is allowed beside them. Limits nest: one
        set while another runs (a `converse` answering a limited step's question) replaces it until its `unlimit`.
        """
        if read_only and paths:
            msg = "a read-only limit allows no path"
            raise ValueError(msg)
        if not read_only and not paths and not chat:
            msg = "a path limit needs paths, or `read_only` to allow none"
            raise ValueError(msg)
        handle = await self.run.workspace()
        spec = BranchHeadsInput(handle=handle)
        since = await self.run.activity(BRANCH_HEADS, spec, dict)
        trees = await self.run.activity(WORKTREE_STATES, spec, dict) if read_only else {}
        self.limit = _Limit(
            paths=paths,
            since={str(k): str(v) for k, v in since.items()},
            read_only=read_only,
            planning=planning,
            chat=chat,
            trees={str(k): str(v) for k, v in trees.items()},
            outer=self.limit,
        )

    def unlimit(self) -> dict[str, list[str]]:
        """
        End the limit; return the paths outside it its checkpoints refused (repository -> paths), empty if none.

        The limit it ran within, if any, holds again.
        """
        limit = self.limit
        self.limit = limit.outer if limit is not None else None
        return limit.outside if limit is not None else {}

    async def refuse_step(
        self, stage_id: str, step: StepResult, outside: dict[str, list[str]], paths: tuple[str, ...] = ()
    ) -> StepResult:
        """
        End a limited step whose checkpoints refused `outside` (`unlimit`'s) `failed_error`, naming those paths.

        `paths` are the step's allowed paths, none for a read-only session. A step that did not pass keeps its
        outcome. The outputs gain `outside_paths` (repository -> paths), recorded on the step's row when the activity
        created one (`step_id`).
        """
        run = self.run
        listed = "; ".join(f"{name}: {', '.join(changed)}" for name, changed in outside.items())
        if paths:
            summary = f"{stage_id} changed paths outside {', '.join(paths)}, so nothing was pushed: {listed}"
        else:
            summary = f"{stage_id} is read-only but changed the workspace, so it was restored: {listed}"
        outcome = StepOutcome.FAILED_ERROR if step.outcome == StepOutcome.PASSED else step.outcome
        outputs = step.outputs | {"outside_paths": outside}
        corrected = step.model_copy(
            update={"outcome": outcome, "summary": limit_text(summary, SUMMARY_MAX_BYTES), "outputs": outputs}
        )
        workflow.logger.warning("%s", corrected.summary)
        run.human.note_outcome(stage_id, run.attempts(stage_id), outcome)
        if step.step_id is not None:  # the activity created the step's row: record the outcome there
            spec = StepOutcomeInput(run_id=run.input.run_id, step_id=step.step_id, outcome=outcome, outputs=outputs)
            await run.record(RECORD_STEP_OUTCOME, spec)
        return corrected

    def _note_outside(self, outside: dict[str, list[str]]) -> None:
        """Add the paths a checkpoint refused to the running limit's, for `unlimit` to return."""
        if self.limit is None:
            return
        for name, paths in outside.items():
            self.limit.outside[name] = sorted({*self.limit.outside.get(name, []), *paths})
