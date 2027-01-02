"""The PR side of the `Standard` test fakes: push, CI, merge, base sync, review wait and replies, scripted per test."""

from dataclasses import dataclass, field

from fact.core.activity_contract import (
    BRANCH_HEADS,
    CHECKPOINT,
    CLASSIFY_SIGNALS,
    COLLECT_COMMENTS,
    DESCRIBE_CHANGE_SET,
    LABEL_CHANGE_SET,
    MERGE_CHANGE_SET,
    OPEN_CHANGE_SET,
    POST_COMMENT,
    POST_REPLIES,
    PUSH_BRANCH,
    PUSH_SECRET_REFUSED,
    REQUEST_REVIEW,
    SYNC_BASE,
    UPDATE_CHANGE_SET,
    WAIT_FOR_CI,
    WAIT_FOR_REVIEW,
    WORKTREE_STATES,
    WRITE_FAILURE_LOGS,
)
from fact.core.activity_specs import NOTHING_YET
from fact.core.change_set_inputs import (
    CIPoll,
    ClassifySignalsInput,
    DescribeChangeSetInput,
    LabelChangeSetInput,
    MergeAnswer,
    MergeChangeSetInput,
    MergeResult,
    OpenChangeSetInput,
    PRDescription,
    UpdateChangeSetInput,
    UpdateChangeSetResult,
    WaitForCIInput,
)
from fact.core.classification import ChangedPath, ClassifySignal
from fact.core.enums import StepOutcome
from fact.core.git_inputs import BranchHeadsInput, CheckpointInput, CheckpointResult, PushBranchInput, SyncBaseInput
from fact.core.review_inputs import (
    CollectCommentsInput,
    Comment,
    PostCommentInput,
    PostRepliesInput,
    RequestReviewInput,
    ReviewEvent,
    ReviewEventType,
    WaitForReviewInput,
)
from fact.core.step_inputs import FailureLogsInput
from fact.core.types import BranchHead, PRRef, StepResult
from fact.worker.activities.classify import PATH_SIGNALS, matches
from fact.worker.activities.failure_logs import FAILURE_LOGS_DIR, log_name
from standard_inputs import PR, REPO
from temporalio import activity
from temporalio.exceptions import ApplicationError, ApplicationErrorCategory

SyncScript = str  # `up_to_date`, `merged` or `conflicted`: one `sync_base` result


CI_LOG = "runs/r/wait_for_ci/1/job-1.log"  # the failed job's whole log, in the artifact store
APPROVAL_RUN = f"https://github.com/{REPO}/actions/runs/9"  # where a person reviews the waiting deployment
APPROVAL_WAIT = {"check": "plan", "environment": "railway-plan", "url": APPROVAL_RUN}


