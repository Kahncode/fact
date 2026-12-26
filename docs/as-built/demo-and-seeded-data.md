# The demo and seeded data

Two ways to run fact's UI without a live factory: the public demo, a frozen snapshot of a real project, and the seeded API, made-up data for reviewing and testing the UI. The commands are in [commands](../guides/commands.md), publishing the demo is in [deploy-demo](../guides/deploy-demo.md), and its design in [demo](../spec/demo.md).

## The demo

### The bundle

A demo bundle is a data folder: `fact.db`, `artifacts/`, the project's `home/.fact/`, and `demo.json`, which names the project and the moment.

`scripts/demo_snapshot.py` makes it beside the running factory and never writes the factory's data folder. It copies the database through a read-only connection, then works on the copy:

1. It keeps listed tables and columns of the one project. Every other table is emptied and named in the report, so a table added later stays out until someone lists it. Users, sessions, tokens, the audit log, webhook deliveries, runners and pools are never listed.
2. It puts the copy at the moment `--at`. What was created later is cut, and what was still open then is open again.
3. It applies `scripts/demo_edits.yaml`: runs left out, each with its reason, and runs staged to show a state the moment lacks. Then it removes the days on which nothing happened, moving earlier times forward by whole days, so order and durations stay.
4. It scrubs every kept text and file, then scans the finished bundle again from disk. Any finding deletes the bundle and exits 1.

Old task labels were never recorded, so the queue at that moment is rebuilt: a task whose first run started after it is ready. Each run's totals are summed again over the steps that are left.

The scrub replaces the names of the machine, its user, its folders and every email address with neutral text, and secrets with `[scrubbed]`, by fact's own rules and the factory's `.env` values ([secrets](secrets.md)). A file that is not text, or in which betterleaks finds something, is left out whole. A text a runner stored [compressed](artifacts-and-streams.md#compression) is scrubbed decompressed and stored plain in the bundle.

Agent sessions, handoff notes and dry-run bundles are never copied. The report counts findings per rule and place and never prints a value.

### The server

`python -m fact.api.demo --bundle <path>` serves a bundle. The `demo` image and the local preview run the same command, so a preview shows exactly what will be published. It needs the UI built into `web/dist`.

It copies the bundle to a temporary folder at start and serves the copy, so the bundle itself never changes.

It is read only: every method but GET and HEAD gets 405 before the API sees it. `/` and `/login` redirect to the project.

It holds no secret. Every other `FACT_*` variable is dropped, so a preview on a developer's machine has none of that machine's secrets either. No sign-in is set up, and the project is public, so everyone reads it as a visitor does.

It calls nothing outside. Temporal is a stand-in that refuses every call with 503, no GitHub App is configured, and no background loop runs. The project's problems are answered empty, since they are read from live state a snapshot does not have.

Its clock is frozen at the snapshot's moment, so "last 7 days" and every relative time read as they did then. The API reads the time from `fact.core.clock`, and names the moment in `GET /api/v1/version`'s `demo`, from which the UI freezes its own ([web app](web-app.md)).

## The seeded API

`scripts/seeded_api.py` runs the real API on a temporary database filled with sample runs. Playwright uses it for its scenarios, and `scripts/seeded_factory.py` opens it by hand. Neither touches the running factory's data folder.

Runs, steps, outputs and notifications are seeded through the API's own routes, so they are stored as the worker would store them. The Improve tab's data, which no route writes whole, is written straight to the database.

Temporal and GitHub are stand-ins. The Temporal one answers a gate as the run's workflow would, answers the status query, and accepts a start, whose run stays queued. The GitHub App is a real client over an in-memory GitHub, so onboarding runs the API's own code.

| Project | What it shows |
| --- | --- |
| `demo` | Paused and public. Runs in every state (one waiting at a gate, one whose agent output is still being written), finished runs over two workflow versions for Insights, a chat in each state, its tracker's tasks (one ready, one held for a person, one planned, and a due [human task](task-holds.md#human-tasks) in the Inbox), planning and AI edit sessions that answer, and the Improve tab's benchmarks, comparisons (one in each state but running, `scripts/seeded_comparisons.py`), experiments and scorers. |
| `widgets` | An onboarding project, nothing run for it: its page shows the prompt for the person's agent. |
| `vault` | A private project with a viewer, a member and an admin. `--roles-file` writes each one's session cookie. |
| `empty` | An active project with nothing in it, for the empty state of each tab. |

`--bare` seeds no project.

The seeded history ends before the last 7 days, and the Improve tab's runs are dated months back, so each part leaves the others' numbers alone.

### Reset between scenarios

The seeder writes a template once and serves a copy of it. `POST /seeded/reset` swaps in a fresh copy and starts the stand-ins again. Each reset makes a new app, whose routes are built before it serves: FastAPI would build them at the first request, holding up every scenario's first page.

Each Playwright worker runs its own API from the same template, on a free port, and resets it before every scenario. A scenario then never sees what another wrote, whatever their order. The test setup is in [web app](web-app.md).

`--stop-on-stdin-close` stops the API when its parent closes its stdin, also when a Playwright worker dies without its teardown.

### Reviewing the UI by hand

`scripts/seeded_factory.py` starts the seeded API on port 8766 and its own Vite server on 5175, beside `fact dev` (8000 and 5173) and the Playwright server (5174). It opens the admin's one-time sign-in link; a private window shows `demo`'s public view.

Nothing writes in the background, so live states stay as seeded. Ctrl-C stops both and removes the temporary data folder.
