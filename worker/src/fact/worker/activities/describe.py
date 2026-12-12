"""
`describe_change_set`: the default `describe` slot's PR title and body, filled from the project's PR template.

The template is `.fact/templates/pr_body.md` of the home repository's clone in the workspace, read from the run's
branch like the prompts, so a change to it applies to the run that makes it; without one, the default template
(`fact.worker.pr_body`). A `workspace`-zone activity: the file is read through the runner. The framework's own part
of the description (`## Review`, the footer) is added when the PR is opened, whatever body a slot wrote.
"""

from fact.core.activity_contract import DESCRIBE_CHANGE_SET
from fact.core.change_set_inputs import DescribeChangeSetInput, PRDescription
from fact.worker.pr_body import PROJECT_TEMPLATE, PRTemplateError, default_template, describe_values, render_description
from fact.worker.runners.base import Runner, RunnerError
from fact.worker.workspace_read import read_text
from temporalio import activity
from temporalio.exceptions import ApplicationError


def _non_retryable(message: str) -> ApplicationError:
    return ApplicationError(message, non_retryable=True)


class DescribeActivities:
    def __init__(self, runner: Runner) -> None:
        self._runner = runner

    @activity.defn(name=DESCRIBE_CHANGE_SET)
    async def describe_change_set(self, spec: DescribeChangeSetInput) -> PRDescription:
        """Return the PR's title and its body, the project's template (else the default) filled from `spec`."""
        template = await self._template(spec) or default_template()
        try:
            body = render_description(template, describe_values(spec))
        except PRTemplateError as exc:
            msg = f"{PROJECT_TEMPLATE}: {exc}"
            raise _non_retryable(msg) from exc
        return PRDescription(title=spec.title, body=body)

    async def _template(self, spec: DescribeChangeSetInput) -> str | None:
        repos = spec.handle.repos
        name = spec.home_repo or next(iter(repos), None)
        if name is None or name not in repos:
            msg = f"home repository {name!r} is not in the workspace"
            raise _non_retryable(msg)
        try:
            return await read_text(self._runner, spec.handle, repos[name], PROJECT_TEMPLATE)
        except (RunnerError, UnicodeDecodeError) as exc:
            msg = f"cannot read {PROJECT_TEMPLATE} in {name}: {exc}"
            raise _non_retryable(msg) from exc
