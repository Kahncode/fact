---
title: Code and agents, together.
eyebrow: What we do about it
cards:
  - {
      title: Sandboxed agents,
      body: "Each run works in its own container. An agent can read and write code; it holds no tracker write token.",
    }
  - {
      title: Checks that are code,
      body: "Tests, lint and merge guards run as plain commands. The model doesn't get to say they passed.",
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

Code is deterministic: it decides what runs next, runs the checks, guards the merge. Agents are not: they work inside those walls, in sandboxes, and never hold a tracker write token. That is how fact gets to determinism. It still takes good engineering practice to steer agents into building the right thing, and that part stays with you.
