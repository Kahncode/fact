"""Loading several projects at once: a project that fails, a shared home or an excluded fact range is refused alone."""

# ruff: noqa: F811 - the tests take the fixtures imported from loader_fixtures by name
from pathlib import Path

import pytest
from fact.core.refusals import RefusalClass
from fact.core.settings import Settings
from fact.core.settings_sections import ProjectRef
from fact.core.version import VERSION
from fact.worker.generation import Refused, load_projects
from fact.worker.loader import IncompatibleProjectError, load_project
from fact.worker.runners import LocalRunner
from home_repo import HELLO, HOME, HomeRepo, _project
from loader_fixtures import home, runner  # noqa: F401 - fixtures

pytestmark = pytest.mark.usefixtures("runs_local")  # these runners run their pools `local`


async def test_load_projects_skips_a_project_that_fails(
    settings: Settings, home: HomeRepo, runner: LocalRunner
) -> None:
    home.push({".fact/workflows/broken.py": "raise RuntimeError('boom')\n"})  # every project's home is this repo

    assert await load_projects(settings, runner, "f" * 40, [ProjectRef(name=_project(), home=HOME)]) == []


async def test_two_projects_sharing_a_home_serve_the_first_and_refuse_the_second_as_the_factorys(
    settings: Settings, home: HomeRepo, runner: LocalRunner
) -> None:
    home.push({".fact/workflows/hello.py": HELLO})
    twins = [ProjectRef(name=_project(), home=HOME), ProjectRef(name=_project(), home=HOME)]
    refused: list[Refused] = []

    served = await load_projects(settings, runner, "f" * 40, twins, refused=refused)

    assert [p.project for p in served] == [twins[0].name]  # the load goes on
    (item,) = refused
    assert (item.project, item.refusal_class, item.cause, item.subject) == (
        twins[1].name,
        RefusalClass.FACTORY,
        "shared_home",
        HOME,
    )


def _project_yaml(name: str, fact_range: str) -> str:
    return f"name: {name}\nfact: {fact_range!r}\nrepositories: [{{full_name: {HOME}, role: app}}]\n"


async def test_a_project_whose_range_excludes_this_fact_is_refused_and_the_others_served(
    settings: Settings, tmp_path: Path
) -> None:
    for name in ("old", "ok"):
        (tmp_path / name).mkdir()
    homes = {name: HomeRepo(tmp_path / name) for name in ("old", "ok")}
    homes["old"].push(
        {".fact/project.yaml": _project_yaml("old", "~0.0"), ".fact/workflows/hello.py": "raise ImportError\n"}
    )
    homes["ok"].push({".fact/project.yaml": _project_yaml("ok", f"~{VERSION}"), ".fact/workflows/hello.py": HELLO})
    old, ok = _project(), _project()
    refs = [ProjectRef(name=old, home="acme/old"), ProjectRef(name=ok, home="acme/ok")]
    runner = LocalRunner(settings, remote_url=lambda name: homes[name.removeprefix("acme/")].bare.as_uri())
    refused: list[Refused] = []

    served = await load_projects(settings, runner, "f" * 40, refs, refused=refused)

    assert [p.project for p in served] == [ok]
    (refusal,) = refused
    assert refusal.project == old
    assert "declares fact '~0.0'" in refusal.error
    assert f"this factory runs fact {VERSION}: move its range" in refusal.error  # before its workflows imported
    assert (refusal.refusal_class, refusal.file) == (RefusalClass.PROJECT, ".fact/project.yaml")
    with pytest.raises(IncompatibleProjectError):
        await load_project(old, "acme/old", runner.remote_url, settings.pinned_dir, "f" * 40)


async def test_a_range_only_newer_versions_satisfy_is_the_factorys_to_upgrade(
    settings: Settings, home: HomeRepo, runner: LocalRunner
) -> None:
    project = _project()
    home.push({".fact/project.yaml": _project_yaml(project, "~99.0"), ".fact/workflows/hello.py": HELLO})
    refused: list[Refused] = []

    assert await load_projects(settings, runner, "f" * 40, [ProjectRef(name=project, home=HOME)], refused=refused) == []

    (item,) = refused
    assert (item.refusal_class, item.cause, item.subject) == (RefusalClass.FACTORY, "fact_version", "~99.0")
    assert "upgrade the factory" in item.error


async def test_a_version_naming_a_pool_it_does_not_declare_is_refused_as_its_own_problem(
    settings: Settings, home: HomeRepo, runner: LocalRunner
) -> None:
    project = _project()
    config = f"name: {project}\nfact: '~0.25'\nrepositories: [{{full_name: {HOME}, role: app}}]\n"
    home.push({".fact/workflows/hello.py": HELLO, ".fact/project.yaml": config})
    home.push({".fact/project.yaml": config + "runner_pool: gpu\n"})
    refused: list[Refused] = []

    assert await load_projects(settings, runner, "f" * 40, [ProjectRef(name=project, home=HOME)], refused=refused) == []

    (item,) = refused  # its `error` notification's body is this error (`notify_refused`): a commit settles it
    assert item.refusal_class is RefusalClass.PROJECT
    assert "runner_pool 'gpu' names none of the project's pools (pools: local)" in item.error
