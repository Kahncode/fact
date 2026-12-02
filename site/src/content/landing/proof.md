---
title: fact builds itself.
eyebrow: The proof
# Each figure shows only when src/data/facts.json (written by scripts/site_facts.py) has its key; token_spend_usd
# comes from the public instance, once it exists.
figures:
  - { key: days_since_first_commit, label: days since the first commit }
  - { key: commits_on_main, label: commits on main }
  - { key: merged_pull_requests_by_fact, label: pull requests opened by fact and merged }
  - { key: token_spend_usd, label: spent on tokens, unit: usd }
figures_note: Numbers are read from the repository by a script, never typed.
ctas:
  - { label: See it for yourself →, link: see_it, primary: true }
  - { label: Read the code, link: github }
run_chip: merged
note: a real run. red step included.
---

Every line of fact was written by fact, in public. Its own factory is open: the runs, the logs, the costs, the PRs, the mistakes. No account needed.
