# Module 10 — Purpose / Why

> Status: done (session 1, 1 Dec 2026). Participant: Samuel.

---

## Raw

### Q1. What did you see that you couldn't accept, and why build it yourself?

> "the transition over the last year in 2026 has been to move from hand coding to then chat-assisted coding to then coding agents like Claude Code, harnesses, and Software Factory seems to be the next step."

> "working with harnesses is extremely difficult and painful process for the human. And there's a lot of waiting, it just burns your brain, and there's a lot of review. So we need a better system."

> "we also need more deterministic, less agentic-driven systems that combine code and agents, combine determinism with agents to enforce rules and to ensure certain processes are actually followed, not rely on agents for orchestration, rely on agents for programming or evaluating, but orchestrate, visualize, improve, benchmark, observe at scale. And this cannot be done by a single person using Claude Code."

> "I'm clearly not the only one that's building this. It is a trend. And so I built it to see if I could. I built it because I tried competing software like warp.dev, and I didn't like their user experience."

> "I think that this is something that can be built and that should be built in many cases. But I also want to offer it as a service."

> "the goal is to be open source, and we're very proud of that. We're going to be developing in public. You're going to be able to see the fact working on itself publicly."

> "It is also an experiment to be at the frontier and do crazy things that might blow up my machine, my bank account, and ultimately unravel my entire life."

> "There probably are serious security concerns, among other things, but we're welcoming everyone, and we think that doing it open source will encourage people to find and report vulnerabilities rather than exploit them. And ultimately, this benefits everybody doing software factories."

> "a lot of people are doing internal projects. So I think the model I'm following is more like Supabase, where I'm going open source, Apache licenses, and I will have a hosted version. And the business model of that is to have a thin margin to sell you at cost. You bring your own key, but if you don't want to self-host, we can resell, obviously, LLM and compute. So really our business model is to support people who are using our factory self-hosted and to provide a convenience where we can."

> "this is for just my own projects and all the projects of my friends, because right now in the AI age, everybody's asking me to do things and they want me on their project and I can't do them all. So I needed a system to be able to parallelize all of that. And now I have it. And the limit is only my bank account and time, I suppose."

### Q2. (ladder) Why does parallelising yourself matter?

> "I've realized that I'm not going to write code by hand anymore. That age has passed. However, I'm a great architect, I'm a great software engineer, I'm probably a pretty good product designer, I'm great at understanding business specs and making technical decisions all at the same time."

> "I could theoretically be shepherding all these projects, but I can't be doing the work. And that factory solves that for me and allows me to take a lot more work and probably derive a lot more income, right?"

> "my bottleneck in time is going to be speccing it, monitoring it, but I can unify a lot of these workflows across multiple projects, and then I can easily scale my operation basically."

> "I didn't feel like the existing solutions were the UX I was looking for. And I also thought it to be a really interesting project. I've always been into low-level stuff like compilers, which are hosting themselves, and now my factory is hosting itself, and it's pretty crazy."

### Q3. (5 Whys) Is every good engineer where you are? What happens to those without a factory?

> "I definitely think that people are going to move over to things like software factories over 2027. I want to be early with that."

> "If I can position myself as a really interesting and popular open source alternative, this can be extremely beneficial for me and also show me as more than a game developer, which is my background."

> "I believe a lot of good engineers already thinking about that. I think a lot of people are using skill-based approaches, which allow parallelization to some degree, but I think that the combination of determinism, orchestration, and agents is really where the key happens."

> "the other thing is observability, benchmarking to optimize both the time and the cost and the throughput, and then also measuring how much something is blocked by waiting for human action. And so none of that can really be done by skills alone. You need a lot of UI, a lot of dashboards."

> "I also want to provide that for someone if they want to use my system. Good for them."

Interviewer note: the "what happens to them" half was not answered; the answer went to timing and positioning. Founder-tension material ("more than a game developer") parked for module 70.

### Q4. (projective: obituary) If fact shut down in five years, what would its users miss?

> "Yes, engineers should steer, engineers should engineer. They should think about patterns, they should think about packages, they should think about large-scale architectural decisions, they should care about guardrails, they should care about integrating with the correct technologies and making the right technology choices in the stack. But they won't be able to be in the nitty-gritty details anymore. Essentially, developers should become architects. My superpower is that I'm already a great architect and CTO."

