"""A restarted `fact dev` adopts the live children it matches, stops the ones it replaces and forgets the dead."""

# ruff: noqa: F811 - the fixture imported from supervisor_env by name

import subprocess
import sys
import time
from dataclasses import replace

import psutil
from fact.cli.processes import RunDir
from fact.cli.supervisor import Supervisor
from fact.core.process_records import ProcessRecord, process_alive
from supervisor_env import SLEEPER, run_dir, sleeper  # noqa: F401 - run_dir is a fixture


def test_a_restarted_supervisor_adopts_the_live_children(run_dir: RunDir) -> None:
    specs = [sleeper("a"), sleeper("b")]
    first = Supervisor(specs, run_dir)
    first.start_missing()
    pids = {name: child.proc.pid for name, child in first.children.items()}
    procs = [psutil.Process(pid) for pid in pids.values()]
    assert {n: r.pid for n, r in run_dir.records().items()} == pids
    # `fact dev` is killed: nothing stops its children; the next one adopts them

    second = Supervisor(specs, run_dir)
    second.adopt()
    second.start_missing()

    assert {name: child.proc.pid for name, child in second.children.items()} == pids  # no duplicate started
    second.stop_all()
    assert run_dir.records() == {}
    assert not any(process_alive(proc) for proc in procs)


def test_stale_records_are_removed_and_their_process_started_again(run_dir: RunDir) -> None:
    dead = subprocess.Popen([sys.executable, "-c", "pass"])
    dead.wait(timeout=15)
    me = psutil.Process()
    run_dir.write("a", ProcessRecord("a", "source", dead.pid, time.time(), None, SLEEPER))
    run_dir.write("b", ProcessRecord("b", "source", me.pid, me.create_time() - 100, None, SLEEPER))  # a reused pid
    sup = Supervisor([sleeper("a"), sleeper("b")], run_dir)

    sup.adopt()
    assert run_dir.records() == {}
    sup.start_missing()

    try:
        assert {c.proc.pid for c in sup.children.values()}.isdisjoint({dead.pid, me.pid})
        assert set(run_dir.records()) == {"a", "b"}
    finally:
        sup.stop_all()
    assert process_alive(me)  # the process that reused the pid was left alone


def test_an_adopted_child_running_another_command_is_replaced(run_dir: RunDir) -> None:
    old = Supervisor([sleeper("api")], run_dir)
    old.start_missing()
    old_proc = old.children["api"].proc
    new_spec = replace(sleeper("api"), argv=[*SLEEPER, "new"], build="abc123")
    new = Supervisor([new_spec], run_dir)

    new.adopt()
    new.start_missing()

    try:
        assert not process_alive(old_proc)  # `adopt` waited for its end
        assert run_dir.records()["api"].build == "abc123"
    finally:
        new.stop_all()
