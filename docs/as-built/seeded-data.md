# Seeded data

The seeded API: fact's UI without a live factory, on made-up data, for reviewing and testing it. The commands are in
[commands](../guides/commands.md#seeded-data).

`scripts/seeded_api.py` runs the real API on a temporary database filled with sample runs. Playwright uses it for its
scenarios, and `scripts/seeded_factory.py` opens it by hand. Neither touches the running factory's data folder.

Runs, steps, outputs and notifications are seeded through the API's own routes, so they are stored as the worker would
store them. The Improve tab's data, which no route writes whole, is written straight to the database.

Temporal and GitHub are stand-ins. The Temporal one answers a gate as the run's workflow would, answers the status
query, and accepts a start, whose run stays queued. The GitHub App is a real client over an in-memory GitHub, so
onboarding runs the API's own code.

Each project is a row of the registry, its home a repository of that GitHub, which serves its `.fact/`
(`scripts/seeded_homes.py`).

| Project | What it shows |
| --- | --- |
| `demo` | Paused and public. Runs in every state (one waiting at a gate, one whose agent output is still being written), finished runs over two workflow versions for Insights, a chat in each state, its tracker's tasks (one ready, one held for a person, one planned, and a due [human task](task-holds.md#human-tasks) in the Inbox), chats that answer, a `.fact/` change's included, and the Improve tab's benchmarks, comparisons (one in each state but running, `scripts/seeded_comparisons.py`), experiments and scorers. |
| `widgets` | An onboarding project, nothing run for it: its page shows the prompt for the person's agent. |
| `vault` | A private project with a viewer, a member and an admin. `--roles-file` writes each one's session cookie. |
| `empty` | An active project with nothing in it, for the empty state of each tab. |

`--bare` seeds no project.

The sample runs are created yesterday, as Insights counts no run of today. The seeded history ends before the last 7
days, and the Improve tab's runs are dated months back, so each part leaves
the others' numbers alone.

## Reset between scenarios

The seeder writes a template once and serves a copy of it. `POST /seeded/reset` swaps in a fresh copy and starts the
stand-ins again. Each reset makes a new app, whose routes are built before it serves: FastAPI would build them at the
first request, holding up every scenario's first page.

Each Playwright worker runs its own API from the same template, on a free port, and resets it before every scenario. A
scenario then never sees what another wrote, whatever their order. The test setup is in [web app](web-app.md).

`--stop-on-stdin-close` stops the API when its parent closes its stdin, also when a Playwright worker dies without its
teardown.

## Reviewing the UI by hand

`scripts/seeded_factory.py` starts the seeded API on port 8766 and its own Vite server on 5175, beside `fact dev` (8000
and 5173) and the Playwright server (5174). It opens the admin's one-time sign-in link; a private window shows `demo`'s
public view.

Nothing writes in the background, so live states stay as seeded. Ctrl-C stops both and removes the temporary data
folder.
