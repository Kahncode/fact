"""The PRs read from a stored output's `data`, which may hold anything."""

import pytest
from fact.core.change_set_data import StoredPR, change_set_prs, named_repositories

PR = {"repo": "acme/app", "number": 4, "url": "https://github.test/acme/app/pull/4", "head_sha": "abc"}


def test_the_prs_are_read_with_or_without_their_link_and_head() -> None:
    bare = {"repo": "acme/lib", "number": 5}
    assert change_set_prs({"prs": [PR, bare], "merge_review": "human_review"}) == [
        StoredPR(repo="acme/app", number=4, url=PR["url"], head_sha="abc"),
        StoredPR(repo="acme/lib", number=5),
    ]


@pytest.mark.parametrize(
    "data",
    [None, [], "text", {}, {"prs": None}, {"prs": "text"}, {"prs": [PR, "text"]}, {"prs": [PR, {"repo": "acme/lib"}]}],
)
def test_malformed_data_lists_no_pr_at_all(data: object) -> None:
    assert change_set_prs(data) == []


def test_a_malformed_entry_still_names_its_repository() -> None:
    assert named_repositories({"prs": [PR, "text", {"repo": "other/app"}]}) == ["acme/app", "other/app"]
