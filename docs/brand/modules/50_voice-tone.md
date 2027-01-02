# Module 50 — Voice & Tone

> Status: done (session 1, 1 Dec 2026). Its first answers were pre-captured in an earlier brand-voice interview: These
> answers came from an early brand-voice interview (1 Dec 2026), before discovery. Revisit them when the interview
> reaches this module: the earlier modules may change them.

---

## Raw

### Q1. The founder's approved copy (session 1, discovery)

> "I like the sound scary is because it is. I like the don't like it or not happy question mark, fork it. I like the see
> it for yourself."

> "I like to talk about humans, and the term humans is key in the copy. You're a human and other things are not human,
> and maybe it's the software factory for humans. It's a cool tagline, I don't know. But I want to kind of put the human
> experience at the center of it."

Approved lines so far (all sessions):

- "Sounds scary? It's because it is!"
- "Not happy? Fork it."
- "See it for yourself."
- "A software factory for humans." (tagline candidate)
- "One good architect with a factory beats a team of developers without one." (module 20)
- "A software factory that builds itself." / "The laid-back software factory." (tagline candidates, module 20)
- "fact has built 100% of its code itself."
- "fact produces great applications because we apply state-of-the-art software engineering practices to it: steering
  architecture, improving security and controlling the amount of slop."

### Q2. "You" or "human" in the app?

> "U is U. Some, like the stats is like how many PRs needed humans, but you are one of the humans, and when we address
> you like a human, so it's you. Hey, you have something to do this."

> "you is part of the copy. Just like we is part of the copy, and fact talking about itself is part of the copy. So all
> of these talk about different people. We is me for now, and maybe one day a team of maintainers. You is you, the user.
> We love you."

Pronoun system (Q2):

| Word | Who | Where |
| --- | --- | --- |
| fact | the product, in the third person; never "I" | everywhere |
| we | the maintainers: the founder today, maybe a team one day | landing page, docs, blog; never in the app's status text |
| you | the reader, one person | everywhere; the app addresses you directly ("Needs you") |
| humans | the role next to the agents, counted in the stats and named in the thesis | metrics ("PRs that needed a human"), landing copy |

### Q3. The app's voice when something goes wrong (three drafts of an Inbox card)

> "the app's own voice is still the first one. It's short and to the point. CI is still red after 2 fixes. Look at the
> PR, then click retry or stop. I really like one better, I think."

> "That doesn't mean we take ourselves seriously, though. But trying to inject jokes on top of technical context is
> something to avoid."

> "We want to speak human language, though, and not machine language. So maybe that's the important part. If you dump me
> a lot of technical things, and I've been running factory for months, I'm not very close to the code and the
> technology, and so you need to give me both something for humans and maybe the log for machines, or the log
> extraction. But realistically, you need to talk to a human. So I'm talking to you as an instrument. Does that make
> sense?"

Decided (Q3): the app is the instrument (draft 1). No jokes on top of technical context. Human language first, the
machine detail (log, extract) beside it, never instead of it. The "goes right" case was not answered; assumed the same
register.

### Q4. Does the landing page swear?

> "No, do not swear. I swear, but the brand does not swear."

### Q5. "Developers will die": say it, invite, or keep private?

> "you don't have to use the word dying if you think that this is unfair, but I think this is still cocky copy and a hot
> take that isn't such a hot take. Developers are dying, and developers are a job of the past. Writing code is a job of
> the past."

> "I don't think anyone will be hurt by option 1, but if they are, then maybe that's the way for them to reevaluate
> their options and to look at fact."

Decided (Q5): say it (option 1). Interviewer's framing to keep it fair: aim at the job, never at the people ("Writing
code is a job of the past. Engineering isn't.").

### Q6. British or American English?

> "we write actually American English. However, we definitely do not use the American dates system or metrics because
> that is just [...]. We are European. But I think international English tends to be American, and I probably write more
> American English myself than British English."

(Raw note: one word removed.)

Decided (Q6): American spelling (color, labeled, canceled, behavior); European dates and units (1 Dec 2026, metric).
Supersedes the "British spelling" observed in the repo's UI copy.

### Earlier answers (brand-voice interview, before discovery)

### Who we talk to

Developers and software engineers as individuals, not companies. Address the reader as "you", as one person talks to
another.

### Two registers, one character

| | In the product (UI, notifications, fact[bot]) | On the landing page |
| --- | --- | --- |
| Speaker | "fact" by name, or no subject. Never "I", never "we". | "fact" for the product, "we" for the people who build it. |
| Character | A precise instrument: state, cause, next action. | Vision first, candid, funny. Not corporate. |
| Humour | (open) | Yes, plenty. Jokes that are true. |