> "Fact will not shut down in 5 years because it's an open source project and it probably will still function. And you will be able to fix it with an agent. So I'm not sure what's the end of life for a project like this, apart from everybody moving on to something better."

> "I want them to miss its no bullshit approach and cozy interface that makes it relaxing and reliable and enjoyable again to be a builder and an architect. I want them through this to find the joy of building things again."

### Q5. (contradiction) Cozy and calm vs "Sounds scary? It's because it is!": who carries the risk?

> "the sound scary thing is no bullshit. It is scary. I don't know what the code is inside this, and there's probably a ton of security issues, and the fact that it's open source and that it's reading external input like GitHub comments, and that anybody can just analyze the code for vulnerabilities and then attack my hosted instance, which then runs runners on my machines and possibly on your machines."

> "It is really scary, but it's also no bullshit to go and say, hey, is it scary? Yeah, it is. And so what do we do about that, right? I think everybody should be scared."

> "The agentic systems are taking over the world, and we're giving them keys to everything, and they're extremely sensitive to any kind of attack. So we're probably going to have years and years and years of breaches and attacks everywhere, kind of in the early days of SQL injection, except this is way worse, and there is no deterministic way to protect yourself. So we should be scared."

> "we can stay calm in a chaotic world, but we're not shying away from the problems. And so we're also explaining, okay, fine, so it's scary. So this is what we're doing to try and control the code that it's building and try and make sure that it's not biting us."

> "Sounds scary, it's because it is. and I want it on the landing page, actually. That's kind of a nice hook, and it also shows you the little brand voice. We're a little bit provocative, and we're direct, and a little bit cocky."

> "everybody using this is taking lots of risks. In fact, I want a sort of waiver when you log into fact that says, and almost verbatim, I understand that this is experimental, that this can create irreparable damages, and that sofact.dev or the maintainers of the fact project cannot be held liable for any damages resulting from the use of this, because I'm a single person and I definitely can't insure anything."

> "It might blow up. It probably will. but probably so will many other software factories. So again, we're not pretending that this can't happen."

Interviewer notes: resolves the contradiction (calm is how fact behaves, not a promise of safety; the risk is shared and stated). Personality material for module 40: "provocative, direct, a little bit cocky". Product requirement surfaced: an experimental-use waiver at sign-in (not yet a task).

### Q6. Which Why would you say at 2 a.m.? (plus the visual contrast)

> "The calm is sort of a contrasting design, even though we know about this, it is a super technological product, but the UI has been designed with hand-drawn elements. The logo is hand-drawn. The colors are very muted, and the palette looks more like a coffee shop or a yoga studio than a tech app. And this is on purpose because we want to stay calm, but we also want to do crazy stuff and very advanced things. And I think that contradiction really embodies what the brand is supposed to be."

> "We can also use meme-ish languages like keep calm and steer your agents. something better than that, but you see my point."

> "I would probably say 2, which is the belief. But the copy on the landing page can also talk about 3. And I might sometimes talk about 3 at 2 AM in a party. But if you ask me what is this and why, then probably the belief leads yes."


### Q7. (reopened in session 1) The deeper belief

> "I think maybe the belief is deeper. The belief is that architecture was undervalued before and that it should have been a really important thing before. That's how we prevent accumulating technical debt. Today, a good architect with a factory can actually do much better than a team of people that didn't have a good architect and just a bunch of developers."

> "I'm not a developer, I'm an architect. I'm a software engineer. I'm a INSA de Toulouse diplôme d'ingénieur engineer. And I'm not a developer. And so, yes, developers will die because developers do not bring anything to the table anymore. But a great architect needs to be able to focus on architecture."

> "the architect doesn't need a factory. The architect needs to elevate themselves above language and syntax concerns and focus purely on architecture. And I want to give them the best tool to do that."

> "recapturing the joy of building is also important. It's very important. Many people are leaving the industry right now, so me included. I think this is probably my last stand. And if in a few years the job isn't what I want it to be, then yeah, I might look for something else."

