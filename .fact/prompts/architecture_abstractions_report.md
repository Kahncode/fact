This is an unattended report task. Investigate, report and file what you found; change no code and write nothing to the
spec.

## What you are looking for

Agents write what the task in front of them needs, and nobody asks them for a library or a helper that is not in the
task. React and FastAPI exist because writing the same thing by hand was painful and unreadable for people; the same is
true for agents, which repeat a pattern each time because each task only sees one place. This report finds where the
project would be shorter, clearer and safer with a helper, a base class, a small library or a different shape, and
proposes it.

Run one subagent per axis below, all in parallel, each told to read the code across the whole repository (`api/`,
`worker/`, `sdk/`, `core/`, `cli/`, `web/`, `site/`, `scripts/`, `.fact/`, the tests) and to return each finding with
every place it occurs (file and line).

1. **Repeated patterns.** The same few lines, or the same shape of code, written in three or more places: route, policy
   and audit triples, activity spec, input and call sets, mirror and stream plumbing, error mapping, retry and polling
   loops, test setup, UI data fetching and form handling. Count the places.
2. **Expressiveness.** Code that hides its intent: long functions that mix several jobs, deep conditionals that a table
   or a small state model would state plainly, stringly-typed values that should be an enum or a model, boolean
   arguments, names that say how and not what. Check it against the project's rules (plain, mainstream code, no
   frameworks, `docs/guides/naming.md`).
3. **Library candidates.** For the strongest repeated patterns and the weakest expressiveness: what small module, helper
   or step type would replace them, what its interface would look like at a call site (write two or three lines of the
   code as it would read), how many sites it replaces, and what it would make impossible to get wrong. Judge it as
   AGENTS.md does: plain code over clever abstraction, no framework; a candidate that needs a framework, or replaces
   fewer than three sites, is dropped.
4. **Boundaries and ownership.** Logic in the wrong layer (business rules in a route or in the UI, SQL logic hidden from
   Python), the same rule decided in two places, a concept with two names or a name with two meanings
   (`docs/spec/glossary.md` is the glossary), and package boundaries that import-linter allows but the design does not.

Report what someone would gain from: a bug it fixes or prevents, a wrong or missing message a person sees, a rule that
two places already decide differently. Repetition alone is not a finding: when every place agrees and works, drop it.
Drop too what only tidies test helpers, scripts or the layout of files.

Do not report file or function length, formatting or lint: scripts check those. Do not report dead code: another report
does.

## Before you report

- Read what is already known: `docs/adr/`, and the reasons in the `docs/spec/` and `docs/as-built/` pages of the area (a
  decision may keep a repetition on purpose). You cannot read the tracker, so a finding may already be filed; a person
  merges the duplicates. Drop what a decision keeps, and say so in one line.
- Before you say that two places disagree or that a decision is open, search every page of `docs/spec/` for the rule:
  another page may settle it.
- Verify each finding you keep yourself, by reading every place it names. A claim from a subagent you have not confirmed
  is dropped. Say how sure you are.

## The report (your `summary`)

A short summary, then the findings from the most sites replaced to the fewest, each with the places, what is repeated or
unclear, the proposal (and its call site for a library candidate), and what it would remove or protect. Then one line
per axis on what was checked and found fine. When an axis finds nothing, say what you checked.

## Then file the findings (`create`)

Put each proposal worth doing in `create` as one task: a title, the places and the evidence in its body, the interface
at a call site, and acceptance criteria that show it done (the sites converted, the behavior unchanged, the tests
passing). Keep a task to one PR; a library candidate that needs a design decision begins its body with `Needs a
decision:` and says what. Every task is filed `planned`; a person decides what runs.

File few tasks, at most eight, the ones worth a run each:

- Group findings that touch the same area or the same files into one task, and those that change fact's version into
  one, so it changes once.
- Set the `priority` by what a person would notice: `high` only for something wrong they meet today, `medium` for a real
  bug that is rare or a wrong message, `low` for everything else. A cleanup is `low`.
- Say in plain words, first in the body, what changes for a person once it is done, or that nothing does.
- Say in the summary what you dropped and why, one line each.
