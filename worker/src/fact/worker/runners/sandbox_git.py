"""
How fact runs its own git commands in a `docker` sandbox, out of the reach of the agent working there.

The agent controls its container: it can put a program named `git` early on `PATH`, change its user's git config or a
clone's hooks. So `FACT_GIT` runs `/usr/bin/git` by its absolute path through `/usr/bin/env`, which turns the user's
and the system git config off and limits `PATH` to root-owned folders (where git finds `git-lfs` and its transports;
in argv, not the env, so the host's `docker` client keeps its own `PATH`), with `clone_overrides` and the credential
helper passed with `-c`: a `git` on the agent's `PATH`, a helper or hook in its config or a setting of the clone never
sees the command's token (a setting `-c` cannot take back makes the push refuse the clone: `git_push.unsafe_setting`;
`docs/spec/09-runners-and-harnesses.md`, Execution zones).
"""

from fact.worker.runners.base import FactGit, clone_overrides

TOKEN_ENV = "GITHUB_TOKEN"  # noqa: S105 - the variable's name, not a token
# prints the token of the command's environment; the agent's git reads it from the user's global config
CREDENTIAL_HELPER = f'!f() {{ test "$1" = get && echo username=x-access-token && echo "password=${TOKEN_ENV}"; }}; f'
GIT = "/usr/bin/git"  # where the sandbox image must have git: fact never looks it up on the agent's `PATH`
ENV = "/usr/bin/env"
NO_FILE = "/dev/null"
# the image's root-owned folders: where git finds `git-lfs` and the programs of its transports
SAFE_PATH = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
_GIT_CONFIG_OFF = ("GIT_CONFIG_GLOBAL=" + NO_FILE, "GIT_CONFIG_SYSTEM=" + NO_FILE, "GIT_CONFIG_NOSYSTEM=1")
FACT_GIT = FactGit(
    (ENV, f"PATH={SAFE_PATH}", *_GIT_CONFIG_OFF, GIT),  # in argv, not the env: the host's `docker` keeps its `PATH`
    config=(
        *clone_overrides(NO_FILE),
        ("credential.helper", ""),  # an empty value drops the helpers the clone's config names
        ("credential.https://github.com.helper", CREDENTIAL_HELPER),
    ),
)
# the agent's git reads its token through the same helper, set in its user's global config
AGENT_HELPER = [GIT, "config", "--global", "credential.https://github.com.helper", CREDENTIAL_HELPER]
# at prepare: the image has both, else prepare fails saying so
_CHECK = (
    'test -x "$0" && test -x "$1" || { echo "the sandbox image lacks $0 or $1, which fact runs its git with"; exit 1; }'
)
CHECK_GIT = ["/bin/sh", "-c", _CHECK, ENV, GIT]
