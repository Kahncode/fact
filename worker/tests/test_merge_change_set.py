"""merge_change_set against a mocked GitHub API: merged, refused or out of date (stops the rest), errors, CI guard."""

import json
from dataclasses import dataclass, field

import httpx
import pytest
from fact.core.change_set_inputs import MergeAnswer, MergeChangeSetInput
from fact.core.types import PRRef
from fact.worker.activities.merge import MergeActivities
from fact.worker.reporting import StepReporter
from fact.worker.run_scope import acting, for_merge
from run_scoped_github import RUN, FakeApi, run_scoped
from temporalio.exceptions import ApplicationError
from temporalio.testing import ActivityEnvironment

REPO = "acme/widget"
TOKEN = "ghs_merge_secret_42"  # noqa: S105 - fake
OK = 200
ACTIONS = {"slug": "github-actions", "id": 15368}


def _check(name: str, status: str = "completed", conclusion: str | None = "success") -> dict:
    return {"name": name, "status": status, "conclusion": conclusion, "app": ACTIONS}


def _pr(number: int) -> PRRef:
    return PRRef(repo=REPO, number=number, url=f"https://github.com/{REPO}/pull/{number}", head_sha=f"sha{number}")


@dataclass
class FakeGitHub:
    """Answers each PR's merge with its scripted status (200 by default) and records the request bodies."""

    statuses: dict[int, int] = field(default_factory=dict)
    refusal: str = "nope"  # GitHub's message on a refused merge
    states: list[str | None] = field(default_factory=lambda: ["blocked"])  # `mergeable_state` per read; None: unknown
    merged: set[int] = field(default_factory=set)  # PRs GitHub already shows as merged
    merges: list[tuple[int, dict]] = field(default_factory=list)
    state_reads: int = 0  # reads of a refused PR's `mergeable_state`
    stale_reads: int = 0  # first reads after a refusal that still describe the previous head
    heads: dict[int, str] = field(default_factory=dict)  # a PR's head on GitHub, when not the one CI passed on
    check_runs: list[dict] = field(default_factory=lambda: [_check("ci")])
    required: list[str] = field(default_factory=list)  # the checks the default branch's ruleset requires

    def _rules(self, path: str) -> httpx.Response | None:
        """Answer the repository and its default branch's rules; None for another path."""
        if path == f"/repos/{REPO}":
            return httpx.Response(200, json={"default_branch": "main"})
        if path == f"/repos/{REPO}/rules/branches/main":
            checks = [{"context": name} for name in self.required]
            rule = {"type": "required_status_checks", "parameters": {"required_status_checks": checks}}
            return httpx.Response(200, json=[rule] if checks else [])
        if path == f"/repos/{REPO}/branches/main":
            return httpx.Response(200, json={"name": "main", "protected": False})
        return None

    async def handle(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if (rules := self._rules(path)) is not None:
            return rules
        if path.endswith("/check-runs"):
            return httpx.Response(200, json={"total_count": len(self.check_runs), "check_runs": self.check_runs})
        if path.endswith("/status"):
            return httpx.Response(200, json={"statuses": []})
        if request.method == "GET":
            return self._pull(int(path.split("/")[-1]))
        number = int(path.split("/")[-2])
        self.merges.append((number, json.loads(request.content)))
        status = self.statuses.get(number, OK)
        if status == OK:
            self.merged.add(number)
        return httpx.Response(
            status, json={"merged": status == OK, "message": "done" if status == OK else self.refusal}
        )

    def _pull(self, number: int) -> httpx.Response:
        """Answer the PR: whether it is merged, before a merge; its scripted `mergeable_state` once refused."""
        if not any(n == number for n, _ in self.merges):
            head = {"sha": self.heads.get(number, f"sha{number}")}
            return httpx.Response(200, json={"merged": number in self.merged, "mergeable": None, "head": head})
        if self.stale_reads > 0:  # GitHub still describes the previous head
            self.stale_reads -= 1
            body = {"merged": False, "mergeable": True, "mergeable_state": "clean", "head": {"sha": "old"}}
            return httpx.Response(200, json=body)
        state = self.states[min(self.state_reads, len(self.states) - 1)]
        self.state_reads += 1
        mergeable = None if state is None else state != "dirty"
        body = {"merged": False, "mergeable": mergeable, "mergeable_state": state or "unknown"}
        return httpx.Response(200, json={**body, "head": {"sha": f"sha{number}"}})


async def _merge(  # noqa: PLR0913 - the scripted worlds and what to merge
    fake: FakeGitHub,
    prs: list[PRRef],
    method: str = "squash",
    api: FakeApi | None = None,
    *,
    run_id: str = "r",
    client: httpx.AsyncClient | None = None,
) -> str:
    """Merge as `_answer` does; return the result alone."""
    return (await _answer(fake, prs, method, api, run_id=run_id, client=client)).result


async def _answer(  # noqa: PLR0913 - as `_merge`
    fake: FakeGitHub,
    prs: list[PRRef],
    method: str = "squash",
    api: FakeApi | None = None,
    *,
    run_id: str = "r",
    client: httpx.AsyncClient | None = None,
) -> MergeAnswer:
    """Merge as a project run's control activity does, reporting to `client`'s API: with the run's own `merge` token."""
    api = api or FakeApi(TOKEN)
    github = for_merge(run_scoped(api, httpx.MockTransport(fake.handle)))
    reporter = StepReporter("http://test", client or httpx.AsyncClient(transport=httpx.MockTransport(api.handle)))
    spec = MergeChangeSetInput(run_id=run_id, prs=prs, method=method)
    activities = MergeActivities(github, reporter, merge_state_delay_s=0)
    with acting(RUN):
        return await ActivityEnvironment().run(activities.merge_change_set, spec)


async def test_merges_each_pr_at_its_head_with_the_method() -> None:
    fake, api = FakeGitHub(), FakeApi(TOKEN)
    assert await _merge(fake, [_pr(7), _pr(8)], method="rebase", api=api) == "merged"
    assert (api.run_tokens, set(api.accesses)) == (1, {"merge"})  # the run's own token, `contents: write` for it
    assert fake.merges == [
        (7, {"merge_method": "rebase", "sha": "sha7"}),
        (8, {"merge_method": "rebase", "sha": "sha8"}),
    ]


@pytest.mark.parametrize("status", [405, 409, 422])
async def test_a_refused_merge_says_refused_and_stops_the_rest(status: int) -> None:
    fake = FakeGitHub(statuses={7: status})
    assert await _merge(fake, [_pr(7), _pr(8)]) == "refused"
    assert [n for n, _ in fake.merges] == [7]


@pytest.mark.parametrize("state", ["dirty", "behind"])
async def test_a_pr_conflicting_with_or_behind_its_base_is_out_of_date(state: str) -> None:
    fake = FakeGitHub(statuses={7: 405}, states=[state])
    assert await _merge(fake, [_pr(7), _pr(8)]) == "out_of_date"
    assert [n for n, _ in fake.merges] == [7]


async def test_a_merge_refused_because_the_base_just_moved_is_out_of_date() -> None:
    refusal = "Base branch was modified. Review and try the merge again."
    fake = FakeGitHub(statuses={7: 405}, refusal=refusal, states=["clean"])  # GitHub not yet recomputed
    assert await _merge(fake, [_pr(7), _pr(8)]) == "out_of_date"
    assert [n for n, _ in fake.merges] == [7]


async def test_an_unknown_merge_state_is_read_again() -> None:
    fake = FakeGitHub(statuses={7: 405}, states=[None, None, "dirty"])
    assert await _merge(fake, [_pr(7)]) == "out_of_date"
    assert fake.state_reads == len(fake.states)


async def test_a_merge_state_never_known_is_refused() -> None:
    fake = FakeGitHub(statuses={7: 405}, states=[None])
    assert await _merge(fake, [_pr(7)]) == "refused"


async def test_a_server_error_is_retried() -> None:
    fake = FakeGitHub(statuses={7: 502})
    with pytest.raises(ApplicationError) as caught:
        await _merge(fake, [_pr(7)])
    assert not caught.value.non_retryable


async def test_a_pr_already_merged_is_skipped() -> None:
    fake = FakeGitHub(merged={7})  # merged by an earlier attempt or round
    assert await _merge(fake, [_pr(7), _pr(8)]) == "merged"
    assert [n for n, _ in fake.merges] == [8]


async def test_a_stale_answer_about_the_previous_head_is_read_again() -> None:
    fake = FakeGitHub(statuses={7: 405}, states=["dirty"], stale_reads=1)  # "clean", but about an older head
    assert await _merge(fake, [_pr(7)]) == "out_of_date"


async def test_a_head_that_moved_after_ci_is_not_merged() -> None:
    fake = FakeGitHub(heads={7: "pushed-later"})
    assert await _merge(fake, [_pr(7), _pr(8)]) == "refused"
    assert fake.merges == []


@pytest.mark.parametrize(
    ("checks", "required"),
    [
        ([_check("ci", conclusion="failure")], []),
        ([_check("ci", "in_progress", None)], []),
        ([_check("docs")], ["ci"]),  # a required check not reported yet
    ],
)
async def test_a_head_whose_ci_is_not_green_is_not_merged(checks: list[dict], required: list[str]) -> None:
    fake = FakeGitHub(check_runs=checks, required=required)
    assert await _merge(fake, [_pr(7)]) == "refused"
    assert fake.merges == []


async def test_a_check_the_rules_do_not_require_does_not_stop_the_merge() -> None:
    checks = [_check("ci"), _check("docs", conclusion="failure"), _check("lint", "in_progress", None)]
    fake = FakeGitHub(check_runs=checks, required=["ci"])
    assert await _merge(fake, [_pr(7)]) == "merged"


async def _steps(client: httpx.AsyncClient, run_id: str) -> list[dict]:
    return (await client.get(f"/api/v1/runs/{run_id}")).json()["steps"]


async def test_a_retried_merge_is_one_passed_step_with_its_prs_and_method(
    client: httpx.AsyncClient, run_id: str
) -> None:
    fake, prs = FakeGitHub(statuses={8: 502}), [_pr(7), _pr(8)]
    with pytest.raises(ApplicationError):
        await _merge(fake, prs, run_id=run_id, client=client)
    fake.statuses.clear()
    assert await _merge(fake, prs, run_id=run_id, client=client) == "merged"

    (step,) = await _steps(client, run_id)
    assert (step["stage_id"], step["executor"], step["attempt"]) == ("merge", "github", 1)
    assert (step["outcome"], step["outputs"]) == ("passed", {"result": "merged"})
    assert step["inputs"] == {"prs": [pr.model_dump() for pr in prs], "merge_method": "squash"}


@pytest.mark.parametrize(
    ("fake", "result", "reason"),
    [
        (FakeGitHub(check_runs=[_check("ci"), _check("e2e", conclusion="failure")]), "refused", "e2e"),
        (FakeGitHub(heads={7: "pushed-later"}), "refused", "pushed-later"),
        (FakeGitHub(statuses={7: 405}, refusal="At least 1 approving review is required"), "refused", "approving"),
        (FakeGitHub(statuses={7: 405}, refusal="Not mergeable", states=["dirty"]), "out_of_date", "Not mergeable"),
    ],
    ids=["check_not_green", "head_moved", "refused_by_github", "out_of_date"],
)
async def test_a_merge_that_did_not_happen_is_a_failed_step_saying_why(
    client: httpx.AsyncClient, run_id: str, fake: FakeGitHub, result: str, reason: str
) -> None:
    answer = await _answer(fake, [_pr(7)], run_id=run_id, client=client)

    (step,) = await _steps(client, run_id)
    assert (step["outcome"], step["outputs"]["result"]) == ("failed_error", result)
    assert (answer.result, answer.reason) == (result, step["outputs"]["reason"])
    assert reason in answer.reason
    assert _pr(7).url in answer.reason
    assert ("GitHub refused" in answer.reason) == bool(fake.merges)  # said only when GitHub was asked
