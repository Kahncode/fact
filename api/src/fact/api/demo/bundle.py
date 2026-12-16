"""
A demo bundle's layout and manifest, shared by the script that writes one and the server that reads it.

The bundle is a data folder (`Settings.data_dir`): `fact.db` and `artifacts/`, plus `home/.fact/` (the project's own
settings and workflows, read there instead of from GitHub) and `demo.json` (`Manifest`).
"""

from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel, field_validator

MANIFEST = "demo.json"
DATABASE = "fact.db"  # as `Settings.db_path` names it
ARTIFACTS = "artifacts"  # as `Settings.artifacts_dir` names it
HOME = "home"  # the project's checkout as far as the API reads it: its `.fact/` alone


class BundleError(Exception):
    """The folder is not a demo bundle; the message says why."""


class Manifest(BaseModel):
    """Which project the bundle holds and the moment it shows."""

    project: str
    at: datetime  # the snapshot's moment: the demo's now

    @field_validator("at")
    @classmethod
    def _aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            msg = "the moment needs a time zone (`Z` for UTC)"
            raise ValueError(msg)
        return value.astimezone(UTC)


def write_manifest(bundle: Path, manifest: Manifest) -> None:
    (bundle / MANIFEST).write_text(manifest.model_dump_json(indent=2) + "\n", encoding="utf-8")


def read_manifest(bundle: Path) -> Manifest:
    """Read the bundle's manifest; `BundleError` when the folder is not a bundle."""
    path = bundle / MANIFEST
    if not (bundle / DATABASE).is_file():
        msg = f"{bundle} is not a demo bundle: it has no {DATABASE}"
        raise BundleError(msg)
    try:
        return Manifest.model_validate_json(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        msg = f"{bundle} is not a demo bundle: it has no {MANIFEST}"
        raise BundleError(msg) from None
    except ValueError as exc:
        msg = f"{path} is invalid: {exc}"
        raise BundleError(msg) from exc
