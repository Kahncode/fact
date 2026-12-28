"""A project's `sign_ins_differ` cases (`fact.api.project_problem_sign_ins`): when a pool's machines count as different."""

from fact.api.project_problem_model import ProblemState
from fact.api.project_problem_sign_ins import sign_in_problems
from fact.core.capacity import RunnerSeen, SignIn
from fact.core.model_columns import utcnow
from fact.core.scheduler import PoolLoad
from fastapi import FastAPI
from httpx import AsyncClient
from problems_env import POOL, PROBLEMS, heartbeat, problems, stored


def _state(*machines: dict[str, SignIn], quiet: bool = False) -> ProblemState:
    runners = [
        RunnerSeen(machine_id=f"m{n}", slots=1, free=1, last_seen=utcnow(), harness_sign_ins=sign_ins)
        for n, sign_ins in enumerate(machines, 1)
    ]
    pool = PoolLoad(pool=POOL, project="fact", pool_type="runner", max_concurrent_runs=1, runners=runners)
    return ProblemState("fact", pools=[pool], quiet=quiet)


async def test_a_machine_lacking_a_harness_is_a_warning_until_it_signs_in(app: FastAPI, client: AsyncClient) -> None:
    await heartbeat(client, "m1", codex="subscription")
    await heartbeat(client, "m2", codex="missing")

    (problem,) = (await client.get(PROBLEMS)).json()
    assert (problem["case"], problem["severity"], problem["pool"]) == ("sign_ins_differ", "warning", POOL)
    assert "`m2` lacks Codex. Run `fact runner configure` there" in problem["headline"]
    assert await stored(app) == [("sign_ins_differ", "warning")]

    await heartbeat(client, "m2", codex="api key")  # another way to sign in is no difference

    assert (await problems(client), await stored(app)) == ([], [])


def test_each_machine_is_named_with_what_it_lacks_in_one_problem() -> None:
    (problem,) = sign_in_problems(_state({"claude-code": "subscription"}, {"codex": "api key", "pi": "api key"}))

    assert "`m1` lacks Codex and Pi; `m2` lacks Claude Code." in problem.title


def test_a_quiet_projects_machines_are_no_problem() -> None:
    different = ({"codex": "subscription"}, {})

    assert sign_in_problems(_state(*different))
    assert sign_in_problems(_state(*different, quiet=True)) == []
