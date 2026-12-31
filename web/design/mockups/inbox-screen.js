// Inbox: a project's Inbox tab (web/src/routes/inbox.tsx, components/inbox/inbox.tsx): its sidebar (Show, Sort by,
// Include), the list, and the opened item's pane beside it; in the narrow layout the list, and each item its own page.
(() => {
  const { ITEMS, row, rows, tile, code, LOOKS } = INBOX;
  const FILTERS = [["All", "inbox"], ["Needs human action", "needsHuman"], ["Needs instruction", "question"], ["Reviews", "pr"], ["Errors", "failed"], ["Warnings", "error"], ["Info", "info"]];
  const COUNTS = { All: 16, "Needs human action": 3, "Needs instruction": 4, Reviews: 1, Errors: 1, Warnings: 3, Info: 4 };
  const EMPTIED = { ...COUNTS, All: 15, Reviews: 0 };

  /** `InboxSideNav`: Show (each filter and its count), Sort by, Include (the Resolved switch). */
  INBOX.side = ({ show = "All", counts = COUNTS, resolved = false, dash = false } = {}) => {
    const item = (label, name, count, current) =>
      `<li><a href="#" class="sub"${current ? ' aria-current="page"' : ""}>${name ? icon(name) : ""}${label}${count === undefined ? "" : `<b>${dash ? "–" : count}</b>`}</a></li>`;
    const group = (title, items) => `<div role="group"><h5>${icon("navGroup")}${title}</h5><ul>${items}</ul></div>`;
    const showItems = FILTERS.map(([label, name]) => item(label, name, counts[label], label === show)).join("");
    const sortItems = item("Priority", "", undefined, true) + item("Newest", "", undefined, false);
    const include = `<li><a href="#" class="sub">${toggle("Resolved", "", resolved)}</a></li>`;
    return `<nav class="fx-side" aria-label="Inbox">${group("Show", showItems)}${group("Sort by", sortItems)}${group("Include", include)}</nav>`;
  };

  /** What a search for `login` leaves: its rows and every filter's count follow it. */
  const QUERY = "login";
  const NOTHING = "kafka";
  const NONE = Object.fromEntries(FILTERS.map(([label]) => [label, 0]));
  const FOUND = { ...NONE, All: 2, "Needs instruction": 2 };
  const matches = (each) => INBOX.rowOf(each).title.toLowerCase().includes(QUERY);
  const typed = (state) => (state === "Search" ? QUERY : state === "Search matches nothing" ? NOTHING : "");
  /** The next rows on their way, as the list's end comes into view. */
  const MORE = `<div class="row" style="justify-content:center">${loading("Loading more…")}</div>`;
  INBOX.noFind = () => noMatch(`No item matches "${NOTHING}"`);
  INBOX.search = { QUERY, NOTHING, NONE, FOUND, matches, typed };

  /** The title's row: the title, and the search at its right end. */
  INBOX.head = (query = "") => `<div class="head fx-ihead">${pageHead("Inbox")}${searchField("Search the inbox", "Key or title", query)}</div>`;

  /** The list with `opened` open; each row opens its own state. */
  const itemList = (opened, { resolved = false, find = false } = {}) => {
    const open = ITEMS.filter((each) => !find || matches(each)).map((each) => row(INBOX.rowOf(each), { opened: each.state === opened, to: ["inbox", each.state] })).join("");
    const done = resolved ? RESOLVED.map((r) => row({ ...r, resolved: true }, { opened: r.state === opened })).join("") : "";
    return rows(open + done);
  };
  /** Resolved on: the resolved items, dimmed, below the open ones. */
  const RESOLVED = [
    { state: "Resolved shown", key: "#214", look: "prs_ready", title: "Retry flaky checks once", ask: "PR #412 waits for your review", priority: "medium", age: "1 d" },
    { key: "#210", look: "action", title: "Tidy the header", ask: "Pick the header's height on a phone", priority: "low", age: "2 d" },
  ];
  const resolvedItem = {
    state: "Resolved shown",
    row: RESOLVED[0],
    pane: { title: "Retry flaky checks once: review PR #412", run: { status: "passed", text: "merged" }, prs: [[412, "merged"]], card: () => "" },
  };

  /** A long answer: the field holds 3,962 characters, the counter showing from 90 % of the 4,000. */
  const LONG = "Google first. Use the same session code GitHub's sign-in uses, so a person who signs in with either lands on one account when the emails match. Keep the provider list in the settings, not in code. Write the callback route under /auth/google, add its client id and secret to the settings' secrets, and show the second button under GitHub's on the sign-in page, in the same size…";

  /** The answers a run's question offers, one click each. */
  const LOGIN_OPTIONS = [
    ["Google first", "Most of the sign-ups we saw use it.", true],
    ["GitLab first", "What two teams asked for."],
  ];

  /** What each state opens, and how: { item, o } (o the pane's options), or { list } for a list-level state. */
  const VARIANTS = {
    Inbox: { item: ITEMS[0] },
    "Views sheet": { item: ITEMS[0], sheet: true },
    "Question with options": { item: INBOX.item("Needs instruction"), o: { options: LOGIN_OPTIONS } },
    "Options past the limit": { item: INBOX.item("Needs instruction"), o: { options: LOGIN_OPTIONS, optionsLong: true, note: { value: LONG, count: "3,962" } } },
    "Stop form open": { item: INBOX.item("Needs human action"), o: { stopping: true } },
    "Human task, Drop open": { item: INBOX.item("Human task"), o: { dropping: true } },
    "Answer near the limit": { item: INBOX.item("Needs instruction"), o: { note: { value: LONG, count: "3,962" } } },
    "Answer past the limit": { item: INBOX.item("Needs instruction"), o: { note: { value: `${LONG} Then rerun the sign-in tests on both providers and…`, count: "4,312", over: true } } },
    "Resolved shown": { item: resolvedItem, o: { resolved: true }, resolved: true },
    "Loading more": { item: ITEMS[0], more: true },
    Search: { item: ITEMS[0], find: true },
    "Search matches nothing": { item: ITEMS[0], none: true },
    "Read-only viewer": { item: INBOX.item("Needs instruction"), o: { readOnly: true } },
  };
  const LIST_STATES = ["Filter matches nothing", "Empty", "Loading", "Error"];
  const variant = (state) => VARIANTS[state] ?? { item: INBOX.item(state) };

  function listOnly(state) {
    if (state === "Loading") return { side: INBOX.side({ dash: true }), list: loading("Loading the inbox…") };
    if (state === "Error") return { side: INBOX.side({ dash: true }), list: errorBox("Could not load the inbox: the API did not answer.") };
    return { side: INBOX.side({ show: "Reviews", counts: EMPTIED }), list: noMatch("No reviews") };
  }

  function desktop(state) {
    const head = INBOX.head(typed(state));
    if (state === "Empty") return page(`${pageHead("Inbox")}<div class="fx-iwhole">${empty("coffee", "Nothing in your inbox", "You're free!", "page")}</div>`);
    if (LIST_STATES.includes(state)) {
      const { side, list: body } = listOnly(state);
      return page(`<div class="fx-inbox"><div class="side">${side}</div>${head}<section class="items" aria-label="Inbox items">${body}</section><div class="pane"></div></div>`);
    }
    const v = variant(state);
    const pane = INBOX.pane(v.item, { keys: true, ...v.o });
    const grid = `<div class="fx-inbox"><div class="side">${INBOX.side({ resolved: v.resolved, counts: v.find ? FOUND : v.none ? NONE : COUNTS })}</div>${head}<section class="items" aria-label="Inbox items">${v.none ? INBOX.noFind() : itemList(v.item.state, v)}${v.more ? MORE : ""}</section><div class="pane">${pane}</div></div>`;
    return page(grid);
  }

  /** The narrow list: a card of rows, each its icon, title, what it asks, then its need, priority and age. */
  INBOX.phoneRows = (entries) => {
    const one = ({ r, to }) => {
      const high = r.priority === "urgent" || r.priority === "high";
      const sub = `${r.project ? tag(r.project, true) : ""}<span>${LOOKS[r.look].label}</span>${r.priority ? `<span style="font-family:var(--font-mono)${high ? ";font-weight:600;color:var(--status-failed)" : ""}">${r.priority}</span>` : ""}<span>${r.age}</span>`;
      return `<div class="it"${to ? go(...to) : ""}>${tile(r.look)}<span class="x"><b${r.quiet ? ' style="font-weight:500;color:var(--ink-muted)"' : ""}>${code(r.title)}</b><span class="cap" style="font-size:13px;line-height:18px">${code(r.ask)}</span><span class="sub">${sub}</span></span></div>`;
    };
    return `<div class="fx-list">${entries.map(one).join("")}</div>`;
  };

  /** `SideNavSheet`'s button, under the title, and the sheet it opens. */
  INBOX.viewButton = (label = "All", count = COUNTS.All, name = "inbox") => btn(`${label} ${mono(`<b>${count}</b>`)}`, { icon: name, after: "picker", size: "lg" });
  /** The narrow list's bar: the views' button, and the search's, which opens the field under them. */
  INBOX.bar = (label, count, name, query = "") =>
    `<div class="fx-ibar">${INBOX.viewButton(label, count, name)}<button class="fx-btn lg find" aria-label="Search the inbox" aria-expanded="${query !== ""}">${icon("search")}</button></div>${query ? searchField("Search the inbox", "Key or title", query) : ""}`;
  INBOX.viewSheet = (counts = COUNTS) =>
    sheet([{ title: "Show" }, ...FILTERS.map(([label, name]) => ({ row: [name, label, counts[label]], current: label === "All" })), { title: "Sort by" }, { row: ["queue", "Priority"], current: true }, { row: ["time", "Newest"] }, { title: "Include" }, { html: `<div class="it">${toggle("Resolved", "", false)}</div>` }], "Inbox");

  function phoneList(state) {
    const head = `<h2 style="font-size:24px;line-height:32px">Inbox</h2>`;
    if (state === "Empty") return head + empty("coffee", "Nothing in your inbox", "You're free!", "section");
    if (state === "Loading") return head + loading("Loading the inbox…");
    if (state === "Error") return head + errorBox("Could not load the inbox: the API did not answer.");
    if (state === "Filter matches nothing") return head + INBOX.bar("Reviews", 0, "pr") + noMatch("No reviews");
    if (state === "Search matches nothing") return head + INBOX.bar("All", 0, "inbox", NOTHING) + INBOX.noFind();
    const find = state === "Search";
    const entries = ITEMS.filter((each) => !find || matches(each)).map((each) => ({ r: INBOX.rowOf(each), to: ["inbox", each.state] }));
    return head + INBOX.bar("All", find ? FOUND.All : COUNTS.All, "inbox", typed(state)) + INBOX.phoneRows(entries) + (state === "Loading more" ? MORE : "") + (state === "Views sheet" ? INBOX.viewSheet() : "");
  }
  const onList = (state) => state === "Inbox" || state === "Views sheet" || state === "Loading more" || typed(state) !== "" || LIST_STATES.includes(state);

  function phone(state) {
    if (onList(state)) return phoneList(state);
    const v = variant(state);
    return INBOX.pane(v.item, { phone: true, ...v.o });
  }

  screen({
    id: "inbox",
    area: "Inbox",
    name: "Inbox",
    tab: "Inbox",
    note: "Everything open in the project that waits on you or tells you something, one row per task. Open an item to act on it; it leaves once what it asked for is done.",
    states: ["Inbox", ...ITEMS.map((each) => each.state), "Question with options", "Options past the limit", "Stop form open", "Human task, Drop open", "Answer near the limit", "Answer past the limit", "Resolved shown", "Read-only viewer", "Views sheet", "Loading more", "Search", "Search matches nothing", "Filter matches nothing", "Empty", "Loading", "Error"],
    desktop,
    phone,
    narrow: (state) => (onList(state) ? {} : { back: true, title: "Inbox", line: DATA.project }),
  });
})();
