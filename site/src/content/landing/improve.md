---
title: A process that improves itself.
eyebrow: Experiments
card_title: Two prompts for implement, same tasks
sample_label: sample data
columns: [variant, runs, cost per PR, time to merge, needed a human]
winner_label: kept
note: b wins. ship it.
illustration:
  {
    name: factory,
    alt: "A small brick factory with crates on a conveyor, drawn in pencil",
    description: "a small factory, crates rolling out",
  }
---

Every run is measured, step by step: wall time, time waiting for a human, tokens and cost. Declare an experiment and fact splits runs between two versions of a workflow, a prompt or a model, so you compare them on your real work, not on a benchmark.

Keep what wins: faster, cheaper, fewer questions for you. And a run ends by writing down what it learned, for the next one to read.
