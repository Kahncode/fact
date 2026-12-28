"""
The usage reserve of each subscription this machine signs in with, as `fact runner configure` asks it and `status` shows it.

`docs/spec/runner-pools.md`, The usage reserve. It is kept in the runner home's `fact.yaml` as a share (0..1),
`claude.reserve` and `codex.reserve`, each with its provider's own windows, and asked as a percentage. A harness counts
as signed in with a subscription when it is for every pool or for one alone: the runner watches the windows of both. One
with an API key has none.
"""

from fact.cli.harness_setup import CLAUDE, CODEX, HARNESSES, Harness
from fact.cli.prompts import Prompts
from fact.cli.runner_sign_in import held_sign_in
from fact.core.runner_home_files import Home, HomeError
from fact.core.settings_sections import ClaudeReserve, CodexReserve

type Reserve = ClaudeReserve | CodexReserve
# the settings section holding each harness's reserve, and its model: a field per window of the provider
RESERVES: dict[str, tuple[str, type[Reserve]]] = {
    CLAUDE.id: ("claude", ClaudeReserve),
    CODEX.id: ("codex", CodexReserve),
}


def subscribed(home: Home, harness: Harness, *joining: str) -> bool:
    """Whether the machine signs `harness` in with a subscription, for every pool or one of its own (or `joining`)."""
    pools = [str(e.get("pool")) for e in home.entries(home.read())]
    held = [held_sign_in(home, pool, harness) for pool in (None, *pools, *joining)]
    return any(h is not None and h.way == "subscription" for h in held)


def ask_reserves(home: Home, prompts: Prompts, harnesses: list[Harness]) -> dict[str, Reserve]:
    """Ask the reserve of each of `harnesses` signed in with a subscription; return them by settings section."""
    found = {}
    for harness in harnesses:
        if not subscribed(home, harness):
            continue
        section, model = RESERVES[harness.id]
        held = home.reserve(section, model)
        found[section] = model.model_validate(
            {field: _ask(prompts, harness, _window(field), share) for field, share in held}
        )
    return found


def reserve_lines(home: Home) -> list[str]:
    """Return the reserves of each harness the machine runs with a subscription, one line each."""
    ticked = (home.read().get("runner") or {}).get("harnesses")
    lines = []
    for harness in HARNESSES:
        if (ticked is not None and harness.id not in ticked) or not subscribed(home, harness):
            continue
        try:
            held = home.reserve(*RESERVES[harness.id])
        except HomeError as exc:
            lines.append(f"Usage reserve, {harness.name}: {exc}")
            continue
        shares = ", ".join(f"{_percent(share)}% of the {_window(field)} window" for field, share in held)
        lines.append(f"Usage reserve, {harness.name}: {shares}")
    return lines


def _window(field: str) -> str:
    """Name in words the window a reserve's `field` holds: `five-hour`."""
    return field.replace("_", "-")


def _ask(prompts: Prompts, harness: Harness, window: str, share: float) -> float:
    question = (
        f"How much of {harness.name}'s {window} window is left to you, in percent? "
        f"({_percent(share)} pauses the runner at {_percent(1 - share)}% used)"
    )
    return round(_number(prompts.text(question, _percent(share), _problem)) / 100, 6)


def _percent(share: float) -> str:
    return f"{share * 100:g}"


def _number(text: str) -> float:
    return float(text.strip().removesuffix("%"))


def _problem(text: str) -> str:
    try:
        fine = 0 <= _number(text) <= 100  # noqa: PLR2004 - percent
    except ValueError:
        fine = False
    return "" if fine else "A percentage, from 0 to 100"
