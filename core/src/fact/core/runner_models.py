"""
ORM models of the runners and their credentials.

Heartbeats (`fact.api.capacity`), pools' pauses (`fact.api.pool_pauses`), their harnesses' (`fact.api.harness_pauses`), GitHub runners' dispatches
(`fact.api.github_jobs`) and run tokens (`fact.api.auth.run_tokens`).
"""

from datetime import datetime
from typing import Any

from fact.core.capacity import ServingState
from fact.core.db import Base
from fact.core.model_columns import UTCDateTime
from fact.core.runner_settings import RunType
from sqlalchemy import JSON, Boolean, ForeignKey, Integer, String, Text, false, text
from sqlalchemy.orm import Mapped, mapped_column


class RunnerHeartbeat(Base):
    """
    What a runner last advertised on one pool (`PUT /api/v1/runner/heartbeat`): one row per pool and machine.

    `slots` and `free` are the machine's, which the runner's other pools may share (`shared`: never which). `free` is
    what it advertised; `taken` counts the starts `start_next` gave it since (`fact.api.capacity.take`), so
    the pool's capacity is `free - taken` until its next heartbeat says again. `runs` are the ids of the runs holding
    one of its slots, `version` the runner's fact version, `harness_sign_ins` how each harness the machine runs signs
    in, by its name (`fact.core.capacity.SignIn`, never a value), `secrets_missing` the secrets its project's harness
    values reference and it lacks, names only; None from a runner that predates them. `stopped`: the
    runner said it stopped (`fact runner stop`), so it is gone before its heartbeat is too old.
    """

    __tablename__ = "runner_heartbeats"

    pool: Mapped[str] = mapped_column(String(200), primary_key=True)
    machine_id: Mapped[str] = mapped_column(String(200), primary_key=True)
    slots: Mapped[int] = mapped_column(Integer)
    free: Mapped[int] = mapped_column(Integer)
    taken: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    hold: Mapped[str | None] = mapped_column(Text, nullable=True)  # why it advertises no free slot (Docker down)
    type: Mapped[RunType | None] = mapped_column(String(20), nullable=True)  # how it runs the pool, `docker` or `local`
    serving_state: Mapped[ServingState | None] = mapped_column(
        String(20), nullable=True
    )  # why it does not run the project
    last_seen: Mapped[datetime] = mapped_column(UTCDateTime())
    version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    runs: Mapped[list[Any] | None] = mapped_column(JSON, nullable=True)
    # unused since `harness_sign_ins` replaced it, kept: dropping it would break
    missing_secrets: Mapped[list[Any] | None] = mapped_column(JSON, nullable=True)
    harness_sign_ins: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    secrets_missing: Mapped[list[Any] | None] = mapped_column(JSON, nullable=True)
    shared: Mapped[bool | None] = mapped_column(Boolean, nullable=True)  # other pools use the machine's slots too
    stopped: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())  # it said it stopped


class PoolPause(Base):
    """
    A runner pool paused until a time (`PUT /api/v1/pools/{project}/{pool}/pause`): one row per pool, `fact.core.pool_pause`.

    A runner only moves `paused_until` later; a person's pause, and fact's for a runner configuration error, has no end (`no_end`, with `paused_until` at `NO_END`,
    `fact.core.pool_pause`) and lasts until a person clears it (`DELETE`). A row whose `paused_until` has passed holds
    nothing and stays until the next pause replaces it.
    """

    __tablename__ = "pool_pauses"

    pool: Mapped[str] = mapped_column(String(200), primary_key=True)
    paused_until: Mapped[datetime] = mapped_column(UTCDateTime())
    reason: Mapped[str] = mapped_column(Text)
    set_by: Mapped[str] = mapped_column(String(300))  # `runner <machine id>`, `person <who>`, or `fact`
    set_at: Mapped[datetime] = mapped_column(UTCDateTime())
    no_end: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    # when the pool became paused: kept while a pause is moved later or replaced before it ends, so a run a person
    # started meanwhile stays one started while the pool was paused (`PoolPause.holds`)
    since: Mapped[datetime | None] = mapped_column(UTCDateTime())
    # fact's pause for an error of a workflow's code: its file and line; NULL for every other pause
    file: Mapped[str | None] = mapped_column(String(500))
    line: Mapped[int | None] = mapped_column(Integer)
    # the home's commit holding `file`; NULL when the file is not the home's own (a base's, fact's) or not known
    home_sha: Mapped[str | None] = mapped_column(String(40))


class HarnessPause(Base):
    """
    A harness of a runner pool paused until a time, for its account's usage: one row per pool and harness key.

    A runner only moves `paused_until` later, a person clears it (`fact.core.harness_pauses`). A row whose
    `paused_until` has passed holds nothing and stays until the next pause replaces it.
    """

    __tablename__ = "harness_pauses"

    pool: Mapped[str] = mapped_column(String(200), primary_key=True)
    harness: Mapped[str] = mapped_column(String(500), primary_key=True)  # `fact.core.harness_needs.harness_key`
    label: Mapped[str] = mapped_column(Text)  # how a person sees it
    paused_until: Mapped[datetime] = mapped_column(UTCDateTime())
    reason: Mapped[str] = mapped_column(Text)
    set_by: Mapped[str] = mapped_column(String(300))  # `runner <machine id>`
    set_at: Mapped[datetime] = mapped_column(UTCDateTime())
    since: Mapped[datetime] = mapped_column(UTCDateTime())  # kept while the pause is moved later before it ends


class GitHubDispatch(Base):
    """
    A run's GitHub Actions job: the Actions run fact dispatched the runner workflow as, in `repository`.

    A job's OIDC token gets the run's credentials only when its `run_id` is one of these (`fact.api.github_jobs`).
    """

    __tablename__ = "github_dispatches"

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"), index=True)
    repository: Mapped[str] = mapped_column(String(300))  # `owner/repo`, the project's repository it runs in
    # GitHub's id of the workflow run, in decimal: past 2**31 already, and Integer is the portable integer type
    actions_run_id: Mapped[str] = mapped_column(String(30), unique=True)
    dispatched_at: Mapped[datetime] = mapped_column(UTCDateTime())


class RunToken(Base):
    """
    A session credential limited to one run (`fact.api.auth.run_tokens`), stored as its SHA-256.

    A GitHub runners job gets one in exchange for its OIDC token: it reaches that run's push tokens and artifact URLs
    only, while the run is active and until `expires_at`.
    """

    __tablename__ = "run_tokens"

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime())
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime())
