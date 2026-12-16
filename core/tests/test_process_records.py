import subprocess
import sys

import psutil
from fact.core.process_records import process_alive


def test_a_finished_process_is_not_alive_while_its_handle_is_held() -> None:
    finished = subprocess.Popen([sys.executable, "-c", "pass"])
    proc = psutil.Process(finished.pid)
    finished.wait()

    assert not process_alive(proc)  # `finished` still holds its handle: Windows keeps listing the pid
    assert process_alive(psutil.Process())
