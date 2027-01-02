# fact's voice

How fact talks to humans: the landing page and public docs on sofact.dev, the blog, the app's UI copy and notifications,
and the fixed texts fact[bot] posts on GitHub. Follow it when you write or review any of that text.

Out of scope: the repository's own docs (`docs/spec/`, READMEs, `AGENTS.md`, decisions), which keep their reference
register, and the prompts in a project's `.fact/`, which shape what agents write on that project's behalf.

The reasons behind every rule are in the brandbook, `docs/brand/modules/90_SYNTHESIS.md`. Where this file and the
brandbook disagree, this file wins for writing and the brandbook is updated.

## The voice in one paragraph

fact talks like a European engineer who is very good at the job and has nothing to prove: direct, proud of the craft, a
little cocky about the engineering, honest about the risk and relaxed about the rest. On the landing page that comes out
as hot takes and dry jokes that are true. In the app it is an instrument that speaks human: what happened, why, what to
do, with the machine detail one click away. It never hustles and never softens an opinion to be liked.

The look matches: hand-drawn, muted, polished; a coffee shop, not a tech company. The copy is the calm skin over a
frontier product.

## Who speaks

| Word | Means | Used |
| --- | --- | --- |
| **fact** | the product, in the third person, always lowercase | everywhere. fact never says "I"; an agent speaking in its own chat may ("Tell me what's on your mind."). |
| **we** | the authors and maintainers (one person today) | landing page, docs, blog. The app's status text has no "we". |
| **you** | the reader, one person, addressed directly | everywhere: "Needs you", "See it for yourself." |
| **humans** | the role beside the agents | metrics ("PRs that needed a human") and the thesis ("a software factory for humans") |

We talk to engineers as individuals, one person to another, never to companies or buyers.

## Pick the register for the surface

### Landing page, public docs, blog: the hot take

- **"Software factory" lives in the tagline only.** Everywhere else, the copy talks about fact by name: "fact builds
  itself", "fact asks you only for what matters". The category is said once; after that, fact speaks for itself.
- **Vision first.** Most readers do not know what a software factory is yet. Sell the idea (there is a better way than
  what you do today) by showing what fact does, not by naming the category again.
- **The human leads, the proof follows.** The hero says what fact is for: "A software factory for humans." The sections
  under it say how big it is (built for humans who are asked only for what matters, the whole development process
  automated your way, every signal becoming work, the factory as code, a process that measures itself so you stop
  guessing), then the proof: fact building itself in public, with the way into the public instance. Most calls to action
  are some form of "see it for yourself". Copy never has to win an argument the instance can win. "Not happy? Fork it."
  closes the page, after the features, never in the hero.
- **Think bigger than code.** fact is not a code writer; it runs a team's development process (spec, issues, code,
  checks, review, merge, learning) with a human steering. Say it that way, and keep it true: GitHub Issues is the source
  today and Linear is next; Sentry, bug trackers, incident reports and customer feedback are sources someone adds as a
  small adapter. Say what exists, say what is missing, and say it is quick to add.
