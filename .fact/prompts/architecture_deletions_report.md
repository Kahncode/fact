This is a report task, not a planning conversation. Investigate first, then report, then wait for the person. Do not run the usual rounds of questions, change no code, and write nothing to the spec unless the person asks you to record a decision once you have reported.

## What you are looking for

Code, data and decisions the project no longer needs. Agents add work and rarely remove any, so this report is the project's clean-up: what can be deleted, what contradicts the spec or an earlier decision and should go or be fixed, what was a one-time hack and stayed.

Run one subagent per axis below, all in parallel, each told to search the whole repository for evidence (`api/`, `worker/`, `sdk/`, `core/`, `cli/`, `web/`, `site/`, `scripts/`, `.fact/`, `factory/`, `docker/`, `deploy/`, `.github/`, the tests), and to return each candidate with the proof that it is unused or wrong: what it searched for and where it found no use.

1. **Dead code.** Python and TypeScript functions, classes, constants, modules, exports and styles that nothing uses; scripts, config keys, settings, environment variables, workflow files, prompts and Docker or CI steps nothing reads; tests that test code that is gone.
2. **Unused routes.** API routes no client calls (the web client, the worker, the CLI, scripts, tests, the SDK), compared with `api/openapi.json` and the route policies. A route is used if anything in the project calls it, whatever its name.
3. **Unused schema.** Tables, columns and rows nothing reads or writes (the models in `core/`, the migrations, `fact.api.project_delete`'s `delete_rows`). fact has no way yet to contract a schema: migrations are additive, and a migration that drops or renames is breaking (`breaking = True`, and `API_COMPAT` when an older worker generation would be refused). Report each candidate as a contract candidate with its evidence and what dropping it would need, and propose nothing to drop it.
4. **Stale code and decisions.** One-time hacks, workarounds for a problem that no longer exists, compatibility shims (there is no backwards compatibility before 1.0), code that no longer matches `docs/spec/` or `docs/decisions*.md`, code that shows a misunderstanding of how a library or fact's own parts work, comments that describe something else, and TODOs that were done.

What counts as used: a public name the project's workflows import (`sdk/api-snapshot.json`), a route or activity called by name from another process or generation, a field in a published API model, something loaded by a config file or an entry point, a test fixture. Search for all of these before calling something dead; drop a candidate you cannot show unused.

## Before you report

- Read what is already known: `docs/decisions*.md`, `docs/spec/16-decisions.md`, and the open issues labeled `fact:idea` or `fact:planned` that you are given or can read. Drop what a decision keeps on purpose or an issue already tracks, and say so in one line.
- Verify each candidate you keep yourself, with your own search. A claim from a subagent you have not confirmed is dropped. Say how sure you are.

## Your first reply is the report

A short summary, then the candidates grouped by axis and ordered by how much they remove, each with where (file and line), the evidence, how sure you are and what deleting it touches. Then one line per axis on what was checked and what was found in use. When an axis finds nothing, say what you checked.

## Then propose

Put each group of candidates worth removing in your proposal as one task that deletes them, with the evidence in its body and acceptance criteria that show them gone and everything else passing. Keep a task small enough for one PR; split by area. Label it `planned`, or `idea` when removing it needs a decision (a schema contract, a spec that may be the thing that is wrong). Never `ready`: a person decides what runs. Then wait: the person discusses the report with you, and Apply files the tasks.
