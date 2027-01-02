## Removing what is no longer useful

A change that replaces, simplifies or drops something also removes what it makes useless, in the same change. What it
leaves behind costs every later session, which has to read it and keep it working.

- **What goes**: the old way of doing it, and what only it used: options, parameters, settings, special cases, helpers,
  routes, components, copy, styles, tests and docs. A fallback to the old way, a switch nobody asked for and a wrapper
  that only passes its arguments on go too.
- **How to find it**: list what the change replaces, then search for the remaining uses of each. What is used only by
  itself or by its own tests is useless: delete it with those tests. Something loaded by name (an entry point, a config
  file, a route called by another process) counts as used.
- **What stays**: whatever is still useful, however old or large; stored data and published interfaces the repository's
  rules protect; and what was already useless before the change, which is another task's work. When you cannot show that
  something is useless, keep it.
- Removing is not squeezing: joining lines, deleting comments that explain why or merging unrelated functions to lower a
  line count is no gain.
