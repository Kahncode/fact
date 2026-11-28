"""
The SDK project workflows import: the `workflow` decorator, the `Workflow` base class and the step types.

```python
@workflow("standard")
class Standard(Workflow):
    implement = Agent("Implement", prompt="implement")
    checks = Checks("Lint and test", ["lint", "test"], fix=implement, max_fixes=3)

    async def steps(self) -> None:
        await self.implement()
        await self.checks()
```
"""

from fact.sdk.base import FactWorkflow as Workflow
from fact.sdk.base import define as workflow
from fact.sdk.checks import Checks
from fact.sdk.stages import Stage, StageGroup
from fact.sdk.steps import Agent, AgentResult

__all__ = ["Agent", "AgentResult", "Checks", "Stage", "StageGroup", "Workflow", "workflow"]
