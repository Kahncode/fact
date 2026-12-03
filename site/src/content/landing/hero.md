---
title: A software factory for humans.
circle: humans.
wordmark: fact
logo_alt: fact's logomark, a pencil portrait on a sage disc
ctas:
  - { label: See it for yourself →, link: see_it, primary: true }
  - { label: Join the community, link: "#community" }
# What waits in the Inbox: an agent's question and a change to review. Two of them, never a red CI.
cards:
  - chip: Needs you
    title: A question on Checkout retries.
    code: fact#212
    body: "The spec says retry 3 times; the payment provider allows 2. Which one wins?"
    actions: [Answer, Open the task]
  - chip: Needs you
    title: Billing export, ready for your review.
    code: PR #431
    body: It changes the public API, so it waits for you. Checks are green.
    actions: [Review the PR]
# {runs} is the sample day's run count (src/samples/landing.yaml)
note: "{runs} runs today. two of them need me."
wall_label: Runs going through fact, scrolling past.
---

Agents write the code. You architect, steer and decide, and fact asks you only for what matters. Be the creative engineer you always wanted to be.
