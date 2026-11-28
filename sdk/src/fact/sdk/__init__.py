"""
The SDK project workflows import: the `workflow` decorator, the `FactWorkflow` base class and the stage manifest.

```python
@workflow("standard")
class Standard(FactWorkflow):
    async def steps(self) -> None: ...
```
"""

from fact.sdk.base import FactWorkflow, Stage, stages
from fact.sdk.base import define as workflow

__all__ = ["FactWorkflow", "Stage", "stages", "workflow"]
