"""A workflow whose `ChangeSet` replaces its `describe` slot: the project writes the PR text itself."""

from fact.sdk import Agent, ChangeSet, PRDescription, Workflow, workflow

OWN_TITLE = "docs(widget): describe the widget"


async def describe_ourselves(change_set: ChangeSet, run: object) -> PRDescription:  # noqa: ARG001 - the slot's shape
    return PRDescription(title=OWN_TITLE, body="Our own words, from our own logic.")


@workflow("described_by_the_project")
class DescribedByTheProject(Workflow):
    implement = Agent("Implement")
    ship = ChangeSet(describe=describe_ourselves, on_green="wait")

    async def steps(self) -> None:
        await self.implement()
        await self.ship()
