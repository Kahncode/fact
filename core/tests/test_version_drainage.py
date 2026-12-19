"""A passing error from a Temporal that just started is asked again; any other ends the check."""

from types import SimpleNamespace

import pytest
from fact.core import version_drainage
from temporalio.api.enums.v1 import WorkerDeploymentVersionStatus
from temporalio.service import RPCError, RPCStatusCode

FAILURES = 2  # the passing errors before Temporal answers


class _Busy:
    """A Temporal that just started: each call fails with `status` the first `times` times, then answers."""

    def __init__(self, status: RPCStatusCode, times: int) -> None:
        self.status, self.times, self.calls = status, times, 0
        self.namespace = "fact-x"
        self.workflow_service = self

    async def describe_worker_deployment_version(self, _request: object) -> object:
        self.calls += 1
        if self.calls <= self.times:
            msg = "the deployment workflow is closing"
            raise RPCError(msg, self.status, b"")
        info = SimpleNamespace(status=WorkerDeploymentVersionStatus.WORKER_DEPLOYMENT_VERSION_STATUS_CURRENT)
        return SimpleNamespace(worker_deployment_version_info=info)


@pytest.mark.parametrize("status", sorted(version_drainage.TRANSIENT))
async def test_a_passing_error_is_asked_again_rather_than_taken_for_cannot_tell(
    status: RPCStatusCode, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(version_drainage, "RETRY_S", 0)
    busy = _Busy(status, times=FAILURES)

    assert await version_drainage.version_needs_worker(busy, ("wf-x", "b"))  # type: ignore[arg-type]
    assert busy.calls == FAILURES + 1


async def test_any_other_error_is_not_asked_again() -> None:
    busy = _Busy(RPCStatusCode.PERMISSION_DENIED, times=1)

    async def client_of(_version: object) -> _Busy:
        return busy

    with pytest.raises(RPCError):  # one version that cannot be told: the whole answer cannot
        await version_drainage.versions_needing_worker(client_of, [("wf-x", "b")])  # type: ignore[arg-type]
    assert busy.calls == 1
