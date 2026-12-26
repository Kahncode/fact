"""
A run's recorded stages (`runs.manifest`) and its workflow version's shape.

A version is the shape of the manifest: each stage's id, executor and `loops_to`, in order, labels aside
(`fact.api.insight_versions`). Its hash is kept beside the manifest, so a query picks one version's runs in SQL.
"""

import hashlib
import json
from typing import Any

from sqlalchemy import JSON, Index, String
from sqlalchemy.orm import Mapped, declared_attr, mapped_column, validates

type Manifest = list[dict[str, Any]]
type Shape = tuple[tuple[Any, Any, Any], ...]


def shape(manifest: Manifest) -> Shape:
    """Return the stage graph's shape: each stage's id, executor and `loops_to`, in order, labels aside."""
    return tuple((stage.get("id"), stage.get("executor"), stage.get("loops_to")) for stage in manifest)


def shape_hash(manifest: Manifest) -> str:
    return hashlib.sha256(json.dumps(shape(manifest)).encode()).hexdigest()


class StageManifest:
    """Columns of `runs`."""

    # the workflow's stage manifest at its start (`Workflow.manifest()`): the graph the UI draws; None before that. Most of
    # a row's bytes, so a query that uses it asks (`undefer`) and any other read raises
    manifest: Mapped[Manifest | None] = mapped_column(JSON, deferred=True, deferred_raiseload=True)
    # `shape_hash` of `manifest`, set with it: the runs of one version
    manifest_shape: Mapped[str | None] = mapped_column(String(64))

    @declared_attr.directive
    def __table_args__(cls) -> tuple[Index]:  # noqa: N805 - a class-level attribute
        """Index one version's runs."""
        return (Index("ix_runs_project_workflow_shape", "project_id", "workflow_type", "manifest_shape"),)

    @validates("manifest")
    def _keep_shape(self, _key: str, manifest: Manifest | None) -> Manifest | None:
        self.manifest_shape = shape_hash(manifest) if manifest else None
        return manifest
