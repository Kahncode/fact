# Gate buttons say what they do

**What:** Checks out of fixes open their gate with `human_need: retry` (`HumanNeed.RETRY`): the card shows Try again, with optional instructions, and Stop. A gate with no need is a choice: Approve and Decline, or the names its workflow gives (`self.gate(stage, details, approve="Deploy", decline="Don't deploy")`), kept in the gate's details as `approve_label` and `decline_label` and given by the API on the notification and on `needs`. The wire decision stays `approve` or `reject`. The demo snapshot restores the outputs of a gate it opens again (`gate_id`, `stage`, `details` from its inputs), without which the API found no need and every gate showed as a choice, and words older gates as today's. Version 0.24.2.

**Why:** Approve and Reject were the card's fallback, so they showed where nothing is approved. Answer and Stop was rejected for checks out of fixes: an answer is required text, and a person who only wants another try has nothing to say. `retry` is fact's own: an agent's answer schema offers only `action` and `instruction`.

**Choices:** Stop on that gate is the run page's Stop, so the run ends `stopped`, not `needs_human` as Reject ended it. Onboarding's `review` and `connect` keep Approve and Decline until their own change.
