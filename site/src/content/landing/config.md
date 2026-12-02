---
title: Write the spec. fact does the rest.
eyebrow: Spec-driven development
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
---

You define the specification; fact breaks it into issues, writes the code, runs the checks and comes back to you only for a decision. And the factory itself is configuration as code: the workflows, prompts, checks, schedules and experiments live in your repository, versioned like everything else. Change a file and the factory changes with it; runs already going finish on the old one.
