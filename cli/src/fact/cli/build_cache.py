"""A runner's cleanup pass prunes Docker's build cache where the daemon is fact's alone (`fact.core.docker_build_cache`)."""

from fact.cli.removal import Report
from fact.cli.sandbox_docker import DockerCli, DockerError
from fact.core.docker_build_cache import INFO, PRUNE_HELP, freed, may_prune, prune_commands


def prune_build_cache(report: Report, docker: DockerCli) -> None:
    """Prune on rootless Docker, saying what each prune freed; a failure is noted and tried again at the next pass."""
    try:
        if not may_prune(docker.output(INFO)):
            return
        for command in prune_commands(docker.output(PRUNE_HELP)):
            if space := freed(docker.output(command)):
                report.echo(f"pruned Docker's build cache ({' '.join(command[3:])}): freed {space}")
    except DockerError as exc:
        report.note(f"could not prune Docker's build cache ({exc}); the next pass tries again")
