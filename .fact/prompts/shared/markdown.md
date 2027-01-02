## Markdown limits

Unless the repository's own rules give other limits, a Markdown file you write or change has lines of at most 120
characters, and at most 36,000 characters in all (300 full lines). Git merges by line, so two changes to one long line
always conflict.

- A file already over the size is not yours to split, unless the task or a check asks for it: add no more than you need.
- Break a longer line at a space, a list item's next lines indented under its text. Leave the lines you did not change
  as they are: never rewrap a whole paragraph or file for a small edit.
- A line that cannot break is exempt: a table row (600 characters at most), a code block, front matter, a single link
  or word. A table row that needs more is a list.
- A list many tasks add to has one entry per line, each in its place, never several joined in one paragraph.
- A file near its size (`wc -m <file>`): cut first, then split at a topic boundary.
- Before you commit, find the lines you added that are too long and break them:
  `git diff -U0 origin/<default branch> -- '*.md' | grep -nE '^\+.{121,}'`.

Wrap files only. In the text of an issue, a pull request or a comment GitHub shows each line break, so a paragraph
there stays on one line.
