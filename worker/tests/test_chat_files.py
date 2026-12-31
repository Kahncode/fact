"""
The files a chat's agent shows (`docs/spec/chat-files.md`): stored before the reply that places them is recorded.

The activity runs on the local runner against the real API; the workflow with a stand-in for it. The container's read
is run by a shell of this machine, where there is one.
"""

import shutil
import subprocess
import sys
from pathlib import Path
from uuid import UUID

import httpx
import pytest
from agent_env import (
    Env,
    env,  # noqa: F401 - fixture
    handle,  # noqa: F401 - fixture
)
from fact.core.activity_contract import STORE_CHAT_FILES
from fact.core.artifacts import run_prefix
from fact.core.chat_file_inputs import StoreChatFilesInput, StoredChatFiles
from fact.core.chat_files import ChatFile, named_files, with_captions
from fact.core.gates import SessionActionType
from fact.worker.activities import chat_files
from fact.worker.activities.chat_files import MISSING, NOT_PICTURE, NOT_TEXT, OUTSIDE, TOO_LARGE, ChatFileActivities
from fact.worker.reporting import StepReporter
from fastapi import FastAPI
from interactive_workflows import Planning
from plan_env import Planner, _act, _waiting
from standard_env import WORKFLOW_QUEUE
from standard_fakes import FakeActivities
from standard_harness import workers
from standard_inputs import run_input
from temporal_env import terminate_if_running, time_skipping_env
from temporalio import activity
from temporalio.testing import ActivityEnvironment

# ruff: noqa: F811 - fixtures imported from agent_env by name

REPLY_ID = UUID("7b0f7c1e-7f7b-4d3a-9a58-0f2d4f1c6f10")
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 8
HELD = "held-secret-value-4711"


@pytest.mark.parametrize(
    ("reply", "names"),
    [
        ('One ![a](chat-files/a.png) and ![b, [really]](chat-files/b.html "title").', ["a.png", "b.html"]),
        ("![x](<chat-files/my page.html>) ![y](chat-files/my%20page.html) ![z](chat-files/v(1).png)", ["my page.html", "v(1).png"]),
        ("![x](https://example.com/chat-files/a.png) [a link](chat-files/a.png)", []),
        ("Write `![a](chat-files/a.png)`, or:\n\n```md\n![b](chat-files/b.png)\n```\n\n![c](chat-files/c.png)", ["c.png"]),
        ("Press the ` key.\n\n![a](chat-files/a.html)\n\nThen ` again.", ["a.html"]),
        ("```foo``` is it\n\n![a](chat-files/a.html)", ["a.html"]),
        ("1. Write:\n\n    ```md\n    ![a](chat-files/a.png)\n\n    ![b](chat-files/b.png)\n    ```", []),
        ("| Phone |\n| --- |\n| ![a](chat-files/a.png) |", ["a.png"]),
        ("![x](chat-files/../WORKSPACE.md)", ["../WORKSPACE.md"]),
    ],
)  # fmt: skip
def test_a_reply_names_the_files_its_images_place(reply: str, names: list[str]) -> None:
    assert named_files(reply) == names


def test_a_line_of_a_reply_says_its_files_captions() -> None:
    assert with_captions("See ![The list](chat-files/a.html) now.") == "See The list now."


def _activities(env: Env, client: httpx.AsyncClient) -> ChatFileActivities:
    return ChatFileActivities(env.runner, StepReporter("http://test", client, held=lambda: {"MY_TOKEN": HELD}))


async def _store(env: Env, client: httpx.AsyncClient, *names: str) -> list[ChatFile]:
    spec = StoreChatFilesInput(run_id=env.handle.run_id, handle=env.handle, reply_id=REPLY_ID, names=list(names))
    return (await ActivityEnvironment().run(_activities(env, client).store_chat_files, spec)).files


def _folder(env: Env) -> Path:
    folder = Path(env.handle.root) / "chat-files"
    folder.mkdir()
    return folder


async def test_files_are_stored_scrubbed_under_the_run_and_a_retry_adds_none(
    env: Env, client: httpx.AsyncClient, app: FastAPI
) -> None:
    folder = _folder(env)
    (folder / "page.html").write_text(f"<h1>Runs</h1><!-- {HELD} -->", encoding="utf-8")
    (folder / "shot.png").write_bytes(PNG)

    files = await _store(env, client, "page.html", "shot.png")
    assert await _store(env, client, "page.html", "shot.png") == files

    chat = app.state.artifacts.path_for(run_prefix(env.handle.run_id)) / "chat"
    stored = {path.relative_to(chat).as_posix(): path.read_bytes() for path in chat.rglob("*") if path.is_file()}
    page, shot = files
    assert set(stored) == {f"{page.id}/page.html", f"{shot.id}/shot.png"}
    assert stored[f"{shot.id}/shot.png"] == PNG
    text = stored[f"{page.id}/page.html"]
    assert b"<h1>Runs</h1>" in text
    assert HELD.encode() not in text
    assert [(f.media_type, f.size, f.problem) for f in files] == [
        ("text/html", len(text), None),
        ("image/png", len(PNG), None),
    ]


