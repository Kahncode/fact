---
title: A Python project on fact's stock workflows
---

The `.fact/` most projects need: `extends: stock` gives fact's own workflows, hooks and prompts, so the project holds
only its config and its commands. The commands are the ones its CI runs. The stock image has Python and uv, so no
sandbox is added.
