# Mockups

HTML mockups of designs that are being planned or built. A mockup that a person has looked at and approved is not described again in a task: the task gets the HTML (`docs/agents/issue-tracker.md`, Approved mockups).

- One folder per design: `docs/mockups/<name>/index.html`, self-contained (fonts from Google Fonts are the only outside load), openable from the disk.
- An approved element carries `data-approved="<what is approved>"`: `layout`, `copy` (or "copy not final"), `behaviour`. Nothing else in the file is binding; it is a sketch.
- A mockup follows the design system it belongs to (the web app's `docs/web/design/DESIGN.md`, the site's `docs/spec/20-site.md`). Figures in it are placeholders.
- A revised mockup replaces the file; git keeps the old one.
- **A mockup is temporary.** It is committed with the spec so the tasks can carry its HTML, and the task that finishes building it deletes it (and its row below), so it never goes stale beside the code. From then on the built components and their design file (`site/DESIGN.md`, `docs/web/design/`) are the reference; git history keeps the mockup.

| Mockup | What | Approved |
| --- | --- | --- |
| `chats/` | Chats: a project's tab and Home's across projects, every chat not yet settled (`11-ui-and-notifications.md`, Chats) | 13 Dec 2026: layout |
| `improve/` | Improve: a project's tab for benchmarks (first), experiments and scorers, with its sidebar; and Tasks picking its views in the same sidebar (`21-experiments-and-benchmarks.md`, `11-ui-and-notifications.md`, Sub-navigation) | 13 Dec 2026: layout (copy not final) |
