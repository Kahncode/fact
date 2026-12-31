"""More of the `Standard` test fakes: `rerun_ci` and `file_follow_ups`, scripted per test, and `write_fact_docs`."""

from dataclasses import dataclass, field

from fact.core.activity_contract import FILE_FOLLOW_UPS, RERUN_CI, WRITE_FACT_DOCS
from fact.core.ci_reruns import RerunCIInput, RerunCIResult
from fact.core.fact_docs import WriteFactDocsInput
from fact.core.follow_ups import FileFollowUpsInput, FileFollowUpsResult
from temporalio import activity

RERUN_STEP = "step-rerun"


@dataclass
class FakeRerunSteps:
    """`rerun_ci` re-runs every job it is given, unless `rerun_refused` says why GitHub refused; filing creates keys."""

    rerun_refused: str | None = None
    filed: list[str] = field(default_factory=list)  # the keys `file_follow_ups` created, in order

    @activity.defn(name=RERUN_CI)
    async def rerun_ci(self, spec: RerunCIInput) -> RerunCIResult:
        self._call(RERUN_CI, spec)
        if self.rerun_refused is not None:
            return RerunCIResult(refused=self.rerun_refused, step_id=RERUN_STEP)
        outputs = {"cause": spec.cause.cause, "jobs": [j.job_id for j in spec.jobs]}
        return RerunCIResult(jobs=[j.job_id for j in spec.jobs], step_id=RERUN_STEP, outputs=outputs)

    @activity.defn(name=WRITE_FACT_DOCS)
    async def write_fact_docs(self, spec: WriteFactDocsInput) -> None:
        self._call(WRITE_FACT_DOCS, spec)

    @activity.defn(name=FILE_FOLLOW_UPS)
    async def file_follow_ups(self, spec: FileFollowUpsInput) -> FileFollowUpsResult:
        self._call(FILE_FOLLOW_UPS, spec)
        tasks = spec.proposal.create if spec.proposal is not None else []
        created = {t.ref: f"gh:acme/widget#{100 + len(self.filed) + i}" for i, t in enumerate(tasks)}
        self.filed += created.values()
        return FileFollowUpsResult(created=created, appended=list(dict.fromkeys(a.key for a in spec.appends)))
