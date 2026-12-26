"""
What every betterleaks scan of fact's shares: its flags, its environment, and how its report is read.

A scan of a text (`fact.core.secrets`) and of pushed commits (`fact.worker.push_check`) detect secrets on this machine
alone. betterleaks can also send what it finds to the credential's provider (`-v`, `--validate`, `-a`, `--analyze`, and
the variables `BETTERLEAKS_VALIDATE` and `BETTERLEAKS_ANALYZE`): fact never asks for it.
"""

import json
from collections.abc import Mapping
from typing import Any

# no `betterleaks:allow` comment counts, the JSON report alone on stdout, and 0 whether or not it found something
FLAGS = (
    "--no-allow-signatures", "--output", "-", "--exit-code", "0", "--silent", "--no-color", "--log-level", "error",
)  # fmt: skip
_OWN_ENV = ("BETTERLEAKS_", "GITLEAKS_")  # its config, ignore file, validation and analysis, named in the environment
# the same turned off, for a command whose environment can be added to and not taken from (`Runner.exec`): an empty
# value is no config and no ignore file, but betterleaks refuses it for a switch
ENV_OFF = {
    "BETTERLEAKS_CONFIG": "",
    "BETTERLEAKS_IGNORE_FILE": "",
    "BETTERLEAKS_VALIDATE": "false",
    "BETTERLEAKS_ANALYZE": "false",
}


def scan_env(environ: Mapping[str, str]) -> dict[str, str]:
    """`environ` without any variable betterleaks reads its settings from."""
    return {key: value for key, value in environ.items() if not key.upper().startswith(_OWN_ENV)}


def read_report(output: str | bytes) -> list[dict[str, Any]]:
    """Return the findings of a scan's report; `ValueError` when it is not the report of a scan that completed."""
    report = json.loads(output)
    if not isinstance(report, dict) or not isinstance(report.get("findings"), list):
        msg = "no findings list in the report"
        raise ValueError(msg)  # noqa: TRY004 - the content is wrong, not the caller's argument
    if (report.get("scan") or {}).get("state") != "complete":
        msg = "the scan did not complete"
        raise ValueError(msg)
    return report["findings"]
