"""
The cost comment on a run's PR: time, turns, peak context, tokens and cost per step and per harness and model.

It lists the step attempts with usage (`fact.core.step_usage`, which also makes the totals the UI shows on the run
page), so steps without an agent (checks, scripts, gates) are left out of it and of its totals.

`render_cost_comment` turns a run as the runs API returns it (`GET /runs/{id}`, with its steps) into markdown;
`upsert_comment` creates fact's comment on the PR, or updates the one carrying `COST_MARKER` among the comments of the
App's bot user (a marker in anyone else's comment does not count). Only reported usage is
shown: a cost the harness did not report reads `unknown` and is left out of the totals, which say how many are missing.
"""

from typing import Any

import httpx
from fact.core.github import by_app
from fact.core.step_usage import NONE, StepCost, by_route, from_api, total, with_usage

COST_MARKER = "<!-- fact:cost -->"
COMMENTS_PAGE = 100
UNKNOWN = "unknown"
TOTAL = "**Total**"
SECONDS_PER_MINUTE = 60
SECONDS_PER_HOUR = 3600


def step_costs(run: dict[str, Any]) -> list[StepCost]:
    """Return the run's step attempts with usage (agent steps, or any that reported tokens or a cost), in the API's order."""
    return with_usage(from_api(s) for s in run.get("steps", []))


def format_duration(seconds: float | None) -> str:
    if seconds is None:
        return "running"
    total = round(seconds)
    if total < SECONDS_PER_MINUTE:
        return f"{total}s"
    if total < SECONDS_PER_HOUR:
        return f"{total // SECONDS_PER_MINUTE}m {total % SECONDS_PER_MINUTE:02d}s"
    minutes = (total % SECONDS_PER_HOUR) // SECONDS_PER_MINUTE
    return f"{total // SECONDS_PER_HOUR}h {minutes:02d}m"


def _count(n: int | None) -> str:
    return f"{n:,}" if n else NONE


def _usage_cells(s: StepCost) -> list[str]:
    tokens = [_count(s.fresh_in), _count(s.cache_read), _count(s.cache_write), _count(s.tokens_out)]
    return [_count(s.turns), _count(s.peak_context), *tokens]


def _cost(s: StepCost) -> str:
    if s.stage == TOTAL:
        known = f"${s.cost or 0:,.2f}"
        return f"{known} + {s.unknown_costs} {UNKNOWN}" if s.unknown_costs else known
    if s.cost is None:
        return UNKNOWN if s.route != NONE else NONE
    return f"${s.cost:,.2f}"


def _total(steps: list[StepCost]) -> StepCost:
    return total(steps, TOTAL)


def _row(cells: list[str]) -> str:
    return "| " + " | ".join(cells) + " |"


USAGE_HEADERS = ["Turns", "Peak context", "Uncached input", "Cache read", "Cache write", "Output"]
_RIGHT = "---:"


def _steps_table(steps: list[StepCost]) -> list[str]:
    lines = [
        _row(["Stage", "Attempt", "Harness / model", "Duration", *USAGE_HEADERS, "Cost"]),
        _row(["---", _RIGHT, "---", _RIGHT, *[_RIGHT] * len(USAGE_HEADERS), _RIGHT]),
    ]
    for s in [*steps, _total(steps)]:
        attempt = f"{s.attempt} steps" if s.stage == TOTAL else str(s.attempt)
        stage = f"{s.label} (cut short)" if s.partial and s.stage != TOTAL else s.label
        lines.append(_row([stage, attempt, s.route, format_duration(s.duration_s), *_usage_cells(s), _cost(s)]))
    return lines


def _routes_table(steps: list[StepCost]) -> list[str]:
    groups = by_route(steps)
    if not groups:
        return []
    lines = [
        _row(["Harness / model", "Steps", "Duration", *USAGE_HEADERS, "Cost"]),
        _row(["---", _RIGHT, _RIGHT, *[_RIGHT] * len(USAGE_HEADERS), _RIGHT]),
    ]
    for name, group in groups.items():
        t = _total(group)
        lines.append(_row([name, str(len(group)), format_duration(t.duration_s), *_usage_cells(t), _cost(t)]))
    return ["", "**Per harness and model**", "", *lines]


def _headline(total: StepCost, steps: int) -> str:
    text = f"**fact run cost:** ${total.cost or 0:,.2f} over {format_duration(total.duration_s)} ({steps} steps)"
    if total.unknown_costs:
        text += f"; cost not reported for {total.unknown_costs} agent steps"
    return text


FOOTNOTE = (
    "The steps listed are those with an agent or reported usage. Durations are wall time, including time spent "
    "waiting on a person. Turns are the model calls of the whole session, including the parts Claude Code woke again. "
    "Tokens are summed over every turn of the session, and the four parts are billed at different rates: uncached input is only a few tokens per turn, because Claude Code caches each "
    "prompt up to its end, so new input is billed as cache write; cache read counts the cached prompt again on every "
    "turn; output is the tokens the model wrote. Peak context is the largest single turn's input (uncached input, "
    "cache read and cache write); the totals show the largest step's, not a sum. Cost is what Claude Code reported "
    "(`total_cost_usd`, at API prices even on a subscription login). A session cut short reports the tokens of the "
    "messages received and no cost."
)


def render_cost_comment(run: dict[str, Any]) -> str:
    """Markdown for the PR comment, starting with `COST_MARKER` so fact finds and updates it later."""
    steps = step_costs(run)
    body = [
        COST_MARKER,
        "### Cost",
        "",
        _headline(_total(steps), len(steps)),
        "",
        *_steps_table(steps),
        *_routes_table(steps),
    ]
    body += ["", f"<sub>Run `{run.get('id', '?')}`. {FOOTNOTE}</sub>"]
    return "\n".join(body) + "\n"


async def find_cost_comment(client: httpx.AsyncClient, full_name: str, number: int, slug: str) -> int | None:
    """Return the id of the PR's comment by the App's bot user (App `slug`) that carries `COST_MARKER`, or None."""
    page = 1
    while True:
        params = {"per_page": str(COMMENTS_PAGE), "page": str(page)}
        comments = (await client.get(f"/repos/{full_name}/issues/{number}/comments", params=params)).json()
        for comment in comments:
            if by_app(comment, slug) and COST_MARKER in (comment.get("body") or ""):
                return comment["id"]
        if len(comments) < COMMENTS_PAGE:
            return None
        page += 1


async def upsert_comment(client: httpx.AsyncClient, full_name: str, number: int, body: str, slug: str) -> bool:
    """Update fact's cost comment on the PR (App `slug`), or create it; True when it was created."""
    existing = await find_cost_comment(client, full_name, number, slug)
    if existing is not None:
        await client.patch(f"/repos/{full_name}/issues/comments/{existing}", json={"body": body})
        return False
    await client.post(f"/repos/{full_name}/issues/{number}/comments", json={"body": body})
    return True
