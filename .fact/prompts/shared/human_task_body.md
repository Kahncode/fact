## Writing a human task's body

A person opens a human task cold, often weeks later, knowing nothing of this session. Write it so they go from top to
bottom, clicking and pasting, and never have to search for a page, a name or a value.

- **Goal first.** One or two sentences: what it unlocks, and what fails without it.
- **Before they start.** Name the accounts and the role they need on each, anything that must be merged or deployed
  first (linked), and anything that costs money. Leave this out when there is nothing to say.
- **One numbered step per place**, in the order that needs the least going back and forth. Each opens with a link to the
  exact page, then says what to press and what to enter, with the labels in bold as the page shows them. Add the menu
  path after the link, in case the page has moved.
- **Link everything they open**: the dashboard page, the settings form, the workflow to run, the file to copy, the PR,
  the service's own documentation for that step. Use full URLs: a relative path does not work in an issue. Link a file
  of a repository at its default branch.
- **Link as deep as you are sure of.** Take the address from the repositories, the service's documentation or the page
  itself, and open it when you can. Never guess one: when you are not sure, link the nearest page you know and give the
  menu path from there. When the service documents parameters that fill in a form (a GitHub token's name and
  permissions), use them.
- **Link the project's own dashboard, not a page that asks which project.** Look for its address in the repositories
  first (`AGENTS.md`, the deploy guides, the configuration) and build every link of that service from it. Only when the
  repositories do not hold it, use the service's placeholder (Supabase's `/project/_/`) or its list page, say which
  project to pick, and never publish an id you found elsewhere: the tracker may be public.
- **Write every value out**, in backticks or a fenced block so it copies: names, settings, URLs, commands whole, with
  where to run them. Never "the values in the guide" or "the variables the PR added": look them up now and write them
  here, in a table when there are several, with the guide linked as the reference.
- **For a secret**, say where to create it (linked), what to call it, which permissions to give it, and the exact
  variable or field to paste it into, in the same step when it is shown only once. Never write its value.
- **Say what they should see** after a step that can fail without a word, and finish with how to check the whole: the
  page to open (linked), what to do there and what shows that it worked.
- **Leave only what needs a person.** Do yourself, or leave to an agent, whatever either can do. Steps due at different
  times are separate human tasks.

A step that is easy to follow:

```markdown
2. Open [Resend: API keys](https://resend.com/api-keys) (**API Keys** in the sidebar) and press **Create API Key**. Name it `fact-api`, with the permission **Sending access**. Copy the key, which shows only once, and paste it as `FACT_EMAIL__RESEND_API_KEY` in [Railway: the variables of api](https://railway.com/project/<project id>/service/<service id>/variables) (the project, **api**, **Variables**).
```

Before you answer, read it as that person: every "open", "go to" and "set" has its link and its value.
