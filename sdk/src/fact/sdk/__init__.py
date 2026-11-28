"""
The SDK project workflows import: the `workflow` decorator, the `Workflow` base class and the step types.

```python
@workflow("standard")
class Standard(Workflow):
    implement = Agent("Implement", prompt="implement")
    checks = Checks("Lint and test", ["lint", "test"], fix=implement, max_fixes=3)
    ship = ChangeSet(ci_fix=Agent("Fix CI", prompt="fix_ci"), max_ci_fixes=2, on_green="merge")

    async def steps(self) -> None:
        await self.implement()
        await self.checks()
        await self.ship()
```
"""

from fact.core.activity_contract import PRDescription
from fact.sdk.base import FactWorkflow as Workflow
from fact.sdk.base import define as workflow
from fact.sdk.change_set_step import ChangeSet
from fact.sdk.checks import Checks
from fact.sdk.stages import Stage, StageGroup
from fact.sdk.steps import Agent, AgentResult

__all__ = [
    "Agent",
    "AgentResult",
    "ChangeSet",
    "Checks",
    "PRDescription",
    "Stage",
    "StageGroup",
    "Workflow",
    "workflow",
]
