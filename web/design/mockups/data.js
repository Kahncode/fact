// The mockup's one invented world, so every screen tells the same story: the same people, projects, tasks and runs.
// Read it from any screen (`DATA.tasks.find(...)`); data only one area needs stays in that area's file.

const DATA = {
  /** Who is signed in. */
  me: { name: "Ada Lovelace", initials: "AL", login: "ada" },
  people: [
    { name: "Ada Lovelace", initials: "AL", login: "ada", role: "admin" },
    { name: "Grace Hopper", initials: "GH", login: "grace", role: "member" },
    { name: "Alan Turing", initials: "AT", login: "alan", role: "viewer" },
  ],
  /** The open project, on every project screen, and the others of Home and the switcher. */
  project: "atlas",
  projects: [
    { name: "atlas", repo: "acme/atlas", status: "active", needsYou: 4, running: 2, merged: 7 },
    { name: "ledger", repo: "acme/ledger", status: "active", needsYou: 2, running: 1, merged: 3 },
    { name: "widgets", repo: "acme/widgets", status: "onboarding", needsYou: 0, running: 0, merged: 0 },
  ],
  version: "fact 0.28.3 · 85c997c",
  /** Tasks of atlas, by key; `state` is the Tasks tab's. */
  tasks: [
    { key: "#233", title: "Cache the repository list so the picker opens at once", state: "ready", status: "queued", priority: "high", labels: ["type:feature", "complexity:standard"] },
    { key: "#231", title: "Wire the settings form to the API", state: "running", status: "running", step: "Implement", priority: "medium", labels: ["type:feature", "complexity:standard"] },
    { key: "#228", title: "Retry failed webhook deliveries with backoff", state: "needs-you", status: "waiting", step: "Review", priority: "high", labels: ["type:feature", "complexity:complex"] },
    { key: "#226", title: "Show merged PRs per day on Insights", state: "running", status: "running", step: "Wait for CI", priority: "medium", labels: ["type:feature", "complexity:standard"] },
    { key: "#224", title: "Fix the flaky login test", state: "held", status: "failed", step: "Checks failed", priority: "urgent", labels: ["type:bug", "complexity:trivial"] },
    { key: "#236", title: "Import tasks from a CSV file", state: "blocked", status: "queued", priority: "low", blockedBy: "#228", labels: ["type:feature", "complexity:standard"] },
    { key: "#240", title: "Add the deploy key to the repository's secrets", state: "human", status: "waiting", priority: "medium", labels: ["type:human"] },
    { key: "#241", title: "A weekly digest of what merged", state: "planned", status: "queued", priority: "low", labels: ["type:feature", "complexity:standard"] },
    { key: "#214", title: "Retry flaky checks once", state: "done", status: "passed", pr: 412, priority: "medium", labels: ["type:feature", "complexity:standard"] },
    { key: "#210", title: "Tidy the header", state: "done", status: "passed", pr: 409, priority: "low", labels: ["type:chore", "complexity:trivial"] },
  ],
  /** Runs of atlas, newest first. */
  runs: [
    { id: "run_01JF3Q8Z", task: "#231", workflow: "standard", status: "running", step: "Implement", started: "6 min ago", time: "6m", cost: "$0.42" },
    { id: "run_01JF3M2K", task: "#228", workflow: "standard", status: "waiting", step: "Review", started: "38 min ago", time: "38m", cost: "$1.20" },
    { id: "run_01JF3K7P", task: "#226", workflow: "standard", status: "running", step: "Wait for CI", started: "52 min ago", time: "52m", cost: "$0.96" },
    { id: "run_01JF2X4D", task: "#224", workflow: "standard", status: "failed", step: "Checks failed", started: "2 h ago", time: "51m", cost: "$2.08" },
    { id: "run_01JF1A9C", task: "#214", workflow: "standard", status: "passed", step: "Merged", started: "yesterday", time: "38m", cost: "$2.83", pr: 412 },
    { id: "run_01JF0B3E", task: "#210", workflow: "standard", status: "passed", step: "Merged", started: "2 days ago", time: "21m", cost: "$0.88", pr: 409 },
  ],
  /** Chats of atlas (and one of ledger, on Home), newest message first. */
  chats: [
    { key: "c-13", title: "sonnet and haiku against default", type: "results", state: "Ready for PR", status: "passed", last: "sonnet now takes 20% of the live runs.", age: "12 min ago" },
    { key: "c-12", title: "Rename the queue states", type: "plan", state: "Your turn", status: "waiting", last: "Should Blocked become Waiting?", age: "2 h ago", unread: true },
    { key: "c-11", title: "Group runs by workflow", type: "plan", state: "Draft", status: "queued", last: "Which view first?", age: "5 h ago" },
    { key: "c-10", title: "Retry flaky checks once", type: "plan", state: "Ready to commit", status: "passed", last: "The plan is complete: one task, ready to commit.", age: "1 d ago", unread: true },
    { key: "c-9", title: "What is out of date in .fact/?", type: "AI edit", state: "Answering…", status: "running", last: "Add a deploy step after merge", age: "3 d ago" },
    { key: "c-8", title: "Retry failed webhook deliveries with backoff", type: "gate", state: "Your turn", status: "waiting", last: "The retry budget is per delivery, not per hook.", age: "38 min ago" },
    { key: "c-7", title: "What is out of date in .fact/?", type: "AI edit", state: "In review", status: "waiting", last: "Opened the PR.", age: "4 d ago", project: "ledger" },
  ],
  /** The chats that ended, Chats' History, newest ended first; `found`: what a search for "retry budget" shows of it. */
  ended: [
    { key: "e-9", title: "Do we need an app or just a token?", type: "plan", state: "Ended", status: "passed", last: "You need the App.", age: "1 min ago" },
    { key: "e-8", title: "Show why a task waits", type: "plan", state: "Planned 3 tasks", status: "passed", last: "Committed the plan: 3 tasks.", age: "6 h ago" },
    { key: "e-7", title: "Merge the duplicate webhook tasks", type: "plan", state: "Updated 2 tasks", status: "passed", last: "Both now name the same delivery log.", age: "1 d ago", found: "…keep one retry budget per delivery, and say so in both tasks…" },
    { key: "e-6", title: "Deliver webhooks at least once", type: "gate", state: "Answered", status: "passed", last: "Approve, with the cap at 5 tries.", age: "2 d ago", found: "…the retry budget should stop at 5 tries, then the row goes to…" },
    { key: "e-5", title: "What is out of date in .fact/?", type: "AI edit", state: "PR merged", status: "passed", last: "Opened the PR.", age: "3 d ago" },
    { key: "e-4", title: "opus against default", type: "results", state: "Runs started", status: "passed", last: "Queued 4 runs", age: "5 d ago" },
    { key: "e-3", title: "Say what fact never does", type: "plan", state: "Plan committed", status: "passed", last: "Only the spec changes.", age: "8 d ago" },
    { key: "e-2", title: "What is out of date in .fact/?", type: "AI edit", state: "PR closed", status: "queued", last: "Opened the PR.", age: "9 d ago", project: "ledger" },
    { key: "e-1", title: "Try a second runner pool", type: "plan", state: "Closed", status: "queued", last: "Which machines would it have?", age: "12 d ago" },
  ],
};
