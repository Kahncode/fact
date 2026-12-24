"""Which prunes a runner's Docker gets, from what `docker` prints."""

import pytest
from fact.core.docker_build_cache import freed, prune_commands

BUILDX = """Usage:  docker buildx prune [OPTIONS]

Options:
  -a, --all                    Include internal/frontend images
      --filter filter          Provide filter values
  -f, --force                  Do not prompt for confirmation
      --max-used-space bytes   Maximum amount of disk space allowed to keep for cache
      --min-free-space bytes   Target amount of free disk space after pruning
      --reserved-space bytes   Amount of disk space always allowed to keep for cache
"""
OLDER = """Usage:  docker builder prune

Options:
  -a, --all                  Remove all unused build cache, not just dangling ones
      --filter filter        Provide filter values (e.g. "until=24h")
  -f, --force                Do not prompt for confirmation
      --keep-storage bytes   Amount of disk space to keep for cache
"""


@pytest.mark.parametrize(("help_text", "flag"), [(BUILDX, "--max-used-space"), (OLDER, "--keep-storage")])
def test_a_week_and_20_gb_are_two_prunes_with_the_installed_docker_s_size_flag(help_text: str, flag: str) -> None:
    assert prune_commands(help_text) == [
        ("builder", "prune", "--force", "--filter", "until=168h"),
        ("builder", "prune", "--force", flag, "20000000000"),
    ]


@pytest.mark.parametrize(
    ("output", "space"),
    [
        ("ID\tRECLAIMABLE\tSIZE\tLAST ACCESSED\nk2x9\ttrue\t1.1GB\t9 days ago\nTotal:\t1.1GB\n", "1.1GB"),
        ("Deleted build cache objects:\nk2x9v0\n\nTotal reclaimed space: 734.2MB\n", "734.2MB"),
        ("Total reclaimed space: 0B\n", ""),
    ],
)
def test_a_prune_says_what_it_freed(output: str, space: str) -> None:
    assert freed(output) == space
