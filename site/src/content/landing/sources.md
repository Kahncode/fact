---
title: Plug it in.
eyebrow: Integrations
# each source's stamp: "soon" for one not built yet (the honesty rule), anything else for one there today
soon: soon
sources:
  - { name: GitHub Issues, stamp: today }
  - { name: "Errors, incidents, user feedback", stamp: yours }
  - { name: Slack, stamp: soon }
  - { name: Linear, stamp: soon }
issue:
  { chip: ready, title: '"Chart labels are unreadable in dark mode"', note: from user feedback }
change:
  {
    chip: merged,
    title: "Chart labels use the theme's ink colour",
    note: "checks green · reviewed",
  }
note: Incident reported at 2am. I wake up to a fix PR waiting in the morning!
---

Issues, error reports, incident alerts, user feedback, a message in Slack: wherever work shows up, fact can pick it up, fix it and ship it. You stay in control of how that happens.

We will build the common integrations, and our API makes it easy to add your own.
