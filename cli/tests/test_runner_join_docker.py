"""Which Docker `fact runner join` and `configure` take for a `docker` pool, and what they and `status` say of it."""

# ruff: noqa: F811 - the tests take the fixtures imported from the fakes by name

import getpass
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest
from fact.cli import machine_size
from fact.cli.prompts import Option
from fact.cli.runner_setup import AGAIN, ANYWAY, LOCAL
from fact.core.machine_docker import account_setup, limits_help, prepare_server
from runner_home_fakes import (
    ROOTLESS,
    _config,
    api,  # noqa: F401 - fixture
    docker_info,
    home,  # noqa: F401 - fixture
    service,  # noqa: F401 - fixture
)
from runner_join_fakes import JOIN, Person, _run, machine, person  # noqa: F401 - fixtures


@pytest.mark.usefixtures("api")
def test_without_docker_it_checks_again_then_runs_without_a_sandbox(
    home: Path, person: Person, machine: dict[str, str | None]
) -> None:
    machine["docker"] = None
    person.answers = {"Docker does not answer": [AGAIN, LOCAL]}
    _run(*JOIN, "--slots", "1")
    assert _config(home)["runner"]["pools"][0]["type"] == "local"
    assert sum("Docker does not answer" in q for q in person.asked) == 2  # noqa: PLR2004


@pytest.mark.usefixtures("api")
def test_without_docker_it_can_be_finished_anyway(home: Path, person: Person, machine: dict[str, str | None]) -> None:
    machine["docker"] = None
    person.answers = {"Docker does not answer": ANYWAY}
    _run(*JOIN, "--slots", "1")
    assert _config(home)["runner"]["pools"][0]["type"] == "docker"


@pytest.mark.parametrize(
    ("answer", "joined"), [(ANYWAY, None), ([AGAIN, LOCAL], "local"), ([AGAIN, "rootless"], "docker")]
)
@pytest.mark.usefixtures("api")
def test_a_system_daemon_is_refused_with_the_rootless_steps_until_docker_is_rootless(
    home: Path, person: Person, machine: dict[str, str | None], answer: object, joined: str | None
) -> None:
    machine["docker"] = docker_info()
    answers = answer if isinstance(answer, list) else [answer]

    def select(question: str, options: Sequence[Option[Any]], default: Any) -> Any:  # noqa: ANN401
        if "system daemon" not in question:
            return default
        found = answers.pop(0)
        if found == "rootless":  # the person set it up, then checks again
            machine["docker"], found = ROOTLESS, AGAIN
        assert found in [o.value for o in options]
        return found

    person.select = select  # type: ignore[method-assign]
    _run(*JOIN, "--type", "docker", "--slots", "1", code=0 if joined else 1)

    told = "\n".join(person.told)
    assert prepare_server(getpass.getuser()) in told
    assert account_setup(getpass.getuser()) in told
    if joined is None:
        assert not (home / "fact.yaml").exists()
    else:
        assert _config(home)["runner"]["pools"][0]["type"] == joined


@pytest.mark.usefixtures("api")
def test_without_questions_a_system_daemon_joins_no_docker_pool(home: Path, machine: dict[str, str | None]) -> None:
    machine["docker"] = docker_info()

    refused = _run(*JOIN, "--yes", code=1)
    assert prepare_server(getpass.getuser()) in refused
    assert not (home / "fact.yaml").exists()

    _run(*JOIN, "--yes", "--type", "local")
    assert "dockerd-rootless-setuptool.sh" in _run("runner", "configure", "--type", "docker", code=1)
    assert _config(home)["runner"]["pools"][0]["type"] == "local"
    assert "Docker" not in _run("runner", "status")


@pytest.mark.parametrize(("linux", "info"), [(True, docker_info(os="Docker Desktop")), (False, docker_info())])
@pytest.mark.usefixtures("api")
def test_docker_desktop_and_any_docker_off_linux_join(
    home: Path, machine: dict[str, str | None], monkeypatch: pytest.MonkeyPatch, info: str, *, linux: bool
) -> None:
    machine["docker"] = info
    monkeypatch.setattr(machine_size, "LINUX", linux)
    _run(*JOIN, "--yes", "--type", "docker")
    assert _config(home)["runner"]["pools"][0]["type"] == "docker"


@pytest.mark.usefixtures("api", "home")
def test_a_limit_docker_cannot_apply_is_named_with_its_commands(person: Person, machine: dict[str, str | None]) -> None:
    machine["docker"] = docker_info("name=rootless", CpuCfsQuota=False)

    assert limits_help() in _run(*JOIN, "--yes")
    assert limits_help() in _run("runner", "status")
    assert limits_help() in _run("runner", "configure", "--type", "docker")
    _run("runner", "configure", "acme/docker")
    assert any(limits_help() in line for line in person.told)


@pytest.mark.usefixtures("api", "home")
def test_status_says_how_docker_runs_and_how_to_leave_a_system_daemon(machine: dict[str, str | None]) -> None:
    _run(*JOIN, "--yes")
    assert "  Docker: rootless" in _run("runner", "status").splitlines()

    machine["docker"] = docker_info()  # its owner changed Docker since
    status = _run("runner", "status")
    assert "  Docker: a system daemon" in status
    assert prepare_server(getpass.getuser()) in status