@dataclass
class FakePRSteps:
    """Scripted PR steps. Scripts are consumed in order; once empty, each falls back to its plain default."""

    broken: str | None = None  # name of an activity that raises a non-retryable error
    ci_failures: int = 0  # `wait_for_ci` steps that fail before one passes
    ci_conflicts: int = 0  # `wait_for_ci` steps that find the PR conflicting with its base, before the rest
    ci_timed_out: bool = False  # `wait_for_ci` gives up on a CI that never finishes
    ci_pending_polls: int = 0  # polls of each wait for CI that find checks still running, before it ends
    review_pending_rounds: int = 0  # rounds of each wait for review that find nothing yet, before its event
    fix_ci_commits: bool = True  # False: a `fix_ci` session that passes but commits nothing, so the head stays
    ci_job_id: int | None = 1  # the failed check's Actions job; None: another App's check, which no re-run reaches
    pr_state: ReviewEventType = "merged"  # what `wait_for_review` sees on each PR once `review_script` is empty
    review_script: list[ReviewEventType] = field(default_factory=list)  # first `wait_for_review` events, on the PR
    comments: list[Comment] = field(default_factory=list)  # what `collect_comments` reads
    ci_failures_after_approval: int = 0  # `wait_for_ci` failures once `wait_for_review` returned an approval
    ci_conflicts_after_approval: int = 0  # likewise, `wait_for_ci` steps that find the PR conflicting
    ci_approval_waits: int = 0  # green `wait_for_ci` steps with a job still waiting for a deployment approval
    ci_failures_after_settled: int = 0  # `wait_for_ci` failures once `wait_for_review` returned `approval_settled`
    read_head: str | None = None  # the head `open_change_set` reads instead of the pushed one (a push in between)
    foreign_head: bool = False  # `wait_for_review` sees the head `theirs` (someone took the branch over)
    ci_head: str | None = None  # the PR head each `wait_for_ci` poll reads; one outside `own_heads` ends the wait
    merges: bool = True  # whether `merge_change_set` merges; False: GitHub refuses, so the run waits for a person
    merge_reason: str = "PR 7 was not merged: CI not green: e2e"  # why, whenever `merge_change_set` does not merge
    merge_script: list[MergeResult] = field(default_factory=list)  # first `merge_change_set` results, before `merges`
    sync_script: list[SyncScript] = field(default_factory=list)  # first `sync_base` results, then `up_to_date`
    merge_changes_setup: bool = False  # whether a merge `sync_base` made or verified changed what setup reads
    signals: list[ClassifySignal] = field(default_factory=list)  # what `classify_signals` raises
    # the PR's files on GitHub: `classify_signals` also raises the path signals the input's globs match
    changed_paths: list[str] = field(default_factory=list)
    checkpoints: list[CheckpointResult] = field(default_factory=list)  # first `checkpoint` results, then nothing pushed
    update_warning: str | None = None  # what `update_change_set` says it scrubbed
    push_refused: str | None = None  # `push_branch` refuses its commits for a secret the runner holds, saying this
    # what the first read-only checkpoints (`converse` and `redescribe` sessions', {}: nothing) find changed, refusing it; then nothing changed
    changed_read_only: list[dict[str, list[str]]] = field(default_factory=list)
    calls: list[tuple[str, object]] = field(default_factory=list)
    merge_results: list[tuple[str, MergeResult]] = field(default_factory=list)
    queues: list[tuple[str, str]] = field(default_factory=list)  # (activity, the task queue it ran on)

    def _call(self, name: str, spec: object) -> None:
        self.calls.append((name, spec))
        self.queues.append((name, activity.info().task_queue))
        if name == self.broken:
            msg = f"{name} is broken"
            raise ApplicationError(msg, non_retryable=True)

    def of(self, name: str) -> list:
        return [arg for n, arg in self.calls if n == name]

    @activity.defn(name=PUSH_BRANCH)
    async def push_branch(self, spec: PushBranchInput) -> str:
        self._call(PUSH_BRANCH, spec)
        if self.push_refused is not None:
            raise ApplicationError(self.push_refused, type=PUSH_SECRET_REFUSED, non_retryable=True)
        fixed = len(self.of(PUSH_BRANCH)) - 1 if self.fix_ci_commits else 0
        return PR.head_sha if fixed == 0 else f"fix{fixed}"  # the head `open_change_set` then reads

    @activity.defn(name=OPEN_CHANGE_SET)
    async def open_change_set(self, spec: OpenChangeSetInput) -> list[PRRef]:
        self._call(OPEN_CHANGE_SET, spec)
        pushes = len(self.of(OPEN_CHANGE_SET))
        fixed = pushes - 1 if self.fix_ci_commits else 0
        head = self.read_head or (PR.head_sha if fixed == 0 else f"fix{fixed}")
        return [PR.model_copy(update={"head_sha": head})]

    @activity.defn(name=DESCRIBE_CHANGE_SET)
    async def describe_change_set(self, spec: DescribeChangeSetInput) -> PRDescription:
        """Describe as the default template does, in short: the summary, then the criteria and checks it got."""
        self._call(DESCRIBE_CHANGE_SET, spec)
        criteria = ", ".join(c.text for c in spec.criteria)
        return PRDescription(title=spec.title, body=f"{spec.summary}\n\ncriteria: {criteria}")

    @activity.defn(name=WRITE_FAILURE_LOGS)
    async def write_failure_logs(self, spec: FailureLogsInput) -> dict[str, str]:
        self._call(WRITE_FAILURE_LOGS, spec)
        return {key: f"{spec.handle.root}/{FAILURE_LOGS_DIR}/{log_name(key)}" for key in spec.logs}

    @activity.defn(name=WAIT_FOR_CI)
    async def wait_for_ci(self, spec: WaitForCIInput) -> CIPoll:
        """One poll: still running for the first `ci_pending_polls` of each wait, then the scripted end."""
        self._call(WAIT_FOR_CI, spec)
        if self.ci_head is not None and self.ci_head not in spec.own_heads:  # as the activity: the push ends the wait
            head = BranchHead(repo=REPO, branch="fact/gh-7", sha=self.ci_head, author="octo")
            result = StepResult(outcome=StepOutcome.NEEDS_HUMAN, summary="the branch was taken over")
            return CIPoll(result=result, done=True, head=head)
        if spec.poll <= self.ci_pending_polls:
            return CIPoll(done=False)
        return CIPoll(result=self._ci_result(), done=True)

    def _ci_result(self) -> StepResult:
        if self.ci_conflicts > 0:
            self.ci_conflicts -= 1
            outputs = {"checks": 0, "conflict": True}
            return StepResult(outcome=StepOutcome.FAILED_CHECKS, summary="conflicts with its base", outputs=outputs)
        if self.ci_timed_out:
            outputs = {"timed_out": True}
            return StepResult(outcome=StepOutcome.FAILED_CHECKS, summary="CI still running", outputs=outputs)
        if self.ci_failures > 0:
            self.ci_failures -= 1
            failure = {
                "name": "test (windows)",
                "conclusion": "failure",
                "url": "https://ci/1",
                "log_excerpt": "E boom",
            }
            failure["log_ref"] = CI_LOG
            if self.ci_job_id is not None:
                failure["job_id"] = self.ci_job_id
            return StepResult(outcome=StepOutcome.FAILED_CHECKS, summary="1 failed", outputs={"failures": [failure]})
        if self.ci_approval_waits > 0:
            self.ci_approval_waits -= 1
            outputs = {"checks": 2, "awaiting_approval": [APPROVAL_WAIT]}
            return StepResult(outcome=StepOutcome.PASSED, summary="1 CI checks passed; plan waits", outputs=outputs)
        return StepResult(outcome=StepOutcome.PASSED, summary="CI passed")

    @activity.defn(name=WAIT_FOR_REVIEW)
    async def wait_for_review(self, spec: WaitForReviewInput) -> list[ReviewEvent]:
        """See a PR `merge_change_set` merged as merged; else the next scripted event, on the PR's current head."""
        self._call(WAIT_FOR_REVIEW, spec)
        if activity.info().attempt <= self.review_pending_rounds:  # Temporal polls again after `REVIEW_POLL`
            msg = "nothing yet"
            raise ApplicationError(msg, type=NOTHING_YET, category=ApplicationErrorCategory.BENIGN)
        merged = any(n == MERGE_CHANGE_SET and r == "merged" for n, r in self.merge_results)
        review_event_type: ReviewEventType = (
            "merged" if merged else self.review_script.pop(0) if self.review_script else self.pr_state
        )
        review_id = (
            100 + len(self.of(WAIT_FOR_REVIEW))
            if review_event_type in {"approved", "changes_requested", "commented"}
            else None
        )
        if review_event_type == "approved":
            self.ci_failures += self.ci_failures_after_approval
            self.ci_conflicts += self.ci_conflicts_after_approval
        if review_event_type == "approval_settled":
            self.ci_failures += self.ci_failures_after_settled
        if self.foreign_head and "theirs" not in spec.own_heads:  # as the activity: before any review
            head = BranchHead(repo=REPO, branch="fact/gh-7", sha="theirs", author="octo")
            pr = spec.prs[0].model_copy(update={"head_sha": "theirs"})
            return [ReviewEvent(pr=pr, review_event_type="taken_over", head=head)]
        prs = list(spec.prs)
        return [
            ReviewEvent(
                pr=pr, review_event_type=review_event_type, review_id=review_id, reviewer="octo", commit_id=pr.head_sha
            )
            for pr in prs
        ]

    @activity.defn(name=COLLECT_COMMENTS)
    async def collect_comments(self, spec: CollectCommentsInput) -> list[Comment]:
        self._call(COLLECT_COMMENTS, spec)
        return self.comments

    @activity.defn(name=POST_REPLIES)
    async def post_replies(self, spec: PostRepliesInput) -> int:
        self._call(POST_REPLIES, spec)
        return len(spec.replies)

    @activity.defn(name=POST_COMMENT)
    async def post_comment(self, spec: PostCommentInput) -> bool:
        self._call(POST_COMMENT, spec)
        return True

    @activity.defn(name=REQUEST_REVIEW)
    async def request_review(self, spec: RequestReviewInput) -> None:
        self._call(REQUEST_REVIEW, spec)

    @activity.defn(name=MERGE_CHANGE_SET)
    async def merge_change_set(self, spec: MergeChangeSetInput) -> MergeAnswer:
        self._call(MERGE_CHANGE_SET, spec)
        result: MergeResult = self.merge_script.pop(0) if self.merge_script else "merged" if self.merges else "refused"
        self.merge_results.append((MERGE_CHANGE_SET, result))
        return MergeAnswer(result=result, reason="" if result == "merged" else self.merge_reason)

    @activity.defn(name=BRANCH_HEADS)
    async def branch_heads(self, spec: BranchHeadsInput) -> dict[str, str]:
        self._call(BRANCH_HEADS, spec)
        return dict.fromkeys(spec.handle.repos, "start")

    @activity.defn(name=WORKTREE_STATES)
    async def worktree_states(self, spec: BranchHeadsInput) -> dict[str, str]:
        self._call(WORKTREE_STATES, spec)
        return dict.fromkeys(spec.handle.repos, "tree")

    @activity.defn(name=CHECKPOINT)
    async def checkpoint(self, spec: CheckpointInput) -> CheckpointResult:
        self._call(CHECKPOINT, spec)
        if spec.read_only and self.changed_read_only and (outside := self.changed_read_only.pop(0)):
            return CheckpointResult(recorded=True, refused="nothing was pushed", outside=outside)
        return self.checkpoints.pop(0) if self.checkpoints else CheckpointResult()

    @activity.defn(name=SYNC_BASE)
    async def sync_base(self, spec: SyncBaseInput) -> StepResult:
        self._call(SYNC_BASE, spec)
        state = self.sync_script.pop(0) if self.sync_script else "up_to_date"
        if state == "conflicted":
            outputs = {"merged": [], "conflicts": {REPO: ["docs/ARCHITECTURE.md"]}}
            return StepResult(outcome=StepOutcome.FAILED_CHECKS, summary="1 files conflict", outputs=outputs)
        merged = state == "merged" or spec.verify_only  # a verified merge: one a resolve session concluded
        inputs = {REPO: ["uv.lock"]} if merged and self.merge_changes_setup else {}
        outputs = {"merged": [REPO] if state == "merged" else [], "conflicts": {}, "setup_inputs": inputs}
        return StepResult(outcome=StepOutcome.PASSED, summary=state, outputs=outputs)

    @activity.defn(name=CLASSIFY_SIGNALS)
    async def classify_signals(self, spec: ClassifySignalsInput) -> list[ClassifySignal]:
        self._call(CLASSIFY_SIGNALS, spec)
        found = []
        for name, globs in PATH_SIGNALS:
            flagged = [ChangedPath(repo=REPO, path=p) for p in self.changed_paths if matches(p, getattr(spec, globs))]
            found += [ClassifySignal(name=name, paths=flagged)] if flagged else []
        return [*self.signals, *found]

    @activity.defn(name=UPDATE_CHANGE_SET)
    async def update_change_set(self, spec: UpdateChangeSetInput) -> UpdateChangeSetResult:
        self._call(UPDATE_CHANGE_SET, spec)
        return UpdateChangeSetResult(warning=self.update_warning)

    @activity.defn(name=LABEL_CHANGE_SET)
    async def label_change_set(self, spec: LabelChangeSetInput) -> None:
        self._call(LABEL_CHANGE_SET, spec)
