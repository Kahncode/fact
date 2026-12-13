"""
Dry runs, a component of the run (`docs/spec/21-experiments-and-benchmarks.md`, Dry runs; `fact.core.dry_run`).

A dry run (`RunInput.dry`) runs any workflow touching nothing outside it. The framework does its part here and in the
places that reach outside:

- `call_activity` never calls an `external` activity (`fact.sdk.activities.dry_stub`), and a checkpoint pushes nothing;
- `ChangeSet` ends at a change ready to open as a PR (`ready`): described, recorded as the run's `result` output with
  the PR's title and body, with no push, PR, CI or review;
- a gate or an agent's question ends the run `needs_human` (`refuse_person`), which is its result;
- follow-ups and a planning proposal stay recorded on their steps, never written;
- at the run's end (`keep_result`, from the lifecycle) each repository's commits since its base are stored as a git
  bundle in the artifact store (the `store_result` workspace activity), named in the `result` output; the lifecycle
  writes no handoff note, reports nothing to the task, notifies no one and posts no cost comment. Commits holding a
  secret the runner holds are never stored (`StoredResult.refused`, as a live push of them is refused): the run ends
  `needs_human`, its workspace kept.

`DryRunSteps` uses the run's `input`, `handle`, `checked_out`, `outputs`, `activity` and `lifecycle.record_output`.
"""

from typing import Any

from temporalio import workflow
from temporalio.exceptions import ActivityError

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_contract import STORE_RESULT
    from fact.core.change_set_inputs import PRDescription
    from fact.core.dry_run import (
        BASES_FIELD,
        BUNDLES_FIELD,
        READY,
        REFUSED_FIELD,
        RESULT_KEY,
        StoredResult,
        StoreResultInput,
    )
    from fact.core.enums import OutputType, RunOutcome
    from fact.core.payload_text import limit_text
    from fact.core.types import SUMMARY_MAX_BYTES, RunOutput, RunResult
    from fact.sdk.component import Component
    from fact.sdk.outcomes import RunEnded, needs_human


class DryRunSteps(Component):
    @property
    def dry(self) -> bool:
        return self.run.input.dry

    def refuse_person(self, stage_id: str, details: dict[str, Any] | None = None) -> RunEnded:
        """Return the end of a dry run that needs a person at `stage_id` (a gate, a question): `needs_human`."""
        details = details or {}
        need = details.get("question") or details.get("action") or details.get("summary") or ""
        why = f": {need}" if need else ""
        return needs_human(f"{stage_id} needs a person, and a dry run asks no one{why}")

    async def ready(self, description: PRDescription) -> RunOutput:
        """Record the change, ready to open as a PR with `description`, as the `result` output; return it."""
        earlier = self.run.outputs.get(RESULT_KEY)
        data = {**(earlier.data if earlier is not None else {}), "title": description.title, "body": description.body}
        output = RunOutput(output_type=OutputType.RESULT, key=RESULT_KEY, state=READY, pushed=False, data=data)
        await self.run.lifecycle.record_output(output)
        return output

    async def keep_result(self, result: RunResult) -> RunResult:
        """
        Store each repository's commits since its base as a bundle and name them in the `result` output.

        Returns `result` with that output. Best effort, like the run's other bookkeeping: a failure is logged and the
        output stays as it was (not pushed, so the workspace stays for a person). Nothing without a checkout. A
        repository whose commits hold a secret the runner holds is refused, never stored: named in the output
        (`refused`), not pushed, and the run ends `needs_human`, as a live run whose push is refused.
        """
        run = self.run
        if run.handle is None or not run.checked_out:
            return result
        spec = StoreResultInput(run_id=run.input.run_id, handle=run.handle, repos=list(run.input.repos))
        try:
            stored = await run.activity(STORE_RESULT, spec, StoredResult)
        except ActivityError as exc:
            workflow.logger.warning("the result of dry run %s was not stored: %s", spec.run_id, exc.cause or exc)
            return result
        earlier = run.outputs.get(RESULT_KEY)
        if earlier is None and not stored.bundles and not stored.refused:
            return result  # no change and nothing described: no output, so it ends as it would have
        bases = {repo.full_name: repo.base_sha for repo in run.input.repos if repo.base_sha}  # what each bundle needs
        data = {**(earlier.data if earlier is not None else {}), BUNDLES_FIELD: stored.bundles, BASES_FIELD: bases}
        if stored.refused:
            data[REFUSED_FIELD] = stored.refused
        state = earlier.state if earlier is not None else None
        pushed = not stored.refused
        output = RunOutput(output_type=OutputType.RESULT, key=RESULT_KEY, state=state, pushed=pushed, data=data)
        await run.lifecycle.record_output(output)
        outputs = [o for o in result.outputs if o.key != RESULT_KEY] + [output]
        update: dict[str, Any] = {"outputs": outputs}
        if stored.refused:
            found = "; ".join(f"{repo}: {what}" for repo, what in stored.refused.items())
            summary = limit_text(f"the result was not stored: {found}", SUMMARY_MAX_BYTES)
            update |= {"outcome": RunOutcome.NEEDS_HUMAN, "summary": summary}
        return result.model_copy(update=update)
