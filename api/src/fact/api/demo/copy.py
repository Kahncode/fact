"""
The demo's copy of a bundle, made ready to serve before the API starts on it.

Its project reads its settings and workflows from the bundle's `home/.fact/` (never GitHub), is public, and has no
organization, so the API's start gives it `default`'s (`fact.api.organizations.assign_missing`): a project of `_factory`
would be internal, which no visitor reads. Only the copy is written, never the bundle.
"""

import sqlite3
from contextlib import closing
from pathlib import Path

from fact.api.demo.bundle import DATABASE, BundleError
from fact.core.enums import ProjectVisibility


def prepare_copy(data_dir: Path, project: str, home: Path) -> None:
    """Point `project` at `home`, make it public and drop its organization, in the copy's database."""
    with closing(sqlite3.connect(data_dir / DATABASE)) as db, db:
        updated = db.execute(
            "UPDATE projects SET path = ?, visibility = ?, organization_id = NULL WHERE name = ?",
            (home.as_posix(), ProjectVisibility.PUBLIC.value, project),
        ).rowcount
    if updated != 1:
        msg = f"the bundle holds no project {project!r}"
        raise BundleError(msg)
