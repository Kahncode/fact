// Inbox: every item atlas's Inbox holds, each its row and what its pane shows, in the list's order (priority, then
// newest; an item with no task after every priority). Their cards are in inbox-cards.js; the pane draws them.
(() => {
  const { gateCard, choiceCard } = INBOX;
  const run = (status, text, id = "run_01JF3M2K") => ({ status, text, id });

  /** The tasks the items are about, for the pane's task part (`TaskContext`): only what this area needs. */
  INBOX.TASKS = {
    "#224": { title: "Fix the flaky login test", state: ["failed", "Held"], priority: "urgent", labels: ["type:bug", "complexity:trivial"], text: ["The login test fails about one run in ten on CI, never locally.", "Find why and make it pass every time; do not retry it."], runs: [["failed", "run_01JF2X4D", "Checks failed", "2 h ago"], ["failed", "run_01JF1Z7B", "Checks failed", "yesterday"]] },
    "#244": { title: "Rotate the webhook signing secret", state: ["waiting", "Needs you"], priority: "high", labels: ["type:chore", "complexity:standard"], text: ["The signing secret was shared in a chat. Make a new one, use it in the webhook handler and remove the old one."], runs: [["waiting", "run_01JF3R5T", "Implement", "12 min ago"]] },
    "#228": { title: "Retry failed webhook deliveries with backoff", state: ["waiting", "Review"], priority: "high", labels: ["type:feature", "complexity:complex"], text: ["A failed delivery is recorded and dropped today.", "Retry it up to five times with exponential backoff, then park it and tell a person."], runs: [["waiting", "run_01JF3M2K", "Review", "38 min ago"]] },
    "#233": { title: "Cache the repository list so the picker opens at once", state: ["queued", "Chat open"], priority: "high", labels: ["type:feature", "complexity:standard"], text: ["The repository picker waits two seconds for GitHub each time it opens. Cache the list for a minute."], runs: [] },
    "#245": { title: "Add a second login provider", state: ["waiting", "Needs you"], priority: "medium", labels: ["type:feature", "complexity:standard"], text: ["Sign-in offers GitHub only. Add one more provider, behind the same session code."], runs: [["waiting", "run_01JF3S2A", "Plan", "4 min ago"]] },
    "#247": { title: "Type the API client", state: ["waiting", "Needs you"], priority: "medium", labels: ["type:chore", "complexity:standard"], text: ["Generate the client's types from the OpenAPI document and use them in every query."], runs: [["waiting", "run_01JF3N8C", "Checks", "25 min ago"]] },
    "#246": { title: "Publish the 0.29 release notes", state: ["waiting", "Needs you"], priority: "medium", labels: ["type:chore", "complexity:trivial"], text: ["Write the notes for 0.29 from the merged PRs and publish them on the blog."], runs: [["waiting", "run_01JF3J4H", "Publish", "1 h ago"]] },
    "#240": { title: "Add the deploy key to the repository's secrets", state: ["waiting", "Needs you"], priority: "medium", labels: ["type:human"], text: ["In GitHub, Settings, Secrets and variables, Actions: add `DEPLOY_KEY` with the key from the hosting dashboard."], runs: [] },
    "#248": { title: "Confirm the staging database URL", state: ["waiting", "Held"], priority: "low", labels: ["type:chore", "complexity:trivial"], text: ["Check that `STAGING_DATABASE_URL` points to the new cluster before the migration task runs."], runs: [] },
    "#249": { title: "Import tasks from a CSV file", state: ["waiting", "Needs you"], priority: "medium", labels: ["type:feature", "complexity:standard"], text: ["Read a CSV file of tasks and create an issue for each row."], runs: [["failed", "run_01JF3Q9B", "Implement", "18 min ago"]] },
    "#238": { title: "Speed up the test shards", state: ["queued", "Ready"], priority: "low", labels: ["type:chore", "complexity:standard"], text: ["Balance the shards by their recorded times so none runs past four minutes."], runs: [["failed", "run_01JF2Q1A", "Implement", "3 h ago"]] },
    "#250": { title: "Scrub database text off the event loop", state: ["queued", "Idea"], priority: "low", labels: ["type:chore"], text: ["Scrubbing a long transcript blocks the API's event loop for up to a second. Move it to a thread."], runs: [] },
    "#214": { title: "Retry flaky checks once", state: ["passed", "Done"], priority: "medium", labels: ["type:feature", "complexity:standard"], text: ["A check that fails once and passes on its rerun is flaky: rerun it once before a fix session starts."], runs: [["passed", "run_01JF1A9C", "Merged", "yesterday"]] },
    "#231": { title: "Wire the settings form to the API", state: ["running", "Implement"], priority: "medium", labels: ["type:feature", "complexity:standard"], text: ["Save the settings form through `PATCH /api/v1/projects/<name>` and show each field's error under it."], runs: [["running", "run_01JF3Q8Z", "Implement", "6 min ago"]] },
    "atlas/architecture-abstractions": { title: "Architecture report, abstractions", state: ["queued", "Scheduled"], priority: "low", labels: ["type:chore"], text: ["Look for abstractions that no longer earn their place, and for the same logic written twice."], runs: [["passed", "run_01JF4A2M", "Report", "10 min ago"]] },
    "atlas/security-report": { title: "Security report", state: ["queued", "Scheduled"], priority: "low", labels: ["type:chore"], text: ["Review what changed since the last report for the usual holes: injection, access checks, secrets."], runs: [["passed", "run_01JF4B7P", "Report", "40 min ago"]] },
    "#236": { title: "Show the project's name in the browser tab", state: ["passed", "Done"], priority: "medium", labels: ["type:feature", "complexity:trivial"], text: ["Every tab reads the same. Put the project's name first in the page's title."], runs: [["passed", "run_01JF4C1D", "Implement", "20 min ago"]] },
    "#239": { title: "Sort the runs table by cost", state: ["passed", "Done"], priority: "medium", labels: ["type:feature", "complexity:trivial"], text: ["The cost column is the one people look for, and it cannot be sorted."], runs: [["passed", "run_01JF4D9E", "Merged", "30 min ago"]] },
  };

  const REASONS = "<ul><li>It changes the public API: <code>POST /hooks/retry</code>.</li><li>A path outside the safe globs: <code>api/src/fact/api/webhooks.py</code>.</li></ul>";

  /** Each item by its state's name: its row, and its pane (meta, title, run, PRs, message, card). */
  INBOX.ITEMS = [
    {
      state: "Held by a run's end",
      row: { key: "#224", look: "instruction", ask: "its last run failed", priority: "urgent", age: "2 h", unread: true },
      pane: { stage: "Wait for CI", attempt: 2, title: "Fix the flaky login test is held: its last run failed", run: run("failed", "failed", "run_01JF2X4D"), prs: [[421, "open"]], card: INBOX.cards.heldByRun },
    },
    {
      state: "Needs human action",
      row: { key: "#244", look: "action", ask: "Add `WEBHOOK_SECRET` to the repository's secrets", priority: "high", age: "12 min", unread: true },
      pane: { stage: "Implement", attempt: 1, title: "Rotate the webhook signing secret needs you to do something", run: run("waiting", "waiting at Implement", "run_01JF3R5T"), card: (o) => gateCard("action", "Add `WEBHOOK_SECRET` to the repository's secrets, with the value I wrote to `.env.example`'s comment. I cannot write secrets from the sandbox.", o) },
    },
    {
      state: "Review",
      row: { key: "#228", look: "prs_ready", ask: "PR #418 waits for your review", priority: "high", age: "38 min" },
      pane: { title: "Retry failed webhook deliveries with backoff: PR #418 is ready for your review", run: run("waiting", "waiting at Review"), prs: [[418, "open"]], card: (o) => INBOX.cards.review(REASONS, o) },
    },
    {
      state: "Forgotten chat",
      row: { key: "#233", look: "chat_open", ask: "Nobody wrote in its chat for 24 hours", priority: "high", age: "1 d" },
      pane: { title: "A chat on Cache the repository list so the picker opens at once keeps it from starting", card: INBOX.cards.chatOpen },
    },
    {
      state: "Needs instruction",
      row: { key: "#245", look: "instruction", ask: "Which login provider comes first?", priority: "medium", age: "4 min", unread: true },
      pane: { stage: "Plan", attempt: 1, title: "Add a second login provider needs your answer", run: run("waiting", "waiting at Plan", "run_01JF3S2A"), card: (o) => gateCard("instruction", "Which login provider comes first? Google covers most of the sign-ups we saw; GitLab is what two teams asked for.", o) },
    },
    {
      state: "A failed run's question",
      row: { key: "#249", look: "instruction", ask: "Should the import keep rows it cannot read?", priority: "medium", age: "18 min", unread: true },
      pane: { stage: "Implement", attempt: 1, title: "Import tasks from a CSV file needs your answer", run: run("failed", "failed", "run_01JF3Q9B"), card: (o) => gateCard("instruction", "Should the import keep rows it cannot read? I can list them in the result, or refuse the whole file.", { ...o, noRun: true }) },
    },
    {
      state: "Checks out of fixes",
      row: { key: "#247", look: "instruction", ask: "The checks still fail after 3 fix sessions", priority: "medium", age: "25 min", unread: true },
      pane: { stage: "Checks", attempt: 3, title: "Type the API client is stuck: the checks still fail", run: run("waiting", "waiting at Checks", "run_01JF3N8C"), card: (o) => gateCard("retry", "`pnpm typecheck` still reports 2 errors in `web/src/api/client.ts`: the generated types disagree with `openapi.json` on `RunDetail.end`.", o) },
    },
    {
      state: "A project's own gate",
      row: { key: "#246", look: "instruction", ask: "Publish these notes to the blog?", priority: "medium", age: "1 h" },
      pane: { stage: "Publish", attempt: 1, title: "Publish the 0.29 release notes needs your decision", run: run("waiting", "waiting at Publish", "run_01JF3J4H"), prs: [[420, "merged"]], card: (o) => choiceCard("The notes for 0.29 are in PR #420, merged. Publish them to the blog now?", o) },
    },
    {
      state: "Human task",
      row: { key: "#240", look: "action", ask: "waits for you", priority: "medium", age: "3 h", unread: true },
      pane: { title: "Add the deploy key to the repository's secrets waits for you", card: INBOX.cards.human },
    },
    {
      state: "Held, no run",
      row: { key: "#248", look: "action", ask: "Do what the task says, then choose Done.", priority: "low", age: "1 d" },
      pane: { title: "Confirm the staging database URL waits for you", card: INBOX.cards.heldNoRun },
    },
    {
      state: "Run failed",
      row: { key: "#238", look: "run_failed", ask: "The agent's session ended: its usage limit was reached", priority: "low", age: "3 h", quiet: true },
      pane: { stage: "Implement", attempt: 1, title: "Speed up the test shards: the run failed", run: run("failed", "failed", "run_01JF2Q1A"), message: "The agent's session ended at Implement: the harness reported its usage limit reached (five-hour), resetting at 15:00 UTC. The scheduler starts the task again after its failure delay." },
    },
    {
      state: "Idea",
      row: { key: "#250", look: "task_filed", ask: "a run filed it", priority: "low", age: "5 h", quiet: true },
      pane: { title: "Scrub database text off the event loop", run: run("passed", "finished", "run_01JF1A9C"), prs: [[412, "merged"]], filed: true },
    },
    {
      state: "Secret scrubbed",
      row: { key: "#231", look: "secret_scrubbed", ask: "fact posted the PR body on acme/atlas#419 with `[scrubbed]` where a secret was.", priority: "medium", age: "50 min", quiet: true },
      pane: { stage: "Implement", attempt: 1, title: "A secret was scrubbed from the PR body on acme/atlas#419", run: run("running", "running at Checks", "run_01JF3Q8Z"), prs: [[419, "open"]], message: "fact posted the PR body on acme/atlas#419 with `[scrubbed]` where a secret was. Matched: generic-password (a token shape).\n\nIn the PR body on acme/atlas#419:\n… leaves `{\"name\":\"DB_PASSWORD\",\"value\":\"[scrubbed]\"}` untouched …\n\nAn example or a test value needs nothing. A real secret must be rotated; an agent or a step wrote it." },
    },
    {
      state: "A report that filed tasks",
      row: { key: "atlas/architecture-abstractions", look: "notice", ask: "Four findings are worth a task each.", priority: "low", age: "10 min", quiet: true },
      pane: {
        title: "Architecture report, abstractions: 4 tasks to review",
        run: run("passed", "finished", "run_01JF4A2M"),
        told: "<p>Four findings are worth a task each. The strongest: three retry loops each handle a rate limit differently, so one gives up after the first refusal.</p><ul><li><a href=\"#\">#261</a> One retry helper for the three polling loops</li><li><a href=\"#\">#262</a> The run's state decided in one place</li><li><a href=\"#\">#263</a> Drop the second cache of the repository list</li><li><a href=\"#\">#264</a> Merge the two date formatters</li></ul>",
        chat: "Plan these tasks",
      },
    },
    {
      state: "A report that found nothing",
      row: { key: "atlas/security-report", look: "notice", ask: "Nothing to fix since the last report.", priority: "low", age: "40 min", quiet: true },
      pane: { title: "Security report: nothing worth a task", run: run("passed", "finished", "run_01JF4B7P"), told: "<p>Nothing to fix since the last report. Checked: the 14 merged changes, every new route's access check, and the queries that take text from a person.</p>" },
    },
    {
      state: "Nothing to change",
      row: { key: "#236", look: "notice_warning", ask: "Already done: each page's title starts with the project's name.", priority: "medium", age: "20 min", quiet: true },
      pane: { title: "Show the project's name in the browser tab: nothing to change", run: run("passed", "finished", "run_01JF4C1D"), told: "<p>Already done: each page's title starts with the project's name since <code>web/src/lib/title.ts</code>, and its test passes.</p>" },
    },
    {
      state: "Merged by fact",
      row: { key: "#239", look: "notice", ask: "Sort the runs table by cost: fact merged PR #423", priority: "medium", age: "30 min", quiet: true },
      pane: { title: "Sort the runs table by cost: fact merged PR #423", run: run("passed", "finished", "run_01JF4D9E"), prs: [[423, "merged"]] },
    },
  ];

  /** An item's row as the list shows it: its task's title, else its own. */
  INBOX.rowOf = (item) => ({ ...item.row, title: item.row.title ?? INBOX.TASKS[item.row.key].title });
  INBOX.item = (state) => INBOX.ITEMS.find((each) => each.state === state);
})();
