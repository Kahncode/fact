# Mockups

HTML mockups of designs that are being planned or built. A mockup that a person has looked at and approved is not described again in a task: the task gets the HTML (`docs/agents/issue-tracker.md`, Approved mockups).

- One folder per design: `docs/mockups/<name>/index.html`, self-contained (fonts from Google Fonts are the only outside load), openable from the disk.
- An approved element carries `data-approved="<what is approved>"`: `layout`, `copy` (or "copy not final"), `behaviour`. Nothing else in the file is binding; it is a sketch.
- A mockup follows the design system it belongs to (the web app's `docs/web/design/DESIGN.md`, the site's `docs/spec/20-site.md`). Figures in it are placeholders.
- A revised mockup replaces the file; git keeps the old one.
- **A mockup is temporary.** It is committed with the spec so the tasks can carry its HTML, and the task that finishes building it deletes it (and its row below), so it never goes stale beside the code. From then on the built components and their design file (`site/DESIGN.md`, `docs/web/design/`) are the reference; git history keeps the mockup.

| Mockup | What | Approved |
| --- | --- | --- |
| `landing/index.html` | The landing page on sofact.dev (`docs/spec/20-site.md`), 1 Dec 2026 | The hero (layout, copy, behaviour); every section's layout and order; the fork section's explanation and button. Copy of the other sections is not final. Drop a Gemini image on a dashed box to see an illustration in place. |
