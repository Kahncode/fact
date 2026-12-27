# ruff: noqa: F811 - fixtures imported from fake_github_app by name
import json

import pytest
from fact.core.github import GitHubApp, GitHubError
from fact.core.github.app_repositories import LINK_READS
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


def _mints(fake: FakeGitHub) -> list[dict]:
    return [json.loads(r.content) for r in fake.requests if r.url.path.endswith("/access_tokens")]


async def test_links_token_reads_the_owners_repositories_alone(gh: GitHubApp, fake: FakeGitHub) -> None:
    fake.installed = {"kahncode/fact", "kahncode/site"}

    token = await gh.links_token("Kahncode/fact", ["Kahncode/site", "kahncode/fact", "other/lib"])

    assert _mints(fake) == [{"repositories": ["fact", "site"], "permissions": LINK_READS}]
    assert set(LINK_READS.values()) == {"read"}
    assert (await gh.installation_token("Kahncode/fact")).token != token.token  # a write never gets it


async def test_links_token_leaves_out_a_repository_the_app_no_longer_reaches(gh: GitHubApp, fake: FakeGitHub) -> None:
    fake.installed = {"kahncode/fact", "kahncode/site"}
    others = ["Kahncode/gone", "Kahncode/site"]

    token = await gh.links_token("Kahncode/fact", others)

    assert _mints(fake)[-1] == {"repositories": ["fact", "site"], "permissions": LINK_READS}
    assert await gh.links_token("Kahncode/fact", others) is token  # kept: it is not refused again at each read
