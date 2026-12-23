"""How `docker info` is read, and the commands that set rootless Docker up or give its account the limits."""

import json

import pytest
from fact.core.machine_docker import DockerMode, limits_help, read_docker

# `docker info --format '{{json .}}'` of three machines, cut to some of its fields
ROOTLESS = """{"ID":"6f0c1a4e","Containers":3,"Driver":"overlayfs","MemoryLimit":true,"SwapLimit":true,
"CpuCfsPeriod":true,"CpuCfsQuota":true,"CPUShares":true,"CPUSet":true,"PidsLimit":true,"CgroupDriver":"systemd",
"CgroupVersion":"2","KernelVersion":"6.12.57+deb13-amd64","OperatingSystem":"Debian GNU/Linux 13 (trixie)",
"OSType":"linux","NCPU":12,"MemTotal":33285996544,"SecurityOptions":["name=seccomp,profile=builtin","name=rootless",
"name=cgroupns"],"ServerVersion":"29.1.3","Warnings":["WARNING: No io.max (rbps) support"]}"""
DESKTOP = """{"ID":"0b1d2c3f","Containers":0,"Driver":"overlayfs","MemoryLimit":true,"SwapLimit":true,
"CpuCfsPeriod":true,"CpuCfsQuota":true,"PidsLimit":true,"CgroupDriver":"cgroupfs","CgroupVersion":"2",
"KernelVersion":"6.12.54-linuxkit","OperatingSystem":"Docker Desktop","OSType":"linux","NCPU":8,
"MemTotal":8321499136,"SecurityOptions":["name=seccomp,profile=builtin","name=cgroupns"],"ServerVersion":"29.1.3"}"""
SYSTEM = """{"ID":"9a8b7c6d","Containers":5,"Driver":"overlay2","MemoryLimit":true,"SwapLimit":true,
"CpuCfsPeriod":true,"CpuCfsQuota":true,"PidsLimit":true,"CgroupDriver":"systemd","CgroupVersion":"2",
"KernelVersion":"6.8.0-88-generic","OperatingSystem":"Ubuntu 24.04.3 LTS","OSType":"linux","NCPU":4,
"MemTotal":16765788160,"SecurityOptions":["name=apparmor","name=seccomp,profile=builtin","name=cgroupns"],
"ServerVersion":"29.1.3"}"""


@pytest.mark.parametrize(
    ("info", "mode", "cpus"),
    [(ROOTLESS, DockerMode.ROOTLESS, 12), (DESKTOP, DockerMode.DESKTOP, 8), (SYSTEM, DockerMode.SYSTEM, 4)],
)
def test_docker_info_says_how_docker_runs(info: str, mode: DockerMode, cpus: int) -> None:
    docker = read_docker(info)
    assert docker is not None
    assert (docker.mode, docker.cpus, docker.missing_limits) == (mode, cpus, ())


def test_a_limit_docker_cannot_apply_is_named() -> None:
    docker = read_docker(json.dumps(json.loads(ROOTLESS) | {"CpuCfsQuota": False, "PidsLimit": False}))
    assert docker is not None
    assert docker.missing_limits == ("CPU", "process")


@pytest.mark.parametrize(
    "info",
    [None, "", "null", '{"NCPU":0,"MemTotal":0,"ServerErrors":["Cannot connect to the Docker daemon"]}'],
)
def test_docker_not_answering_is_no_docker(info: str | None) -> None:
    assert read_docker(info) is None


def test_the_controllers_are_given_to_the_account_alone() -> None:
    commands = limits_help(1001)
    assert "/etc/systemd/system/user@1001.service.d/delegate.conf" in commands
    assert "Delegate=cpu memory pids" in commands
    assert "user@.service.d" not in commands