> "The landing page will regenerate itself, for example, on a weekly basis or whenever there is a major release to showcase new features. And so, yep, we sort of go for the full nihilistic, abandon yourself fully to the AI type of thing, because that's what moving on to spec-driven development and this kind of factory really means. You need to let go and accept that the agents will do some work and it won't be perfect work. And your goal is to put the guardrails in place so it doesn't spill out of the frame that you want it to be in. But you can no longer be a minute craftsman, which I also was. I was a great architect and a minute craftsman."

### Core belief (why does this exist?)

**We believe developers are becoming architects, and architects need a factory they can see into, measure and trust.** (Founder's pick, Q6: candidate 2 leads; candidate 3, the joy of building, is the landing page's emotional register.)

**Refined (Q7):** architecture was always undervalued, and it is how technical debt is prevented. Now one good architect with a factory beats a team of developers without one. The architect does not need a factory for its own sake: they need to rise above language and syntax and work purely on architecture, and fact is the best tool for that. Letting go is part of it: agents do imperfect work, and the architect's job is the guardrails that keep it inside the frame.

### The behavioural How (values in action, not poster slogans)

- Determinism orchestrates, agents program and evaluate (Q1).
- Open source (Apache), developed in public, fact visibly working on itself (Q1).
- Measure everything: time, cost, throughput, and how long work waits on a person (Q3).
- Say the risk out loud, then show what is done about it (Q5).
- Hosted at cost with a thin margin; bring your own key; self-hosting is first-class (Q1).

### What the brand refuses to be or do

- Agents as orchestrators (Q1).
- A painful, brain-burning, wait-and-review experience for the human (Q1).
- Pretending it is safe, or hiding the risks (Q5).
- Skills-only parallelisation as the end state (Q3).
- (implied) Closed, internal-only factories; Warp's user experience (Q1).

### Founder quotes strong enough to become internal anchors

- "Engineers should steer, engineers should engineer."
- "Developers should become architects."
- "Find the joy of building things again."
- "Sounds scary? It's because it is."
- "We can stay calm in a chaotic world, but we're not shying away from the problems."
- "It might blow up. It probably will."
- "Architecture was undervalued."
- "A good architect with a factory can do much better than a team of developers without one."
- "I'm not a developer, I'm an architect."
- "You need to let go … put the guardrails in place so it doesn't spill out of the frame."
- "Probably my last stand."
- "Keep calm and steer your agents." (placeholder spirit, not final)
- "No bullshit approach and cozy interface … relaxing and reliable and enjoyable again."

- "Combine determinism with agents … not rely on agents for orchestration."
- "The limit is only my bank account and time."
- "I could be shepherding all these projects, but I can't be doing the work."
- "Compilers host themselves, and now my factory is hosting itself."

---

## Synthesis

> Closed at saturation, session 1 (1 Dec 2026). The founder picked candidate 2 as the Why; 3 is for the landing page's emotional moments.

### Candidate Why formulations

1. **Plain:** Engineers should engineer. Agents took the typing; fact takes the babysitting, so you can steer: architecture, guardrails, choices.
2. **Belief:** We believe developers are becoming architects, and architects need a factory they can see into, measure and trust, not another chat window.
3. **Emotional:** fact exists to bring back the joy of building: calm, honest and in control, in a world where agents hold the keys to everything.

### Open questions / threads to pursue in later modules

- Who exactly is "you": solo senior engineers and CTOs like Samuel, or any developer? (module 30)
- What the alternative to fact is in the reader's head: skills-only setups, Warp, internal factories (module 20).
- "Provocative, direct, a little bit cocky" against "cozy, relaxing, reliable": both hold; map them to surfaces (modules 40 and 50).
- Samuel as "more than a game developer": the founder brand vs fact (module 70).

### How does this Why constrain or enable positioning? (bridge to Module 20)

- Determinism orchestrates, agents work: a clear wedge against skills-only and agent-orchestrated tools.
- Open source, in public, at cost: positions against closed hosted factories (Warp) and makes the scary parts auditable.
- The core contrast: an advanced, risky, frontier product in a calm, hand-drawn, muted ("coffee shop or yoga studio") skin. Calm in a chaotic world. Meme-ish lines in the spirit of "keep calm and steer your agents" fit.
- The landing page will be written by fact's own agents (`tasks/backlog.md`, Web presence), so the voice guide must be usable as agent instructions.
- Honesty about risk is part of the product, not a disclaimer buried in the terms.