### In the product: instrument plus context

Terse, like a good CLI or a flight instrument: what the state is, why, and what to do next. People increasingly sit
further from the technical details and cannot decide without context the agents have. So every message that asks for a
decision carries:

1. **State**: what happened, plainly.
2. **Cause**: why, with enough context for someone who did not follow the run.
3. **Recommended action**: what fact suggests, and what each choice leads to.

### On the landing page

Lead with the vision, then back it up. Candid about the risks, confident about the engineering. Approved lines:

- "fact has built 100% of its code itself. Sounds scary? It's because it is!"
- "fact produces great applications because we apply state-of-the-art software engineering practices to it: steering
  architecture, improving security and controlling the amount of slop."

### Mechanics (observed in the current UI copy)

- ~~British spelling~~ (observed in the repo; superseded by Q6: American spelling, European dates and units). Dates as
  "1 Dec 2026".
- The product name is always lowercase: fact.
- UI messages are full sentences ending in a period: "Could not load the projects." "Choose how the run goes on."
- Buttons are verbs: Run now, Mark ready, Stop.
- "a person" over "user" when the text must tell a human from an agent.

#

### Q7. Closing the assumptions (multiple choice, end of session 1)

- Success messages: plain instrument ("Merged. No human needed.").
- fact[bot]'s fixed texts: the app's instrument voice.
- Mechanics: 24-hour times; "fact" lowercase even at the start of a sentence.

### Q8. Where the category name goes (end of session 1)

- The founder: "Better proof line: 'fact builds itself'. let's only use the 'software factory' term in the tagline,
  everything else jus talks about fact. This is important to record i feel."
- Decided: "software factory" appears in the tagline only ("A software factory for humans."); all other copy says
  "fact". The proof line is "fact builds itself."

---

## Synthesis

### Voice statement

fact talks like a European engineer who is very good at the job and has nothing to prove: direct, proud of the craft, a
little cocky about the engineering, honest about the risk and relaxed about the rest. On the landing page that comes out
as hot takes and dry jokes that are true. In the app it is an instrument that speaks human: what happened, why, what to
do, with the machine detail one click away. It never hustles, never swears and never softens an opinion to be liked.

### Voice spectrum

| Axis | Position |
| --- | --- |
| Formal ↔ casual | Casual, never sloppy |
| Serious ↔ funny | Landing: funny. App: serious, without taking itself seriously |
| Respectful ↔ irreverent | Irreverent toward the industry, respectful of the reader |
| Matter-of-fact ↔ enthusiastic | Matter-of-fact; excitement comes from the facts, not adjectives |
| Humble ↔ cocky | Cocky about the work, humble about the risk |

### Tone matrix

| Surface | Tone |
| --- | --- |
| Landing page | Vision first, hot takes, true jokes, "see it for yourself" CTAs, lab-result boasts, "we" and "you" |
| App: status, errors, Inbox | Instrument: state, cause in human words, recommended action; machine detail beside it; no jokes on technical context |
| App: success | Same register, short ("Merged. No human needed.") (confirmed, Q7) |
| fact[bot] fixed texts on GitHub | The app's instrument voice (confirmed, Q7); agent-written comments follow each project's prompts, not this guide |
| Docs, blog | Out of this module's scope; the blog is "for humans, how to think when you're building software factories" (module 20) |

### We always / we never

- We always say the risk out loud, then what we do about it.
- We always boast lab results: specific, true, ours.
- We always lead with the human version; the log comes second.
- We never hustle: no urgency, no FOMO, no seat upsell.
- We never use vague multipliers ("3x faster").
- We never claim "the only" or "the first": we can't verify it, and it may be false in two days (module 60, Q4).
- We never swear (the founder does; the brand does not).
- We never joke on top of technical context in the app.
- We never say "I": fact is "fact", the maintainers are "we", the reader is "you".

### Words we use

humans, you, architect, steer, guardrails, slop, fork it, see it for yourself, the frontier, calm

### Words we avoid

enterprise-ready, unlock, supercharge, 10x, seamless, revolutionize, leverage, synergy, game-changer, "just" (as
minimizer)

### Mechanics

- American spelling; European dates ("1 Dec 2026") and metric units.
- "fact" always lowercase, even at the start of a sentence; 24-hour times (confirmed, Q7).
- App messages are full sentences with a period; buttons are verbs.

### The three checks for every draft

1. Would a European engineer with nothing to prove say this out loud?
2. Is every boast a true, specific result, and every risk stated?
3. Does a human who is far from the code know what happened and what to do?

### Open questions

- Hard-coded American spelling change in the app's existing copy (colour, labelled, cancelled): a task to file.

