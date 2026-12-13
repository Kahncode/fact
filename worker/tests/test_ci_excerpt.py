"""The excerpt of a failed CI job's log a fix session reads: where the job failed, not only how its log ended."""

from fact.core.payload_text import CUT_MARKER, cut_text
from fact.worker.activities.ci import EXCERPT_BYTES
from fact.worker.ci_excerpt import excerpt

TEST_ID = "api/tests/test_orphan_workflows.py::test_an_old_workflow_is_terminated"
PYTEST = [
    "##[group]Run uv run pytest",
    "uv run pytest",
    "##[endgroup]",
    *(f"api/tests/test_{i}.py ........ [ {i}%]" for i in range(300)),
    "=================================== FAILURES ===================================",
    "______________________ test_an_old_workflow_is_terminated ______________________",
    "    async def test_an_old_workflow_is_terminated(session):",
    ">       assert terminated == ['wf-old']",
    "E       AssertionError: assert [] == ['wf-old']",
    "api/tests/test_orphan_workflows.py:42: AssertionError",
    "=========================== short test summary info ============================",
    f"FAILED {TEST_ID} - AssertionError: assert [] == ['wf-old']",
    "================= 1 failed, 2400 passed in 312.04s (0:05:12) ==================",
    "##[error]Process completed with exit code 1.",
]
TEARDOWN = [f"postgres-1  | 2026-12-09 10:00:{i % 60:02d} UTC LOG:  shutting down worker {i}" for i in range(400)]


def test_a_pytest_failure_followed_by_teardown_keeps_the_failed_test_and_its_assertion() -> None:
    log = "\n".join([*PYTEST, "Post job cleanup.", *TEARDOWN])
    assert len("\n".join(TEARDOWN).encode()) > EXCERPT_BYTES

    text = excerpt(log, EXCERPT_BYTES)

    assert len(text.encode()) <= EXCERPT_BYTES
    assert f"FAILED {TEST_ID} - AssertionError: assert [] == ['wf-old']" in text
    assert "E       AssertionError: assert [] == ['wf-old']" in text
    assert "##[error]Process completed with exit code 1." in text
    assert "test_299.py" in text  # the failing step's output up to its error, as much as fits
    assert "shutting down worker 399" not in text  # the teardown is left out
    assert text.startswith(f"{CUT_MARKER}: the log away from where the job failed is cut")
    assert "lines left out ...]" in text


def test_a_log_without_a_mark_gives_its_end() -> None:
    log = "\n".join(f"line {i}" for i in range(2000))
    assert excerpt(log, EXCERPT_BYTES) == cut_text(log, EXCERPT_BYTES, tail=True)


def test_a_short_log_is_kept_whole() -> None:
    log = "\n".join(PYTEST[-4:])
    assert excerpt(log, EXCERPT_BYTES) == log


def test_a_job_where_every_test_errors_keeps_its_summary() -> None:
    errors = [
        f"ERROR api/tests/test_{i}.py::test_{i} - psycopg.OperationalError: connection refused" for i in range(80)
    ]
    log = "\n".join(
        [
            "##[group]Run uv run pytest",
            *(f"api/tests/test_{i}.py E [ {i}%]" for i in range(80)),
            "=========================== short test summary info ============================",
            *errors,
            "========================= 80 errors in 12.04s =========================",
            "##[error]Process completed with exit code 1.",
            "Post job cleanup.",
            *TEARDOWN,
        ]
    )

    text = excerpt(log, EXCERPT_BYTES)

    assert len(text.encode()) <= EXCERPT_BYTES
    assert errors[0] in text
    assert "shutting down worker 399" not in text
