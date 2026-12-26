"""
Experiments' control activities (`fact.core.experiments`, `fact.sdk.experiments`).

- `record_exposure`: the run reached an experiment's branch, `PUT /runs/{id}/exposures/{experiment}` with its arm and
  stage; the API keeps the first, so a retry or a second call changes nothing.
- `read_experiment`: what an analysis run analyses (`ExperimentData`), `GET /runner/runs/{id}/experiment`, read by
  the API from the run's task: the experiment, its exposed runs per arm and sampled transcripts.
- `read_comparison`: the same for a comparison's analysis run (`ComparisonData`), `GET /runner/runs/{id}/comparison`.
"""

from typing import Any

import httpx
from fact.core.activity_contract import READ_COMPARISON, READ_EXPERIMENT, RECORD_EXPOSURE
from fact.core.comparison_data import ComparisonData, ReadComparisonInput
from fact.core.experiment_stats import ExperimentData, ReadExperimentInput
from fact.core.experiments import RecordExposureInput
from fact.core.logging import bind_run, get_logger
from temporalio import activity
from temporalio.exceptions import ApplicationError

log = get_logger(__name__)

API_PREFIX = "/api/v1"
SERVER_ERROR = 500


class ExperimentActivities:
    """A run's exposures recorded, and what an analysis run analyses read."""

    def __init__(self, api_base_url: str, http_client: httpx.AsyncClient) -> None:
        self._base = api_base_url.rstrip("/") + API_PREFIX
        self._http = http_client

    @activity.defn(name=RECORD_EXPOSURE)
    async def record_exposure(self, spec: RecordExposureInput) -> None:
        body = {"variant": spec.variant, "stage": spec.stage}
        url = f"{self._base}/runs/{spec.run_id}/exposures/{spec.experiment}"
        await self._send(spec.run_id, "put", url, body)
        with bind_run(spec.run_id):
            log.info("exposure_recorded", experiment=spec.experiment, variant=spec.variant, stage=spec.stage)

    @activity.defn(name=READ_EXPERIMENT)
    async def read_experiment(self, spec: ReadExperimentInput) -> ExperimentData:
        response = await self._send(spec.run_id, "get", f"{self._base}/runner/runs/{spec.run_id}/experiment", None)
        return ExperimentData.model_validate(response.json())

    @activity.defn(name=READ_COMPARISON)
    async def read_comparison(self, spec: ReadComparisonInput) -> ComparisonData:
        response = await self._send(spec.run_id, "get", f"{self._base}/runner/runs/{spec.run_id}/comparison", None)
        return ComparisonData.model_validate(response.json())

    async def _send(self, run_id: str, method: str, url: str, body: Any) -> httpx.Response:  # noqa: ANN401 - JSON
        """Send `body`; a 4xx will not get better on retry, anything else is left to the activity's retry policy."""
        try:
            response = await self._http.request(method, url, json=body)
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code < SERVER_ERROR:
                msg = f"the API refused run {run_id}: {exc.response.status_code} {exc.response.text}"
                raise ApplicationError(msg, non_retryable=True) from exc
            raise
        return response
