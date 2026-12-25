# ruff: noqa: F811 - fixtures imported from fake_github_app by name
import json

import pytest
from fact.core.github import GitHubApp, GitHubError
from fact.core.github.pages import GitHubListTooLongError
from fake_github_app import INSTALLATION_ID, FakeGitHub, clock, fake, gh, rsa_key  # noqa: F401 - fixtures


async def test_reachable_repositories_lists_every_page(gh: GitHubApp, fake: FakeGitHub) -> None:
    fake.page_size = 2
    fake.installed = {"kahncode/fact", "kahncode/web", "Kahncode/api", "kahncode/zed"}

    assert await gh.reachable_repositories() == ["Kahncode/api", "kahncode/fact", "kahncode/web", "kahncode/zed"]
    minted = [json.loads(r.content) for r in fake.requests if r.url.path.endswith("/access_tokens")]
    assert minted == [{"permissions": {"metadata": "read"}}]


async def test_reachable_repositories_skip_an_installation_that_fails(gh: GitHubApp, fake: FakeGitHub) -> None:
    fake.more_installations = [7]
    fake.suspended = {7}

    assert await gh.reachable_repositories() == ["kahncode/fact"]


async def test_reachable_repositories_skip_an_installation_with_too_long_a_list(
    gh: GitHubApp, fake: FakeGitHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    listed = gh._installation_repositories  # noqa: SLF001 - the one installation's listing to make too long

    async def too_long(installation_id: int) -> list[str]:
        if installation_id != INSTALLATION_ID:
            msg = "too long"
            raise GitHubListTooLongError(msg)
        return await listed(installation_id)

    fake.more_installations = [7]
    monkeypatch.setattr(gh, "_installation_repositories", too_long)

    assert await gh.reachable_repositories() == ["kahncode/fact"]


async def test_reachable_repositories_fail_when_every_installation_fails(gh: GitHubApp, fake: FakeGitHub) -> None:
    fake.more_installations = [7]
    fake.suspended = {INSTALLATION_ID, 7}

    with pytest.raises(GitHubError, match="suspended"):
        await gh.reachable_repositories()


async def test_is_public_reads_the_repository_now(gh: GitHubApp, fake: FakeGitHub) -> None:
    private = await gh.is_public("Kahncode/fact")
    fake.public.add("kahncode/fact")
    public = await gh.is_public("Kahncode/fact")

    assert (private, public) == (False, True)
    assert fake.paths().count("GET /repos/Kahncode/fact") == len([private, public])  # read each time
