"""A workflow's `sandbox_args` that weaken the isolation are refused in every spelling Docker accepts."""

import pytest
from fact.core.runner_settings import RunnerPool
from fact.core.sandbox_args import SandboxLimits, refused_sandbox_args

LIMITS = SandboxLimits(memory="8g", cpus=4, pids=4096)

REFUSED = [
    ["--privileged"],
    ["--privileged=true"],
    ["--cap-add", "SYS_ADMIN"],
    ["--cap-add=ALL"],
    ["--security-opt", "seccomp=unconfined"],
    ["--device", "/dev/kvm"],
    ["--device-cgroup-rule=c 1:3 mr"],
    ["--device-write-bps", "/dev/sda:1mb"],
    ["--gpus", "all"],
    ["--user", "root"],
    ["-u", "0"],
    ["-u0"],
    ["--group-add", "docker"],
    ["--runtime=runc"],
    ["--volume", "/:/host"],
    ["--volume=/:/host"],
    ["-v", "/:/host"],
    ["-v/:/host"],
    ["-v=/:/host"],
    ["-itv", "/:/host"],
    ["-itv/:/host"],
    ["--mount", "type=bind,source=/,target=/host"],
    ["--volumes-from", "other"],
    ["--env-file", "/etc/shadow"],
    ["--label-file=/etc/passwd"],
    ["--cidfile", "cid"],
    ["--use-api-socket"],
    ["--network", "host"],
    ["--network=host"],
    ["--net", "host"],
    ["--net=container:other"],
    ["--pid", "host"],
    ["--ipc=host"],
    ["--uts", "host"],
    ["--userns=host"],
    ["--cgroupns", "host"],
    ["--cgroup-parent", "/"],
    ["--publish", "80:80"],
    ["-p8080:80"],
    ["-P"],
    ["-itP"],
    ["--publish-all"],
    ["--memory", "16g"],
    ["-m16g"],
    ["--memory=0"],
    ["--memory", "lots"],
    ["--cpus", "8"],
    ["--cpus=0"],
    ["--cpus", "nan"],
    ["--pids-limit", "-1"],
    ["--pids-limit=10000"],
    ["--name", "fact-run-other"],
    ["--label", "fact.run=other"],
    ["-lfact.run=other"],
    ["--entrypoint=/bin/sh"],
    ["alpine"],  # takes the image's place
    ["--", "alpine"],
    ["--no-such-flag"],
    ["-Z"],
    ["--shm-size"],  # its value is missing
    ["-e"],
]


@pytest.mark.parametrize("args", REFUSED, ids=" ".join)
def test_an_argument_weakening_the_isolation_is_refused_in_every_spelling(args: list[str]) -> None:
    assert refused_sandbox_args(args, LIMITS)


@pytest.mark.parametrize(
    "args",
    [
        ["--env", "A=1", "-eB=2", "--env=C=3"],
        ["--shm-size", "1g", "--shm-size=2g"],
        ["--tmpfs", "/scratch:size=1g", "--ulimit", "nofile=1024:2048"],
        ["--memory", "4g", "--cpus=2.5", "--pids-limit", "4096", "-it"],
        ["--init", "--read-only=false", "--rm"],
    ],
    ids=" ".join,
)
def test_tuning_the_container_passes(args: list[str]) -> None:
    assert refused_sandbox_args(args, LIMITS) == []


def test_each_refusal_names_the_argument_as_written() -> None:
    refused = refused_sandbox_args(["--env", "A=1", "-v", "/:/h", "--net=host", "--shm-size", "1g"], LIMITS)

    assert [r.argument for r in refused] == ["-v /:/h", "--net=host"]


def test_without_a_runner_a_bounded_limit_passes_and_an_unlimited_one_is_refused() -> None:
    assert refused_sandbox_args(["--memory", "64g", "--cpus", "32"], None) == []
    assert [r.argument for r in refused_sandbox_args(["--pids-limit=0"], None)] == ["--pids-limit=0"]


def test_a_pool_s_owner_allows_them_and_its_limits_bound_them() -> None:
    args = ["--privileged", "--memory", "16g"]

    assert RunnerPool(pool="acme/docker", allow_unsafe_sandbox_args=True).refused_sandbox_args(args) == []
    assert [r.argument for r in RunnerPool(pool="acme/docker", memory="32g").refused_sandbox_args(args)] == [
        "--privileged"
    ]
