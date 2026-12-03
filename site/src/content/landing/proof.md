---
title: fact builds itself.
eyebrow: The proof
# Each figure shows only when src/data/facts.json (written by scripts/site_facts.py) has its key; token_spend_usd
# comes from the public instance, once it exists.
figures:
  - { key: days_since_first_commit, label: days since the first commit }
  - { key: commits_on_main, label: commits on main }
  - { key: merged_pull_requests, label: pull requests merged }
  - { key: token_spend_usd, label: spent on tokens, unit: usd }
figures_note: Numbers are read from the repository by a script, never typed.
ctas:
  - { label: See it for yourself →, link: see_it, primary: true }
  - { label: Read the code, link: github }
illustration:
  {
    name: selfbuild,
    alt: "A robot arm at a workbench, drawing a sketch of itself, drawn in pencil",
    description: "a robot arm drawing itself",
  }
---

We build all of fact, including this very page, with fact, in public. Want to see how it works? No account needed.
