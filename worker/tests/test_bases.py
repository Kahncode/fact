"""Bases (`fact.worker.bases`): one `ls-remote` per base and round, one fetch per SHA, and who may read a private one."""

from pathlib import Path

import pytest
from fact.core.project_extends import ExtendsConfig
from fact.core.refusals import RefusalClass
from fact.worker import bases as bases_module
from fact.worker.bases import Bases
from fact.worker.load_errors import WorkflowLoadError
from home_repo import HomeRepo

BASE = ExtendsConfig(repo="acme/base", ref="main")
DENIED = "fatal: could not read Username for 'https://github.com': terminal prompts disabled"


@pytest.fixture
def base(tmp_path: Path) -> HomeRepo:
    (tmp_path / "base").mkdir()
    return HomeRepo(tmp_path / "base")


async def test_several_projects_on_one_base_ask_its_ref_once_a_round_and_fetch_each_sha_once(
    tmp_path: Path, base: HomeRepo
) -> None:
    first = base.push({".fact/prompts/x.md": "1\n"})
    url = {"value": base.bare.as_uri()}
    bases = Bases(tmp_path / "store", lambda _repo: url["value"])

    one, _ = await bases.resolve("one", BASE, "f" * 40)
    two, folder = await bases.resolve("two", BASE, "f" * 40)
    assert one == two
    assert (one.sha, bases.ls_remotes) == (first, 1)
    assert (folder / "prompts" / "x.md").read_text(encoding="utf-8") == "1\n"

    moved = base.push({".fact/prompts/x.md": "2\n"})
    assert await bases.moved("one") == first  # the same round: what it read already
    bases.new_round()
    assert await bases.moved("one") == await bases.moved("two") == moved
    assert bases.ls_remotes == 2  # noqa: PLR2004 - one per round

    url["value"] = (tmp_path / "gone.git").as_uri()  # nothing to fetch from: what the store holds is enough
    again, _ = await bases.resolve("one", BASE, "f" * 40, sha=first)
    assert again.sha == first


async def test_a_private_base_is_read_with_the_apis_token_and_refused_without_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[dict[str, str] | None] = []

    async def git(args: list[str], _cwd: Path, env: dict[str, str] | None = None, _redact: object = str) -> tuple:
        calls.append(env)
        if args[0] != "ls-remote":
            return 0, []
        authorized = any("Authorization" in v for v in (env or {}).values())
        return (0, [f"{'a' * 40}\trefs/heads/main"]) if authorized else (128, [DENIED])

    monkeypatch.setattr(bases_module, "run_git", git)
    asked: list[tuple[str, str]] = []

    async def token(project: str, repo: str) -> str | None:
        asked.append((project, repo))
        return "ghs_read" if project == "own" else None

    bases = Bases(tmp_path / "store", lambda repo: f"https://github.com/{repo}.git", token=token)

    assert await bases.head("own", BASE) == "a" * 40
    bases.new_round()
    with pytest.raises(WorkflowLoadError) as refused:
        await bases.head("other", BASE)

    assert asked == [("own", "acme/base"), ("other", "acme/base")]
    assert refused.value.refusal_class == RefusalClass.ACCESS
    assert "credential.helper" in (calls[0] or {}).values()  # never the machine's own credentials
