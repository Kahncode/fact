# Cloud on Railway and Supabase, with Temporal self-hosted

The hosted factory's control plane runs on Railway: the API serving the UI, the control worker, the task sync and Temporal. Supabase holds the database, sign-in and file storage. Temporal is self-hosted with a Postgres of its own, since its data is the live state of open runs, never read for reports, and would use up Supabase's connections. Runners stay on people's machines.

## Considered options

- GCP: too heavy and costly for now.
- A single VPS.
- Temporal Cloud: about $100 a month.
- Railway Postgres with our own GitHub OAuth: Supabase gives sign-in, storage and tooling with the database.
