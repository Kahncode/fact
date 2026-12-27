"""
What a runner uploads is scrubbed first (`docs/spec/secrets.md`, Secrets are scrubbed on write: Artifacts).

The log and transcripts go as their scrubbed copies, whole lines at a time, so a token written over two writes of one
line is scanned whole; every other artifact is scrubbed whole; the secrets the runner holds for the run (its GitHub
tokens, the harness credential) are scrubbed as betterleaks' findings are.
"""

import gzip
from pathlib import Path

import pytest
from fact.core.enums import StepExecutor, StepOutcome
from fact.worker.live_output import LiveOutput
from fact.worker.reporting import TRANSCRIPT_NAME, StepReporter
from fact.worker.scrubbed_output import ScrubbedCopy
from fastapi import FastAPI
from httpx import AsyncClient

pytestmark = pytest.mark.real_betterleaks

BASE = "http://test"
TOKEN = "ghp_" + "Zx9Qw3Er7Ty1Ui5Op2As6Df0Gh4Jk8Lm3Nb7"  # a token shape betterleaks knows
RUN_TOKEN = "run-github-token-0f3a9c"  # noqa: S105 - a run's GitHub token, a value the runner holds
HARNESS = "harness-credential-7b21e4"  # the harness credential
HELD = {"GitHub read token for run r": RUN_TOKEN, "Claude Code OAuth token": HARNESS}


async def _stored(client: AsyncClient, key: str) -> str:
    return (await client.get(f"/api/v1/artifacts/{key}")).text


async def test_a_token_written_over_two_writes_of_one_line_is_stored_scrubbed(
    client: AsyncClient, run_id: str, tmp_path: Path
) -> None:
    key, local = f"runs/{run_id}/implement/1/output.log", tmp_path / "output.log"
    live = LiveOutput(client, f"{BASE}/api/v1", {key: ScrubbedCopy(local, dict)}, interval=0)  # every flush may send
    local.write_text(f"cloning\nexport GITHUB_TOKEN={TOKEN[:12]}", encoding="utf-8", newline="\n")
    await live.flush()
    assert await _stored(client, key) == "cloning\n"  # the partial line waits for its newline
    with local.open("a", encoding="utf-8", newline="\n") as f:
        f.write(f"{TOKEN[12:]}\nthe end {TOKEN}")
    await live.flush()
    assert await _stored(client, key) == "cloning\nexport GITHUB_TOKEN=[scrubbed]\n"
    await live.flush(final=True)
    assert await _stored(client, key) == "cloning\nexport GITHUB_TOKEN=[scrubbed]\nthe end [scrubbed]"


async def test_the_run_s_tokens_and_the_harness_credential_are_scrubbed_from_every_upload(
    app: FastAPI, client: AsyncClient, run_id: str, tmp_path: Path
) -> None:
    reporter = StepReporter(BASE, client, log_dir=tmp_path / "logs", held=lambda: HELD)
    diff = tmp_path / "d.patch"
    diff.write_text(f"+token = {RUN_TOKEN}\n", encoding="utf-8", newline="\n")
    async with reporter.step(run_id, "implement", StepExecutor.AGENT, 1) as s:
        s.log(f"git clone https://x-access-token:{RUN_TOKEN}@github.com/acme/widget")
        transcript = s.log_path.with_name(TRANSCRIPT_NAME)
        transcript.write_text(f'{{"text": "CLAUDE_CODE_OAUTH_TOKEN={HARNESS}"}}\n', encoding="utf-8", newline="\n")
        assert await s.attach_transcript(transcript) is not None
        diff_key = await s.attach("diff.patch", diff)
        s.finish(StepOutcome.PASSED)

    assert s.result.log_ref is not None
    log = await _stored(client, s.result.log_ref)
    assert log == "git clone https://x-access-token:[scrubbed]@github.com/acme/widget\n"
    assert await _stored(client, s.transcript_ref) == '{"text": "CLAUDE_CODE_OAUTH_TOKEN=[scrubbed]"}\n'
    assert await _stored(client, diff_key) == "+token = [scrubbed]\n"
    for key in (s.result.log_ref, s.transcript_ref, diff_key):
        with app.state.artifacts.open(key) as stored:  # compressed, and scrubbed before it was
            assert "[scrubbed]" in gzip.decompress(stored.read()).decode()
    assert RUN_TOKEN in s.log_path.read_text(encoding="utf-8")  # the raw file stays on the runner's disk only
