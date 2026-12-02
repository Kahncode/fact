# Implementation decisions (one file each)

Why the code was built the way it was, one file per decision, so two tasks never edit the same lines (one appended log was in most of the base-merge conflicts between parallel runs). The older logs stay as they are, read-only: `docs/decisions.md`, `docs/decisions-2.md`, `docs/decisions-3.md`. Design decisions are in `docs/spec/16-decisions.md`.

- **Where:** `docs/decisions/<yyyy-mm>/<dd>-<hhmm>-<slug>.md`, the date and time of the decision (UTC) and a short kebab-case slug of its title. `ls` sorts them in order.
- **Format:** `# Title`, then **What:** (what was built or decided, with the names and numbers), **Why:** (the reason, the alternatives rejected) and, when you chose among options the task left open, **Choices:**. A few paragraphs at most; a decision is one file.
- **Rules:** one decision per file; never edit or delete another decision's file (a decision that replaces an earlier one is a new file that names it); implementers write them, planning never does. Search them (`grep -ril <word> docs/decisions`), don't read them all.
