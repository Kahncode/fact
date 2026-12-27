# Deploy the demo

How to make a snapshot of the project `fact` and serve it at `demo.sofact.dev`: static, public and read-only. What the demo shows is in [The demo](../spec/demo.md).

It is one Railway service, `demo`, in a Railway environment of its own, also named `demo`, with the snapshot (a *bundle*) on its volume. It needs no secret, no Supabase, no bucket, no Temporal and no GitHub App, and calls none of them.

Code and snapshot are deployed by hand, together. The demo is not in `.railway/railway.py`, which describes `production` alone: an apply never touches it, and CI never deploys it. CI's `images` job does build and start the image (`scripts/image_smoke.py --demo`), so a break fails the PR.

## Make the snapshot

Work on the machine the factory runs on, from a checkout of fact. The factory keeps running: the script only reads its data folder, through a read-only copy of the database, and writes nothing there.

1. Install betterleaks ahead, once: `uv run --no-project python -I scripts/install_tools.py betterleaks`.
2. Fill `scripts/demo_edits.yaml`, whose header documents the format:
   - the runs to leave out, each with its reason. Only mishaps that say nothing about a real project: fact breaking because fact was changing it, a Claude limit or outage;
   - the runs to stage, for a state the moment lacks.
3. Make the bundle, with the moment you chose and a new folder outside the data folder:

   ```
   uv run python scripts/demo_snapshot.py --data-dir ~/.fact --project fact --at 2026-12-13T05:30:00Z --edits scripts/demo_edits.yaml --fact-dir .fact --out ../demo-bundle
   ```

4. Read what it prints: the tables it emptied, the runs cut, opened again, left out and staged, the days removed, and what the scrub found, counted per rule and place, never a value.

| Option | Value |
| --- | --- |
| `--env-file` | The factory's `.env`, whose values are scrubbed (default: this checkout's) |
| `--fact-dir` | The project's `.fact/`, needed when the factory records no checkout for it |
| `--user` | The OS user name to scrub (default: yours) |

This machine's name, the home and data folders, emails and Railway TCP proxy addresses are scrubbed too.

A file betterleaks finds something in is left out whole, and named. If the final scan of the finished bundle finds anything, the script deletes the bundle and exits 1: fix the cause (a rule, a planted file) and run it again.

The bundle holds `fact.db`, `artifacts/` (the kept runs' logs, transcripts and changes), `home/.fact/` (the project's settings and workflows) and `demo.json` (the project and the moment). Never commit it.

## Preview it

Build the UI once (`pnpm build` in `web/`), then serve the bundle exactly as the image does. The server works on a copy, so the bundle stays as it was.

```
uv run python -m fact.api.demo --bundle ../demo-bundle --port 8010
```

Open `http://127.0.0.1:8010` in a private window (8000 is the running factory's), and check:

- `/` opens the project;
- the banner reads "Demo: a static snapshot of fact building fact, edited to show every state. Read only.";
- relative times and "last 7 days" are those of the moment;
- nothing can be changed.

Read the runs, their logs and transcripts, the Inbox and the tasks as a visitor will. **What is published cannot be recalled.**

## The Railway environment `demo`

Once, in the Railway project `fact`:

1. **Create the environment empty**: **Environments > New Environment > Empty Environment**, named `demo`. Never **Duplicate** `production`: a duplicate copies its variables, its secrets among them. Railway isolates each environment's private network, so nothing in `demo` reaches production's Temporal or API.
2. **Add one service**: in `demo`, **New > GitHub Repo > Kahncode/fact**, named `demo`:
   - Dockerfile path `docker/demo.Dockerfile`, under **Settings > Build** or as the variable `RAILWAY_DOCKERFILE_PATH`, the only variable the service has;
   - no branch trigger: leave the branch empty, so a push deploys nothing;
   - healthcheck path `/health`.
3. **Add a volume**: right-click the service, **Attach volume**, mount path `/bundle`. 1 GB is plenty, more if the artifacts are larger.
4. **Add the domain**: under **Settings > Networking**, **Custom Domain** `demo.sofact.dev`, port 8000. In Cloudflare, add the `CNAME` record `demo` Railway shows, proxied like [`app`](deploy-accounts.md#dns), with no Access application: the demo is public.

## Upload and deploy

1. Link the service: `railway link --project fact --environment demo --service demo`.
2. Upload the bundle to the volume with `railway volume files`, replacing what is there. The volume holds one bundle, with `demo.json` and `fact.db` at its root.
3. Deploy the commit the bundle was made with: `railway redeploy --service demo --commit <sha> --yes`. A newer commit works too, as the server migrates its copy at each start; an older one never does.
4. Check `https://demo.sofact.dev`: it opens the project signed out, `https://demo.sofact.dev/api/v1/version` names the project and the moment under `demo`, and a `POST` answers 405.

To replace the snapshot, make it, preview it, and upload and check it the same way. Nothing refreshes it on a schedule.
