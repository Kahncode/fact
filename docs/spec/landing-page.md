# The landing page

What `sofact.dev/` says, section by section, and the rules its claims follow. Where the site lives and how it looks are
in [The site](site.md).

The page is about the vision, not the features. fact is not "something that writes code": it is how a team's whole
development process runs, with a human steering. Features get a page of their own.

Each section's purpose and call to action are below. Its copy lives in the site's content files and follows [the brand
voice](../brand/voice.md).

The page has no top navigation, and its hero has no margin note.

## Honesty rules

- Every claim is true now, or says what is missing.
- A feature not built yet is shown with a "soon" stamp, as the Slack and Linear cards and the all-inclusive offer are.
- A figure is read from its source by a script, never typed. One the script cannot read is left out, never shown as 0.
- "Software factory" is said once, in the tagline.

## Sections

### 0. Hero

The logomark large, the "fact" wordmark and "A software factory for humans."

The promise to the engineer: you specify, architect, steer and decide. "Be the creative engineer you always wanted to
be."

Two "Needs you" cards, an agent's question and a change waiting for review, never a red CI. They sit toward the right
edge, against a wall of runs scrolling in step. The hero is wider than the other sections.

Under the buttons, one line beside a "Private beta" stamp: "Hosted fact is in private beta. Join our community to hear
more." It has no link of its own, as **Keep me posted** is right above it.

A shared link says the same: the headline, the lede word for word, and a picture of both with the logomark.

Calls to action: **See it for yourself** (the project fact on the hosted factory, [public](access.md#public-projects)
and read only) and **Keep me posted** (the last section).

### 1. fact does the work. You make the calls.

fact is built to do a lot and signal only what truly needs you, so the day goes to engineering. How much it gets
through: "the sky is the limit", said plainly, with no ceiling named.

It is shown as the desk illustration with a day's timeline over its lower margin: fact's work against what asked for
you. The margin note says the rest of the day is engineering, never that you stop working.

It is right under the hero because it is the point of the page.

### 2. What it does

fact automates the whole development process: plan, implement, checks, review, ship, learn, over many projects and
repositories.

The process is yours to change: the stages, where a human is asked, the model per step.

It is shown with the run graph's own widgets, captioned in handwriting "What will your loop look like?", with the
factory illustration behind the heading's right side.

### 3. Bring your own key and machines

Full control. Bring your own model key or subscription and your own compute, laptop or servers: the jobs run on your
machines and fact never sees your secrets.

You pay what fact costs plus a tip. An all-inclusive offer at a fair price comes later, stamped "soon".

It is a major design point, so it comes right after what fact does. The `keys` illustration is on its right.

### 4. Integrations

Plug it in: work comes from issues, error reports, incident alerts, user feedback and Slack, through to a merged pull
request. fact builds the common integrations, and the API is there for your own.

It is shown as a flow that reads left to right at every width, phone included: the sources, the task one of them became,
the pull request that fixes it, with arrows between them. The sample is an incident reported at night and its fix
waiting in the morning.

Each source card is stamped: GitHub Issues "today"; Slack and Linear "soon"; errors, incidents and user feedback
"yours".

### 5. Config as code

The factory is code: workflows, prompts, checks, schedules and experiments are files in your repository, reviewed and
versioned. A merged change runs within the minute.

It is shown as a real workflow, its code beside its graph, where each check is its own stage. A phone leaves the graph
out.

### 6. A process that improves itself

Every run is measured: every step, token and dollar. You experiment on your own workflows and benchmark them on your
real work, and agents analyse and suggest improvements.

It never says "wall time", and it is not about the learn step, which section 2 shows.

It is shown as the workflow dashboard's chart, on sample data: a cost per run's daily median over its half-of-the-runs
band, falling with each version mark. It has no illustration.

### 7. Sounds scary? It's because it is.

The risk is said first: agents are taking over the world, fact runs them by the dozen through more tasks than you could
read, and the question is how you stay in control of them.

It is not about prompt injection.

### 8. Fighting AI slop

Harness the harnesses. Unchecked agents leave code nobody can maintain. Architecture and maintainability are where
models are weak and the engineer matters, and fact gives the tools to watch, control and steer.

Four cards:

- the same process every time;
- no vendor lock-in: any harness, several, against each other;
- seeing where quality goes: scorers and benchmarks;
- you set the bar: review gates, quality control, checks.

### 9. fact builds itself

The proof: fact is built with fact, in public.

Its figures are the days since the first commit and the commits on `main`, right when the page opens. The days come from
the date. The commits come from GitHub, read by the visitor's browser; the figure of the build stands in when GitHub has
no answer.

The browser asks GitHub itself because GitHub limits anonymous reads per address: a Worker shares its address with other
sites, so its reads are refused. The privacy page says that GitHub sees the visitor's address.

The calls to action come before the figures, with the self-building arm illustration alone beside them and no UI
re-render.

Calls to action: **See it for yourself** and **Read the code**.

### 10. Not happy? Fork it.

fact is open source, free to host, modify and adapt to your own workflows. "If you find it useful, it makes us happy."
The copy does not name the licence.

There is no self-hosting guide and no "Self-host it".

Calls to action: **Fork it on GitHub**, primary, and a quiet **Sponsor** to [`/sponsor`](site.md#sponsor), hidden until
a donation link is set.

### 11. Get in touch.

The community and the list: release notes, blog posts, and news of the hosted factory. The factory is in private beta,
where a person lets people in by hand, and the list is how to hear about it.

One line invites questions, suggestions and criticism.

One card, "Keep me posted", has two parts: by email (**Keep me posted**) and on Discord, with a line on what it is for,
then **Join the Discord**.

### Footer

"Built by Kahncode", and the links GitHub, Sponsor, Discord, Docs and Privacy. Each shows only once its link is set.

## Still open

The final copy, section by section, checked with a person against the three checks of [the brand
voice](../brand/voice.md).

1. **What it does**: how to name the lifecycle without saying "software factory"; how big a claim is true now (several
   repositories, many projects), and which stages are real.
2. **Config as code** and **A process that improves itself**: how far the experiments claim goes before the public
   instance can show a real before and after.
3. **Integrations**: which sources to name, and how to say "not yet" without apology. The claim that fact checks a fix
   held must match what exists.
4. **Scary** and **Fighting AI slop**: each claim about sandboxes, tracker tokens and checks, checked against
   [Security](security.md).
5. **Cost and token figures** in the proof section wait for the public instance.
