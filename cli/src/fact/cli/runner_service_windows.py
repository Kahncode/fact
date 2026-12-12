"""The runner's user service on Windows: a Scheduled Task at logon (`fact.cli.runner_service`)."""

import csv
import os
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from xml.sax.saxutils import escape

from fact.cli.runner_service import NAME, RUN, Service, ServiceState, _check


def _windows_user() -> str:
    user = os.environ.get("USERNAME", "")
    domain = os.environ.get("USERDOMAIN")
    return f"{domain}\\{user}" if domain else user


@dataclass
class ScheduledTask(Service):
    """
    A Scheduled Task at the user's logon, run with their own token.

    Task Scheduler restarts it only when it fails to launch, never when it exits: the task's process keeps the runner
    itself, starting it again whenever it exits (`keep_running`).

    Its definition is the XML `schtasks /Create /XML` reads; the copy kept in the runner home (`definition`) is what
    was registered, removed with it.
    """

    user: str = field(default_factory=_windows_user)

    @property
    def definition(self) -> Path:
        return self.folder / "run" / f"{NAME}.xml"

    def command(self) -> tuple[str, str]:
        """Return the task's program and its arguments: `pythonw.exe` beside the Python, so no console window opens."""
        argv = self.argv()
        python = Path(argv[0])
        windowless = python.with_name("pythonw.exe")
        program = str(windowless) if python.name.lower() == "python.exe" and windowless.is_file() else argv[0]
        return program, subprocess.list2cmdline(argv[1:])

    def xml(self) -> str:
        program, arguments = self.command()
        user = escape(self.user)
        return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Description>fact runner: serves this machine's pools (fact runner status)</Description>
  </RegistrationInfo>
  <Triggers>
    <LogonTrigger>
      <Enabled>true</Enabled>
      <UserId>{user}</UserId>
    </LogonTrigger>
  </Triggers>
  <Principals>
    <Principal id="Author">
      <UserId>{user}</UserId>
      <LogonType>InteractiveToken</LogonType>
      <RunLevel>LeastPrivilege</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <AllowHardTerminate>true</AllowHardTerminate>
    <StartWhenAvailable>true</StartWhenAvailable>
    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>
    <IdleSettings>
      <StopOnIdleEnd>false</StopOnIdleEnd>
      <RestartOnIdle>false</RestartOnIdle>
    </IdleSettings>
    <AllowStartOnDemand>true</AllowStartOnDemand>
    <Enabled>true</Enabled>
    <Hidden>false</Hidden>
    <RunOnlyIfIdle>false</RunOnlyIfIdle>
    <WakeToRun>false</WakeToRun>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
    <Priority>7</Priority>
    <RestartOnFailure>
      <Interval>PT1M</Interval>
      <Count>999</Count>
    </RestartOnFailure>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>{escape(program)}</Command>
      <Arguments>{escape(arguments)}</Arguments>
      <WorkingDirectory>{escape(str(self.folder))}</WorkingDirectory>
    </Exec>
  </Actions>
</Task>
"""

    def install(self) -> None:
        self.definition.parent.mkdir(parents=True, exist_ok=True)
        self.definition.write_text(self.xml(), encoding="utf-16")
        _check(["schtasks", "/Create", "/TN", NAME, "/XML", str(self.definition), "/F"])

    def uninstall(self) -> None:
        RUN(["schtasks", "/End", "/TN", NAME])
        RUN(["schtasks", "/Delete", "/TN", NAME, "/F"])
        self.definition.unlink(missing_ok=True)

    def start(self) -> None:
        _check(["schtasks", "/Run", "/TN", NAME])

    def stop(self) -> None:
        _check(["schtasks", "/End", "/TN", NAME])

    def state(self) -> ServiceState:
        done = RUN(["schtasks", "/Query", "/TN", NAME, "/FO", "CSV", "/NH"])
        if done.code == 127:  # noqa: PLR2004 - no schtasks
            return ServiceState.UNAVAILABLE
        if done.code != 0:
            return ServiceState.NOT_INSTALLED
        rows = [r for r in csv.reader(done.out.splitlines()) if len(r) >= 3]  # noqa: PLR2004 - name, next run, status
        running = any(r[2].strip().lower() == "running" for r in rows)
        return ServiceState.RUNNING if running else ServiceState.STOPPED
