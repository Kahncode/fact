# ruff: noqa: F811, PLR2004 - F811: the fixture imported from supervisor_env by name
import sys
import threading
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import psutil
import pytest
from fact.cli import processes, supervisor
from fact.cli.processes import Child, ChildSpec, RunDir
from fact.cli.shutdown import stop_recorded
from fact.cli.supervisor import Changes, DetachError, StopRequestedError, Supervisor, run_all
from fact.core.process_records import ProcessRecord, find_process, process_alive
from supervisor_env import GRACEFUL, SLEEPER, run_dir, sleeper  # noqa: F401 - run_dir is a fixture


@pytest.fixture
def started() -> Iterator[list[psutil.Process]]:
    """Collect the processes a test leaves running on purpose, to kill them at the end."""
    procs: list[psutil.Process] = []
    yield procs
    for proc in procs:
        processes.kill_tree(proc)


def _wait_exit(child: Child) -> None:
    assert child.popen is not None
    child.popen.wait(timeout=15)


def test_a_log_over_the_limit_is_set_aside_at_the_next_start(
    run_dir: RunDir, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(processes, "MAX_LOG_BYTES", 10)
    run_dir.path.mkdir()
    run_dir.log_path("a").write_text("the output before", encoding="utf-8")
    sup = Supervisor([ChildSpec("a", [sys.executable, "-c", "print('new')"], graceful=False)], run_dir)

    sup.start_missing()
    _wait_exit(sup.children["a"])
    sup.stop_all()

    assert run_dir.old_log_path("a").read_text(encoding="utf-8") == "the output before"
    assert run_dir.log_path("a").read_text(encoding="utf-8").split() == ["new"]
    assert "new" in capsys.readouterr().out  # printed from the new file's start


def test_a_child_that_exits_is_started_again(run_dir: RunDir, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(supervisor, "RESTART_DELAY_S", 0.0)
    starts = tmp_path / "starts"
    quitter = [sys.executable, "-c", f"open({str(starts)!r}, 'a').write('up\\n'); raise SystemExit(3)"]
    sup = Supervisor([ChildSpec("q", quitter, graceful=False)], run_dir)

    sup.start_missing()
    _wait_exit(sup.children["q"])
    sup.reap()
    assert "q" not in run_dir.records()  # removed once it exited
    sup.start_missing()
    _wait_exit(sup.children["q"])
    sup.reap()

    assert starts.read_text(encoding="utf-8").splitlines() == ["up", "up"]


def test_a_child_on_exit_refuses_is_not_started_again(run_dir: RunDir, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(supervisor, "RESTART_DELAY_S", 0.0)
    exits: list[tuple[str, int | None]] = []
    quitter = [sys.executable, "-c", "raise SystemExit(3)"]
    sup = Supervisor([ChildSpec("q", quitter, graceful=False)], run_dir, on_exit=lambda *e: exits.append(e) or False)

    sup.start_missing()
    _wait_exit(sup.children["q"])
    sup.reap()
    sup.start_missing()

    assert exits == [("q", 3)]
    assert "q" not in sup.children
    assert "q" not in sup.specs


def test_detaching_leaves_every_child_running(run_dir: RunDir, started: list[psutil.Process]) -> None:
    def restarter() -> None:
        if len(run_dir.records()) == 2:
            msg = "restarting fact dev"
            raise DetachError(msg, 75)

    assert run_all([sleeper("a"), sleeper("b")], run_dir, restarter) == 75
    records = run_dir.records()
    started.extend(psutil.Process(r.pid) for r in records.values())
    assert sorted(records) == ["a", "b"]
    assert all(process_alive(p) for p in started)  # for the next `fact dev` to adopt


def test_a_graceful_child_stops_on_its_stop_file(run_dir: RunDir, capsys: pytest.CaptureFixture[str]) -> None:
    sup = Supervisor([ChildSpec("w", GRACEFUL)], run_dir)
    sup.start_missing()
    child = sup.children["w"]

    sup.stop_all()

    assert child.exit_code() == 0  # it exited by itself, not killed
    assert not run_dir.stop_path("w").exists()
    assert "w    | stopped gracefully" in capsys.readouterr().out.splitlines()


def test_killing_the_tree_stops_a_child_ignoring_its_stop_file(run_dir: RunDir) -> None:
    spec = ChildSpec("s", SLEEPER)  # graceful, but never looks at its stop file
    child = processes.start(spec, run_dir)

    processes.stop(child, run_dir, timeout=0.5)

    assert child.exited()
    assert run_dir.records() == {}


def test_run_all_prefixes_output_and_stops_every_child_on_a_stop_request(
    run_dir: RunDir, capsys: pytest.CaptureFixture[str]
) -> None:
    def restarter() -> None:
        if "up" in run_dir.log_path("a").read_text(encoding="utf-8"):
            msg = "upgrade done"
            raise StopRequestedError(msg)

    assert run_all([sleeper("a"), sleeper("b")], run_dir, restarter) == 0
    assert run_dir.records() == {}
    out = capsys.readouterr().out.splitlines()
    assert "a    | up" in out
    assert "fact | upgrade done" in out


def test_a_stop_file_written_by_fact_shutdown_stops_every_child_and_returns_0(
    run_dir: RunDir, capsys: pytest.CaptureFixture[str]
) -> None:
    def restarter() -> None:  # `fact shutdown`, from another process, once the worker is up
        log = run_dir.log_path("worker")
        if log.exists() and "ready" in log.read_text(encoding="utf-8"):
            run_dir.request_stop("worker")

    assert run_all([sleeper("temporal"), ChildSpec("worker", GRACEFUL)], run_dir, restarter) == 0
    assert run_dir.records() == {}
    out = capsys.readouterr().out.splitlines()
    assert "worker   | stopped gracefully" in out
    assert out.count("worker   | ready") == 1  # never started again
    assert "fact     | stopped; open runs carry on at the next `fact dev`" in out


def test_fact_shutdown_during_a_slow_restarter_is_not_undone(
    run_dir: RunDir, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # Regression: `fact shutdown` removed the stop file with the record while `fact dev` was busy (`--follow`'s git
    # fetch), so `fact dev` never saw it and started the stopped children again.
    monkeypatch.setattr(supervisor, "RESTART_DELAY_S", 0.0)
    done = threading.Event()

    def restarter() -> None:
        log = run_dir.log_path("worker")
        if done.is_set():
            if "worker" in run_dir.records():  # started again: the shutdown was undone
                raise KeyboardInterrupt
        elif log.exists() and "ready" in log.read_text(encoding="utf-8"):
            shutdown = threading.Thread(target=stop_recorded, args=(run_dir, lambda _: None))
            shutdown.start()
            shutdown.join(timeout=30)  # the slow restarter: busy until `fact shutdown` is done
            done.set()

    assert run_all([sleeper("temporal"), ChildSpec("worker", GRACEFUL)], run_dir, restarter) == 0
    assert run_dir.records() == {}
    assert capsys.readouterr().out.count("worker   | ready") == 1


def test_ctrl_c_stops_every_child_and_returns_130(run_dir: RunDir) -> None:
    def restarter() -> None:
        if len(run_dir.records()) == 2:
            raise KeyboardInterrupt

    assert run_all([sleeper("a"), sleeper("b")], run_dir, restarter) == 130
    assert run_dir.records() == {}


def test_restarter_replaces_adds_and_retires_children_and_keeps_the_others(run_dir: RunDir) -> None:
    kept: list[int] = []
    stopped: list[psutil.Process] = []

    def restarter() -> Changes | None:
        records = run_dir.records()
        if not kept and len(records) == 2:
            kept.append(records["a"].pid)
            return Changes(start=[replace(sleeper("b"), build="new"), sleeper("c")])
        if kept and records.get("b", ProcessRecord("b", "", 0, 0, None, [])).build == "new" and "c" in records:
            assert records["a"].pid == kept[0]  # `a` kept running
            kept.append(records["c"].pid)
            stopped.append(psutil.Process(records["c"].pid))
            return Changes(stop=["c"])
        if len(kept) == 2:
            assert "c" not in records  # stopped, and not started again
            raise KeyboardInterrupt
        return None

    assert run_all([sleeper("a"), sleeper("b")], run_dir, restarter) == 130
    assert not process_alive(stopped[0])


def test_a_record_holds_role_build_pid_start_time_port_and_command(
    run_dir: RunDir, started: list[psutil.Process]
) -> None:
    child = processes.start(ChildSpec("api", SLEEPER, build="abc", port=8100), run_dir)
    started.append(child.proc)

    record = run_dir.records()["api"]

    assert (record.role, record.build, record.pid, record.port, record.command) == (
        "api",
        "abc",
        child.proc.pid,
        8100,
        SLEEPER,
    )
    assert find_process(record) is not None
