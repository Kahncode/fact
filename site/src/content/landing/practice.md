---
title: Code and agents, together.
eyebrow: What we do about it
cards:
  - {
      title: Sandboxed agents,
      body: "Each run works in its own container, on its own branch. An agent writes code; it never merges it itself.",
    }
  - {
      title: Checks that are code,
      body: "Tests, lint and merge guards run as plain commands. The model doesn't get to say they passed.",
    }
  - {
      title: Models that check each other,
      body: "Pick the model for each step: one writes the change, another reviews it, with none of the first one's blind spots. Claude Code today; another harness is an adapter away.",
    }
  - {
      title: A human for what matters,
      body: "Risky changes wait for your review. Everything else merges, and says so.",
    }
illustration:
  {
    name: shepherd,
    alt: "A shepherd with small robot sheep, drawn in pencil",
    description: "a shepherd with small robot sheep",
  }
---

Code is deterministic: it decides what runs next, runs the checks, guards the merge. Agents are not: they work inside those walls. That is how fact keeps its agents on the road. It still takes good engineering practice to steer them into building the right thing, and that part stays with you.