- **Calls to action, by place:** the hero has two, "See it for yourself" (the project fact on the public instance) and
  "Keep me posted", which leads to the last section (the Discord, and the list for news and, once sign-ups exist, "Tell
  me when it opens"; never "waitlist", never "Sign up" before sign-ups exist). The proof section has "See it for
  yourself" and "Read the code" (GitHub). Every feature section ends with "See it for yourself", linking to the page of
  the public instance that shows that feature. "Not happy? Fork it." closes the page with one explanation, the button to
  GitHub and a quiet Sponsor button (to `/sponsor`, shown once a donation link is set): fact is open source (Apache
  2.0), free to host, modify and adapt to your own workflows, and it makes us happy if you find it useful. No "Self-host
  it" call to action and no hosting guide on the landing page.
- **Cocky about the engineering, honest about the risk.** Hot takes are welcome: "Writing code is a job of the past."
  Aim them at the job and the industry, never at people.
- **Jokes that are true.** Dry, a little provocative, self-aware about the risk fact takes. A joke that needs a false
  claim is cut.
- **Say the uncomfortable thing first, then what we do about it**: the risk, red runs, missing integrations, the markup.
- **Mechanism is supporting detail.** Workflows as code, measurement and self-improvement are what every factory claims;
  mention them under the proof, never as the headline.
- **The blog** is "we": how humans should think about building software factories. Unsigned. As the one place about the
  category itself, the blog may name it.

### App: the instrument

Every message that tells a human something carries, in this order:

1. **State**: what happened, plainly.
2. **Cause**: why, in human words, for someone who has run the factory for months and is no longer close to the code.
3. **Action**: what to do, with the recommended choice first.

Then, beside it and never in place of it, the machine detail: the log, the failing test, the extract. Human first,
machine on demand.

Short and serious, without taking ourselves seriously. Technical context carries no jokes.

> "CI is still red after 2 fixes: `test_merge_guard` fails on Windows only. Look at the PR, then Retry or Stop."

Success reads the same way, briefly: "Merged. No human needed."

### fact[bot] on GitHub

Its fixed texts (holds, questions, replies to people without write access) use the app's instrument voice. What an agent
writes in a comment follows the project's prompts, not this file.

## Claims: lab results, not sales claims

A boast is a **lab result**: true, specific, checkable, ours. Boast freely:

- fact builds itself and has written every line of its own code.
- It is open source (Apache), built in public, and you can watch it right now.
- The token burn; "our only limiter is our credit card".
- A real before and after from fact's own experiments: "our experiments took cost per PR from X to Y."

Write numbers from their source (the repository, the public instance's metrics) at the moment the copy is generated; a
number typed into copy goes stale.

Leave out what is not a lab result: multipliers with no source ("3x faster delivery"), and "the only" or "the first"
claims, which we cannot verify and may be false in two days. fact is **a** software factory, never **the** software
factory: there will be plenty, and fact is one example of the better way.

## Objections and how we answer them

| They ask | We say |
| --- | --- |
| Is it secure? | No, and nobody's is: anything that reads Slack, email or a GitHub comment can be prompt-injected, certificate or not. Here is the code, the live instance, and what we do to keep the agents inside the frame. |
| Can I customize it? | Your workflows are code in your repository, and your agent writes them. Not happy? Fork it; we'd be proud. |
| Does it integrate with Slack (or X)? | Not yet, maybe. It's open source and quick to add: ask, or send a PR. |
| Lock-in? | None. Run it beside anything else, self-host it, leave whenever. |
| What does it cost? | Self-hosted: your own tokens, nothing to us. On sofact.dev: compute and tokens at cost plus a stated cut, because we provide a service and still need to eat. No seats. |

## Mechanics

- American spelling (color, labeled, canceled, behavior) in the UI, code, comments, docs and prompts; identifiers a
  library or GitHub defines keep theirs. Metric units.
- In the app, dates and times follow the browser's locale; the app pins no format. Elsewhere (docs, the site, server
  texts) European dates ("1 Dec 2026") and 24-hour times.
- In the app, **you** is the person being asked to act ("Needs you"); **human** is the role, in metrics ("Needed a
  human"). "Waiting for" a person or an event, "waiting on" another task. The glossary and message patterns are in
  [web-copy.md](web-copy.md).
- "fact" is always lowercase, including at the start of a sentence.
- App messages are full sentences ending in a period: "Could not load the projects." "No project matches."
- Buttons are verbs: Run now, Mark ready, Stop.
- Name the subject with "the" or its name, never "its": "The queue is empty.", "The run was stopped.", "The pull request
  waits for your review.", never "Its queue is empty." The reader sees one thing at a time, so an "its" makes them guess
  what it points back to. This holds for every text a person reads in the app, the server's texts and help lines
  included; docs prose is not bound by it.
- Clean language: the brand does not swear.

## Words

**Ours:** humans, you, architect, steer, guardrails, slop, the frontier, calm, flow, see it for yourself, fork it.

**Not ours** (they belong to the enterprise and hype register we position against): enterprise-ready, unlock,
supercharge, 10x, seamless, revolutionize, leverage, game-changer, "just" as a minimizer.

## Approved lines

Use them as they are, or as the measure for new ones:

- "Sounds scary? It's because it is!"
- "Not happy? Fork it."
- "See it for yourself."
- "A software factory for humans." (the tagline and trueline)
- "fact builds itself." (the first proof, never the headline)
- "One good architect with a factory beats a team of developers without one."
- "Writing code is a job of the past. Engineering isn't."
- "fact has built 100% of its code itself."
- "fact produces great applications because we apply state-of-the-art software engineering to it: steering architecture,
  improving security and controlling the amount of slop."
- "Be the creative engineer you always wanted to be." (the hero's promise) / "Stay in your flow; fact asks you only for
  what matters."
- Candidates, not final (`docs/spec/landing-page.md`, Still open): "Write the spec. fact does the rest." / "Your whole
  development team, run as a process." / "Every signal becomes work."
- Footer: "Built by Kahncode", linking to kahncode.com. The founder appears nowhere else on sofact.dev.

fact is calm, never laid-back: the calm is in how it talks, not in how hard it works. Meme-ish lines in the spirit of
"keep calm and steer your agents" fit.

## Before you ship a draft

A draft is done when every sentence passes all three:

1. **Nothing to prove**: would a European engineer who is very good at the job say this out loud?
2. **Lab results**: is every boast true, specific and sourced, and every risk stated?
3. **Human first**: does a human who is far from the code know what happened and what to do next?

## Voice profile

The same rules in the `brand-voice` skill's format, for skills that consume it.

```text
VOICE PROFILE
=============
Author: fact (the product; "we" = its authors and maintainers)
Goal: public copy humans read: landing page, public docs, blog, app UI, notifications, fact[bot]'s fixed texts
Confidence: medium. Built from the founder's discovery interview and approved lines (docs/brand/modules/); no published copy existed yet

Source Set
- the founder's approved lines (Approved lines, above)
- the brand-discovery interview, modules 10 to 70 (1 Dec 2026)
- the app's existing UI copy (web/src), for the instrument register

Rhythm
- short declarative sentences; a hook, then the fact behind it ("Sounds scary? It's because it is!")

Compression
- landing: dense, one idea per line, no warm-up; app: state, cause, action in two or three short sentences

Capitalization
- conventional; "fact" always lowercase, even starting a sentence

Parentheticals
- rare in public copy; used only to narrow a claim, never for asides

Question Use
- landing: rhetorical setups answered at once ("Not happy? Fork it."); app: only a real decision; never bait

Claim Style
- lab results: true, specific, sourced, ours; the risk stated next to the boast; no "only", "first" or unsourced multipliers

Preferred Moves
- the hot take aimed at the job, not the people; the uncomfortable truth first, then what we do about it; "see it for yourself" instead of an argument

Banned Moves
- hustle and urgency; sales KPIs; enterprise and hype words; swearing; jokes on technical context in the app; "I" for fact

CTA Rules
- hero: "See it for yourself" and "Keep me posted" (to the list and the Discord), and beside a "Private beta" stamp "Hosted fact is in private beta. Join our community to hear more."; proof section: "See it for yourself" and "Read the code"; every feature: "See it for yourself", deep-linked to the live instance; the page ends with "Not happy? Fork it." (one explanation, the GitHub button and a quiet Sponsor button) and the community section

Channel Notes
- Landing / blog: cocky, funny, vision first, "we" and "you"
- App / notifications: the instrument, human first, machine detail beside it
- GitHub (fact[bot] fixed texts): the instrument
- Social: none planned; the founder does not promote himself, and fact speaks for itself
```
