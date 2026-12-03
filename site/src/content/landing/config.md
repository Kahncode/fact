---
title: Your factory is code.
eyebrow: Infrastructure as code
code_path: .fact/workflows/standard.py
code_label: simplified
code: |
  @workflow("standard")
  class Standard(Workflow):
      implement = Agent("Implement")
      checks    = Checks("Checks", fix=implement)
      ship      = ChangeSet(on_green="merge")

      async def steps(self):
          await self.implement(self.task)
          await self.checks()
          await self.ship()
note: the same file the run follows.
illustration:
  {
    name: blueprint,
    alt: "A rolled-out blueprint with a pencil and compass, drawn in pencil",
    description: "a blueprint, a pencil and a compass",
  }
---

The workflows, prompts, checks, schedules and experiments live in your repository, reviewed and versioned like everything else. Your agent can write them. Merge a change and the factory runs it within the minute; runs already going finish on the old one.
