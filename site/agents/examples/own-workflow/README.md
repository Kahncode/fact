---
title: A workflow, a route and a scheduled task of the project's own
---

The project keeps fact's stock workflows and adds its own: `quick`, for trivial tasks, implements and checks the change
and opens its PR for a person to review, without the stock workflow's review session. Its `route` hook replaces the
stock one, sending trivial tasks to `quick` and every other to the stock `standard`, which it imports from the base. A
scheduled task runs the stock `report` workflow every Monday with a prompt of the project's own.