async def test_a_text_of_any_format_is_stored_scrubbed_as_a_text_and_any_other_file_as_a_download(
    env: Env, client: httpx.AsyncClient, app: FastAPI
) -> None:
    folder = _folder(env)
    (folder / "count.py").write_bytes(f"# é\nKEY = '{HELD}'\n".encode())  # bytes: Windows would write CRLF
    (folder / "runs.zip").write_bytes(b"PK\x03\x04\xff\x00")
    (folder / "wide.csv").write_bytes("runs".encode("utf-16-le"))  # valid UTF-8, but for its NULs

    files = await _store(env, client, "count.py", "runs.zip", "wide.csv")

    chat = app.state.artifacts.path_for(run_prefix(env.handle.run_id)) / "chat"
    text, *others = [(chat / each.id / each.name).read_bytes() for each in files]
    assert text.startswith("# é\nKEY = '".encode())
    assert HELD.encode() not in text
    assert others == [b"PK\x03\x04\xff\x00", "runs".encode("utf-16-le")]
    assert [(f.media_type, f.size, f.problem) for f in files] == [
        ("text/plain", len(text), None),
        ("application/octet-stream", 6, None),
        ("application/octet-stream", 8, None),
    ]


async def test_a_file_that_cannot_be_shown_is_not_stored_and_says_why(
    env: Env, client: httpx.AsyncClient, app: FastAPI, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(chat_files, "CHAT_FILE_MAX_BYTES", 32)
    folder = _folder(env)
    (folder / "large.html").write_text("x" * 33, encoding="utf-8")
    (folder / "fake.png").write_bytes(b"<html>")
    (folder / "wide.html").write_bytes("<p>".encode("utf-16"))
    (folder.parent / "outside.html").write_text("no", encoding="utf-8")
    reasons = {
        "gone.png": MISSING,
        "large.html": TOO_LARGE,
        "fake.png": NOT_PICTURE,
        "wide.html": NOT_TEXT,
        "../outside.html": OUTSIDE,
    }

    files = await _store(env, client, *reasons)

    assert {f.name: f.problem for f in files} == reasons
    assert all(f.media_type is None for f in files)
    assert not (app.state.artifacts.path_for(run_prefix(env.handle.run_id)) / "chat").exists()


@pytest.mark.skipif(sys.platform == "win32", reason="making a symlink needs a privilege on Windows")
@pytest.mark.parametrize("linked", ["file", "folder"])
async def test_a_link_out_of_the_folder_is_refused(env: Env, client: httpx.AsyncClient, linked: str) -> None:
    root = Path(env.handle.root)
    (root / "elsewhere").mkdir()
    (root / "elsewhere" / "a.html").write_text("no", encoding="utf-8")
    if linked == "folder":
        (root / "chat-files").symlink_to(root / "elsewhere")
    else:
        (_folder(env) / "a.html").symlink_to(root / "elsewhere" / "a.html")

    (file,) = await _store(env, client, "a.html")
    assert file.problem == OUTSIDE


@pytest.mark.skipif(shutil.which("sh") is None or sys.platform == "win32", reason="the container's shell is POSIX")
def test_the_containers_read_refuses_what_the_local_one_does(tmp_path: Path) -> None:
    folder = tmp_path / "chat fïles"
    folder.mkdir()
    (folder / "ok.png").write_bytes(b"12345678")
    (folder / "large.png").write_bytes(b"123456789")
    (folder / "link.png").symlink_to(folder / "ok.png")
    (folder / "sub").mkdir()
    (tmp_path / "linked").symlink_to(folder)

    def read(where: Path, name: str) -> tuple[int, str]:
        argv = ["sh", "-c", chat_files.READ, str(where), name, "8"]
        done = subprocess.run(argv, capture_output=True, check=False, text=True, timeout=10)  # noqa: S603 - fact's own command
        return done.returncode, done.stdout.strip()

    assert read(folder, "ok.png") == (0, "MTIzNDU2Nzg=")
    refused = {name: chat_files.REFUSED[read(folder, name)[0]] for name in ("gone.png", "large.png", "link.png", "sub")}
    assert refused == {"gone.png": MISSING, "large.png": TOO_LARGE, "link.png": OUTSIDE, "sub": OUTSIDE}
    assert chat_files.REFUSED[read(tmp_path / "linked", "ok.png")[0]] == OUTSIDE


class Storing:
    """`store_chat_files`, whose `gone.png` is missing."""

    def __init__(self) -> None:
        self.names: list[list[str]] = []

    @activity.defn(name=STORE_CHAT_FILES)
    async def store_chat_files(self, spec: StoreChatFilesInput) -> StoredChatFiles:
        self.names.append(spec.names)
        shown = ChatFile(id="a1", name="page.html", media_type="text/html", size=9)
        return StoredChatFiles(files=[shown, ChatFile(id="a2", name="gone.png", problem=MISSING)])


async def test_a_reply_is_recorded_with_its_files_and_the_next_turn_hears_of_those_not_shown() -> None:
    reply = "Here: ![The page](chat-files/page.html) ![The shot](chat-files/gone.png)"
    planner, storing = Planner([{"reply": reply}, {"reply": "No file."}], []), Storing()
    env = await time_skipping_env()
    real = [planner.agent_step, planner.record_message, storing.store_chat_files]
    async with workers(env.client, FakeActivities(), Planning, real=real):
        handle = await env.client.start_workflow(
            Planning.run, run_input(), id="run-chat-files", task_queue=WORKFLOW_QUEUE
        )
        try:
            await _waiting(handle, 1)
            await _act(handle, SessionActionType.SEND, "Nice")
            await _waiting(handle, 2)
        finally:
            await terminate_if_running(handle)

    assert storing.names == [["page.html", "gone.png"]]  # the second reply names none: nothing ran
    first, _said, second = planner.messages
    assert [(f.name, f.problem) for f in first.files] == [("page.html", None), ("gone.png", MISSING)]
    assert second.files == []
    told = planner.turns[1].context
    assert "chat-files/gone.png" in told
    assert MISSING in told
    assert "page.html" not in told
    assert told.endswith("Nice")
