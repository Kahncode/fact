## Documentation rules

Where each fact goes. These are the defaults: a repository whose `AGENTS.md` or existing docs use another layout (a
`docs/ARCHITECTURE.md`, a decisions log) keeps it. Write where its docs already are, and never migrate them on your own.

```
AGENTS.md           rules and commands for agents, links to docs/README.md
README.md           for people: what it is, setup, use
docs/
├── README.md       the index: what is where, read first
├── spec/           what it should be
│   ├── README.md     index of areas
│   ├── <area>.md     behaviour, and why it was chosen
│   ├── glossary.md   terms
│   ├── backlog.md    what is not planned yet
│   └── mockups/      <name>/index.html, throwaway, deleted once built
├── as-built/       what the code does today
│   ├── README.md     system overview and component map
│   └── <part>.md     how it works, and why it was built that way
├── adr/            YYYY-MM-DD-slug.md, decisions that are hard to reverse
├── brand/          identity and voice, when the project has a brand
├── design/         UI rules and components, when it has a UI
├── guides/         how to work on it and run it: testing, deploying, naming
└── research/       <topic>.md, dated findings
```

Create a folder only when there is something to put in it.

- **spec/** is the target, including what is not built yet. It never records progress.
- **Mockups** follow the project's own rule. Without one, a mockup is throwaway, in `spec/mockups/`, deleted once
  built. A master mockup, drawing every screen in every state and kept in step by each UI change, is kept: it lives
  beside the UI code, out of `docs/`, once a test or a build reads it.
- **as-built/** is derived from the code and states only what is there.
- **guides/** is for procedures and project rules too long for `AGENTS.md`.
- **AGENTS.md** holds rules and commands an agent needs in most sessions: no design reasons, decisions, history or
  progress.
- **README.md** is for a person: short, plain, linking to `docs/` instead of repeating it.
- **research/** findings carry their date and sources, and are not kept current.
- **Plans and task lists** belong in the issue tracker, not in docs.

### Reasons and decisions

A reason sits beside what it explains: in the spec page when a person chose it or it changes what the product should
do, in the as-built page, under "Why it's built this way", when it is about how the code was built. Record only what a
future developer would ask about. When the design changes, rewrite the reason; git keeps the old one.

Write an ADR only when all three are true; otherwise the reason beside what it explains is enough:

1. **Hard to reverse**: changing your mind later costs meaningful work.
2. **Surprising without context**: a reader of the code would wonder why it was done this way.
3. **A real trade-off**: there were genuine alternatives, and one was picked for specific reasons.

An ADR is `docs/adr/YYYY-MM-DD-slug.md`, the day the decision was made and a short kebab-case title (a repository that
numbers its ADRs keeps its scheme): a title and one to three sentences with
the context, the decision and why; add considered options or consequences only when they earn their place. Link it in
one line from the page it explains. Read the existing ones first. Never rewrite an ADR, nor edit one to match the code:
a new one supersedes it, the old one's status set to `superseded by <file name>`, and only a person reopens a decision.

### Writing

One owner per fact, linked from elsewhere. State what is, in the present tense, with no filler. Every doc is reachable
from `AGENTS.md` through an index.

A Markdown file has lines of at most 120 characters and at most 36,000 characters in all (300 full lines). Git merges
by line, so two changes to one long line always conflict.

- Break a longer line at a space, a list item's next lines indented under its text. Leave the lines you did not change
  as they are: never rewrap a whole paragraph or file for a small edit.
- A line that cannot break is exempt: a table row (600 characters at most), a code block, front matter, a single link
  or word. A table row that needs more is a list.
- A list many tasks add to has one entry per line, each in its place, never several joined in one paragraph.
- A file near its size: cut first, then split at a topic boundary.
- Before you commit, find the lines you added that are too long and break them:
  `git diff -U0 origin/<default branch> -- '*.md' | grep -nE '^\+.{121,}'`.

Wrap files only. In the text of an issue, a pull request or a comment GitHub shows each line break, so a paragraph
there stays on one line.
