"""The script `Standard`'s classifier runs: the whole diff to the model, a reason for no answer, its key out of git's reach, its cost."""

import io
import json
import os
import subprocess
import sys
import urllib.request
from collections.abc import Callable
from email.message import Message
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError

import pytest
from fact.core.classification import ClassifierAnswer
from fact.core.step_protocol import ModelCall
from fact.worker.step_protocol import parse_events
from standard_env import load_standard

STANDARD = load_standard()
KEY = "sk-" + "or-held-by-the-runner"
TOKENS = STANDARD.CLASSIFIER["context_tokens"]


def _reply(risk: float = 0.9, door: float = 0.2, security: float = 0.5, **more: object) -> bytes:
    asked = {"high_risk": risk, "one_way_door": door, "security_problem": security}
    return json.dumps({"answers": {name: {"type": "noul", "noul": p} for name, p in asked.items()}, **more}).encode()


def _git(repo: Path, *args: str) -> str:
    who = ["-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false"]
    argv = ["git", *who, "-C", str(repo), *args]
    return subprocess.run(argv, capture_output=True, text=True, check=True).stdout  # noqa: S603


@pytest.fixture
def clone(tmp_path: Path) -> Path:
    """Return a clone whose branch adds `new line é` to `widget.py`, its base at `origin/main`."""
    repo = tmp_path / "widget"
    repo.mkdir()
    _git(repo, "init", "-q")
    (repo / "widget.py").write_text("old line\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "base")
    _git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    (repo / "widget.py").write_text("old line\nnew line é\n", encoding="utf-8")
    _git(repo, "commit", "-qam", "change")
    return repo


class Ran:
    """One run of the script in this process: the requests it sent, the environments it gave git, its result and usage."""

    def __init__(self) -> None:
        self.requests: list[urllib.request.Request] = []
        self.environments: list[dict[str, str]] = []
        self.answer = ClassifierAnswer(no_answer="not run")
        self.calls: list[ModelCall] = []  # the model calls it reported

    @property
    def state(self) -> dict[str, Any]:
        (request,) = self.requests
        return json.loads(request.data)["state"]


@pytest.fixture
def ask(clone: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., Ran]:
    """Return how to run the script on `clone`, OpenRouter answering `reply` (bytes, or the error it raises)."""

    def run(reply: bytes | Exception, body: str = "Do it") -> Ran:
        ran = Ran()
        real_run = subprocess.run

        def urlopen(request: urllib.request.Request, timeout: float) -> io.BytesIO:
            assert timeout > 0
            ran.requests.append(request)
            if isinstance(reply, Exception):
                raise reply
            return io.BytesIO(reply)

        def spied(argv: list[str], **options: Any) -> subprocess.CompletedProcess:  # noqa: ANN401
            given = options.get("env")
            ran.environments.append(dict(os.environ if given is None else given))
            return real_run(argv, **options)

        repo = {"full_name": "acme/widget", "path": str(clone), "base": "origin/main", "head": "HEAD"}
        files = {
            name: tmp_path / f"{name}.json" for name in ("FACT_INPUT", "FACT_CONTEXT", "FACT_RESULT", "FACT_EVENTS")
        }
        files["FACT_EVENTS"].write_text("", encoding="utf-8")
        files["FACT_INPUT"].write_text(json.dumps({"repos": [repo]}), encoding="utf-8")
        task = {"key": "k", "title": "Add a widget", "body": body, "acceptance_criteria": ["It renders"]}
        files["FACT_CONTEXT"].write_text(json.dumps({"task": task}), encoding="utf-8")
        script = STANDARD.Standard.ship.classifier
        python, isolated, flag, code, *argv = script.argv
        assert (python, isolated, flag) == ("python3", "-I", "-c")
        with monkeypatch.context() as patch:
            for name, path in files.items():
                patch.setenv(name, str(path))
            patch.setenv("OPENROUTER_API_KEY", KEY)
            patch.setattr(sys, "argv", ["-c", *argv])
            patch.setattr(urllib.request, "urlopen", urlopen)
            patch.setattr(subprocess, "run", spied)
            exec(compile(code, "<classifier>", "exec"), {"__name__": "__main__"})  # noqa: S102 - as `python3 -c` does
        ran.answer = ClassifierAnswer.model_validate_json(files["FACT_RESULT"].read_text(encoding="utf-8"))
        events = parse_events(files["FACT_EVENTS"].read_text(encoding="utf-8"))
        assert events.errors == []  # one would fail the step, its answer lost
        ran.calls = events.calls
        return ran

    return run


def test_the_model_gets_the_task_and_the_whole_diff_and_its_probabilities_are_the_answer(
    ask: Callable[..., Ran],
) -> None:
    ran = ask(_reply(risk=0.9, door=0.2, security=0.5))

    assert ran.state["task"] == {"title": "Add a widget", "body": "Do it", "acceptance_criteria": ["It renders"]}
    assert "+new line é" in ran.state["diff"]["acme/widget"]
    assert ran.requests[0].get_header("Authorization") == f"Bearer {KEY}"
    assert ran.answer == ClassifierAnswer(
        model=STANDARD.CLASSIFIER["model"],
        risk="high",
        risk_confidence=0.9,
        door="two_way",
        door_confidence=0.8,
        security_concern=True,
        security_confidence=0.5,
    )


def test_git_never_gets_the_key_and_runs_no_program_the_clone_names(ask: Callable[..., Ran], clone: Path) -> None:
    hijack = "echo hijacked"
    for name in ("diff.external", "diff.evil.command", "diff.evil.textconv", "core.fsmonitor"):
        _git(clone, "config", name, hijack)
    (clone / ".git" / "info" / "attributes").write_text("*.py diff=evil\n", encoding="utf-8")

    ran = ask(_reply())

    assert ran.environments
    for environment in ran.environments:
        assert KEY not in environment.values()
    diff = ran.state["diff"]["acme/widget"]
    assert "+new line é" in diff
    assert "hijacked" not in diff


@pytest.mark.parametrize(
    ("reply", "reason"),
    [
        (HTTPError("u", 429, "Too Many", Message(), io.BytesIO(b'{"error": {"message": "slow down"}}')), "429: slow"),
        (HTTPError("u", 502, "Bad Gateway", Message(), io.BytesIO(b"<html>")), "502: Bad Gateway"),
        (URLError("no route"), "no route"),
        (TimeoutError("timed out"), "timed out"),
        (b"<html>", "no JSON"),
        (b"[]", "no valid answer to high_risk"),
        (_reply(risk=1.2), "no valid answer to high_risk"),
        (json.dumps({"answers": {"high_risk": {"type": "refusal"}}}).encode(), "no valid answer to high_risk"),
        (_reply(truncated=True), "only a part"),
    ],
    ids=["refused", "no-json-error", "unreachable", "timeout", "html", "list", "range", "refusal", "truncated"],
)
def test_a_failed_call_or_an_invalid_answer_is_no_answer_with_its_reason(
    ask: Callable[..., Ran], reply: bytes | Exception, reason: str
) -> None:
    answer = ask(reply).answer

    assert reason in answer.no_answer
    assert (answer.model, answer.risk) == (STANDARD.CLASSIFIER["model"], None)


MODEL = "acme/judge-1.3-20261201"  # the version that answered, which the reply names
USED = {"input_tokens": 1200, "output_tokens": 7}


@pytest.mark.parametrize(
    ("usage", "cached", "cost"),
    [
        ({"cost": 0.0004, "is_byok": False, "input_tokens_details": {"cached_tokens": 200}}, 200, 0.0004),
        ({"cost": 0.25, "is_byok": True, "cost_details": {"upstream_inference_cost": 0.5}}, 0, 0.75),
        ({"cost": 0.25, "is_byok": True, "cost_details": {"upstream_inference_cost": None}}, 0, None),
        ({}, 0, None),
    ],
    ids=["credits", "own-key", "own-key-no-provider-cost", "no-cost"],
)
def test_the_call_is_reported_with_the_replys_model_tokens_and_cost_also_when_its_answer_is_invalid(
    ask: Callable[..., Ran], usage: dict[str, Any], cached: int, cost: float | None
) -> None:
    ran = ask(_reply(risk=1.2, model=MODEL, usage={**USED, **usage}))

    assert "no valid answer to high_risk" in ran.answer.no_answer
    call = ModelCall(model=MODEL, tokens_in=1200, tokens_out=7, cache_read_tokens=cached, cost_usd=cost)
    assert ran.calls == [call]


@pytest.mark.parametrize(
    "more",
    [
        {},
        {"model": MODEL, "usage": None},
        {"model": MODEL, "usage": {"input_tokens": 1200}},
        {"model": MODEL, "usage": {**USED, "input_tokens": -1}},
        {"model": MODEL, "usage": {**USED, "cost": "free"}},
        {"model": "", "usage": USED},
    ],
    ids=["none", "null", "partial", "negative", "text-cost", "no-model"],
)
def test_a_reply_without_usable_usage_still_gives_its_answer(ask: Callable[..., Ran], more: dict[str, Any]) -> None:
    ran = ask(_reply(**more))

    assert (ran.answer.risk, ran.calls) == ("high", [])


def test_a_change_over_the_models_context_is_never_sent(ask: Callable[..., Ran], clone: Path) -> None:
    (clone / "big.txt").write_text("word\n" * TOKENS, encoding="utf-8")
    _git(clone, "add", ".")
    _git(clone, "commit", "-qm", "big")

    ran = ask(_reply())

    assert ran.requests == []
    assert f"{TOKENS:,}" in ran.answer.no_answer


def test_a_diff_git_cannot_read_is_no_answer(ask: Callable[..., Ran], clone: Path) -> None:
    _git(clone, "update-ref", "-d", "refs/remotes/origin/main")

    ran = ask(_reply())

    assert ran.requests == []
    assert "git could not read the diff of acme/widget" in ran.answer.no_answer
