// Inbox: Home's Inbox (`/inbox`, spec ui-home.md, Home's Inbox): every project's inbox in one, each row tagged with its
// project, a project with a problem as its own row first, then the factory's problems under Factory.
(() => {
  const { ITEMS, row, rows, needsCard, gateCard } = INBOX;
  const COUNTS = { All: 21, "Needs human action": 3, "Needs instruction": 5, Reviews: 2, Errors: 3, Warnings: 4, Info: 4 };

  Object.assign(INBOX.TASKS, {
    "#87": { title: "Reconcile the March statements", state: ["waiting", "Needs you"], priority: "high", labels: ["type:feature", "complexity:standard"], text: ["Match each bank line of March to a ledger entry and list what is left over."], runs: [["waiting", "run_01JF3T6L", "Implement", "15 min ago"]] },
    "#85": { title: "Export the ledger as CSV", state: ["waiting", "Review"], priority: "medium", labels: ["type:feature", "complexity:trivial"], text: ["An Export button on the ledger page that downloads the filtered entries as CSV."], runs: [["waiting", "run_01JF3H1D", "Review", "2 h ago"]] },
  });

  /** A factory problem: a setting of the factory refuses a project's version; it appears nowhere else. */
  const FACTORY = {
    state: "Factory problem",
    row: { look: "error", title: "The worker refused the newest `.fact/` of ledger", ask: "harness `codex` is not in the factory's settings", age: "35 min", unread: true },
    pane: {
      title: "The worker refused the newest `.fact/` of ledger: runs use the previous version.",
      card: () =>
        needsCard({
          look: "error",
          reason: "Harness `codex` is not in the factory's settings. It is in the factory: no change in a project fixes it.",
          message: "ledger's `.fact/project.yaml` names harness `codex`, which this factory does not have.",
          body: "<p class=\"fx-reading\">Whoever runs the factory fixes it: provide harness <code>codex</code> in the factory's settings, or name one the factory has in the project's <code>.fact/project.yaml</code>.</p>",
          actions: btn("Open .fact/project.yaml", { size: "sm", after: "external" }),
        }),
    },
  };
  const QUESTION = {
    state: "A project's item",
    row: { key: "#87", look: "instruction", ask: "Should a missing receipt fail the run or be listed?", priority: "high", age: "15 min", unread: true, project: "ledger" },
    pane: { stage: "Implement", attempt: 1, title: "Should a missing receipt fail the run or be listed?", run: { status: "waiting", text: "waiting at Implement" }, card: (o) => gateCard("instruction", "Four March lines have no receipt. Should a missing receipt fail the reconciliation, or be listed at the end for a person?", { options: [["List them at the end", "The run finishes, and a person sorts the missing ones.", true], ["Fail the run", "Nothing is reconciled until every receipt is there."]], ...o }) },
  };
  const REVIEW = { row: { key: "#85", look: "prs_ready", ask: "PR #96 waits for your review", priority: "medium", age: "2 h", project: "ledger" } };
  const ROW_TITLE = (each) => ({ ...each.row, title: each.row.title ?? INBOX.TASKS[each.row.key].title, project: each.row.project ?? "atlas" });

  const PROBLEM = "Runner not set up: `studio-mac`, pool `docker`";
  /** ledger's, a warning: its one other problem is the factory's below. */
  const DIFFER = "Machines of pool `docker` sign in differently: `studio-mac` lacks Codex. Run `fact runner configure` there: until then, no run that needs it goes to this pool.";
  const DIFFER_STATE = "Machines sign in differently";
  /** The rows below Factory: atlas's and ledger's, by priority then newest. */
  const PROJECT_ROWS = (() => {
    const all = [QUESTION, ...ITEMS, REVIEW];
    const rank = { urgent: 0, high: 1, medium: 2, low: 3 };
    return all.sort((a, b) => rank[a.row.priority] - rank[b.row.priority]);
  })();
  /** Where a row leads: a Home item of its own, else the same item in its project's Inbox. */
  const target = (each) => (each === QUESTION ? ["home-inbox", QUESTION.state] : each.state ? ["inbox", each.state] : undefined);

  const { FOUND, NONE, matches, typed } = INBOX.search;
  function list(opened, state) {
    if (state === "Search matches nothing") return INBOX.noFind();
    if (state === "Search") return rows(ITEMS.filter(matches).map((each) => row(ROW_TITLE(each), { to: target(each) })).join(""));
    const factory = `<p class="fx-igroup">Factory</p>${rows(row(FACTORY.row, { opened: opened === FACTORY, to: ["home-inbox", FACTORY.state] }))}`;
    const others = PROJECT_ROWS.map((each) => row(ROW_TITLE(each), { opened: opened === each, to: target(each) })).join("");
    return `${rows(INBOX.problemRow("atlas", PROBLEM, "2 more in the project") + INBOX.problemRow("ledger", DIFFER, "1 more in the project", { look: "warning", state: DIFFER_STATE }))}<div class="stack" style="gap:4px">${factory}</div>${rows(others)}`;
  }

  const OPENS = { "Every project": [FACTORY, {}], "Factory problem": [FACTORY, {}], "A project's item": [QUESTION, {}], "Read-only project": [QUESTION, { readOnly: true }], "Views sheet": [FACTORY, {}], Search: [FACTORY, {}], "Search matches nothing": [FACTORY, {}] };
  const countsOf = (state) => ({ Search: FOUND, "Search matches nothing": NONE })[state] ?? COUNTS;
  const LIST_STATES = ["Empty", "Loading", "Error"];

  function desktop(state) {
    const head = INBOX.head(typed(state));
    if (state === "Empty") return page(`${pageHead("Inbox")}<div class="fx-iwhole">${empty("coffee", "Nothing in your inbox", "You're free!", "page")}</div>`);
    if (LIST_STATES.includes(state)) {
      const body = state === "Loading" ? loading("Loading the inbox…") : errorBox("Could not load the inbox: the API did not answer.");
      return page(`<div class="fx-inbox"><div class="side">${INBOX.side({ dash: true })}</div>${head}<section class="items">${body}</section><div class="pane"></div></div>`);
    }
    const [opened, o] = OPENS[state];
    const pane = INBOX.pane(opened, { keys: true, ...o });
    return page(`<div class="fx-inbox"><div class="side">${INBOX.side({ counts: countsOf(state) })}</div>${head}<section class="items" aria-label="Inbox items">${list(opened, state)}</section><div class="pane">${pane}</div></div>`);
  }

  function phoneList(state) {
    const head = `<h2 style="font-size:24px;line-height:32px">Inbox</h2>`;
    if (state === "Empty") return head + empty("coffee", "Nothing in your inbox", "You're free!", "section");
    if (state === "Loading") return head + loading("Loading the inbox…");
    if (state === "Error") return head + errorBox("Could not load the inbox: the API did not answer.");
    if (state === "Search matches nothing") return head + INBOX.bar("All", 0, "inbox", typed(state)) + INBOX.noFind();
    if (state === "Search") return head + INBOX.bar("All", FOUND.All, "inbox", typed(state)) + INBOX.phoneRows(ITEMS.filter(matches).map((each) => ({ r: ROW_TITLE(each), to: target(each) })));
    const problemOf = (project, title, more, look, to) => `<div class="it"${go("project-home", to)}>${INBOX.tile(look)}<span class="x"><b>${INBOX.code(title)}</b><span class="cap" style="font-size:13px">${more} more in the project</span><span class="sub">${tag(project, true)}<span>Project problem</span><span>5 min</span></span></span></div>`;
    const problems = problemOf("atlas", PROBLEM, 2, "error", "Several problems") + problemOf("ledger", DIFFER, 1, "warning", DIFFER_STATE);
    const factory = `<p class="fx-igroup" style="padding:0">Factory</p>${INBOX.phoneRows([{ r: FACTORY.row, to: ["home-inbox", FACTORY.state] }])}`;
    const entries = PROJECT_ROWS.map((each) => ({ r: ROW_TITLE(each), to: target(each) }));
    const sheetOpen = state === "Views sheet" ? INBOX.viewSheet(COUNTS) : "";
    return head + INBOX.bar("All", COUNTS.All, "inbox") + `<div class="fx-list">${problems}</div>` + factory + INBOX.phoneRows(entries) + sheetOpen;
  }
  const onList = (state) => state === "Every project" || state === "Views sheet" || typed(state) !== "" || LIST_STATES.includes(state);

  function phone(state) {
    if (onList(state)) return phoneList(state);
    const [opened, o] = OPENS[state];
    return INBOX.pane(opened, { phone: true, ...o });
  }

  screen({
    id: "home-inbox",
    area: "Home",
    name: "Home: Inbox",
    frame: "home",
    tab: "Inbox",
    note: "Every project's inbox in one place, each item tagged with its project. A project with a problem is a row, which opens the project; then the factory's problems and the items.",
    states: ["Every project", "Factory problem", "A project's item", "Read-only project", "Views sheet", "Search", "Search matches nothing", "Empty", "Loading", "Error"],
    desktop,
    phone,
    narrow: (state) => (onList(state) ? {} : { back: true, title: "Inbox", line: "Home" }),
  });
})();
