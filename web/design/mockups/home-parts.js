// Home and Projects' shared pieces (web/src/components/home/, projects/): Needs you's rows, a project's card and its
// switcher row, the 7-day merged line, a project page's banners. One global, HOME_PARTS, read by home.js,
// home-project.js, projects.js and projects-new.js; css/home.css draws them.
const HOME_PARTS = (() => {
  /** The projects as their cards show them: 7 days of merges, the last one; `harbor` is paused. */
  const PROJECTS = [
    { name: "atlas", repo: "acme/atlas", state: "Active", needsYou: 4, running: 2, next: 2, merged: [1, 0, 2, 1, 0, 2, 1], last: "2 h ago", cost: "$38.40" },
    { name: "ledger", repo: "acme/ledger", state: "Active", needsYou: 2, running: 0, paused: 1, next: 1, merged: [0, 1, 0, 0, 1, 0, 1], last: "yesterday", cost: "$12.10 +?" },
    { name: "harbor", repo: "acme/harbor", state: "Paused", needsYou: 0, running: 0, next: 3, merged: [1, 0, 0, 0, 0, 0, 0], last: "6 days ago", cost: "$2.75" },
    { name: "widgets", repo: "acme/widgets", state: "Onboarding", needsYou: 0, running: 0, next: 0, merged: [0, 0, 0, 0, 0, 0, 0], cost: "$0.00" },
  ];

  /** What waits on a person, by priority (`needs-you.tsx`): a project's problem first, one row per project; `chat` rows are the chats whose turn it is, after them. */
  const NEEDS = [
    { tile: "failed", icon: "error", title: "Runner not set up: <code>studio-mac</code>, pool <code>docker</code>", need: "Project problem", ask: "2 more in the project", project: "atlas", age: "5 min ago", unread: true, problem: "Several problems" },
    { tile: "waiting", icon: "error", title: "Machines of pool <code>docker</code> sign in differently: <code>studio-mac</code> lacks Codex. Run <code>fact runner configure</code> there: until then, no run that needs it goes to this pool.", need: "Project problem", ask: "1 more in the project", project: "ledger", age: "12 min ago", unread: true, problem: "Machines sign in differently" },
    { tile: "waiting", icon: "needsHuman", title: "Add the deploy key to the repository's secrets", need: "Needs human action", ask: "Create the key, then add it as DEPLOY_KEY.", project: "atlas", key: "#240", priority: "high", age: "22 min ago", unread: true },
    { tile: "waiting", icon: "gate", title: "Retry failed webhook deliveries with backoff", need: "Gate", ask: "Review: the retry budget is per delivery, not per hook.", project: "atlas", key: "#228", priority: "high", age: "38 min ago", unread: true },
    { tile: "waiting", icon: "question", title: "Fix the flaky login test", need: "Needs instruction", ask: "Failed 3 times at Checks: retry, or say what to change.", project: "atlas", key: "#224", priority: "urgent", age: "2 h ago" },
    { tile: "pr", icon: "pr", title: "Export the ledger to CSV", need: "Review", ask: "PR #88 waits for your review", project: "ledger", key: "#57", priority: "medium", age: "3 h ago" },
    { tile: "sage", icon: "planned", title: "Cache the repository list so the picker opens at once", need: "Idea", ask: "a run filed it", project: "atlas", key: "#233", priority: "low", age: "5 h ago" },
    { tile: "waiting", icon: "ai", title: "Rename the queue states", need: "Your turn", ask: "Should Blocked become Waiting?", project: "atlas", age: "2 h ago", chat: true, unread: true },
  ];

  const HIGH = new Set(["urgent", "high"]);
  /** One row of Needs you: a project's inbox item opens it in the inbox, a chat its chat, a problem its project. */
  function needsRow(r, across) {
    const to = r.chat ? go("chat") : r.problem ? go("project-home", r.problem) : go(across ? "home-inbox" : "inbox");
    const chipLine = (across ? `<span class="fx-pchip">${r.project}</span>` : "") + (r.key ? `<span class="key">${r.key}</span>` : "");
    const pri = r.priority ? `<span class="p ${HIGH.has(r.priority) ? "hi" : ""}">${r.priority}</span>` : "";
    return `<div class="fx-nrow"${to}><span class="fx-ntile ${r.tile}">${icon(r.icon)}</span><span class="x"><span class="t ${r.unread ? "unread" : ""}">${r.title}</span><span class="l"><b>${r.need}</b> · ${r.ask}</span><span class="k">${chipLine}</span></span><span class="r">${pri}<span>${r.age}</span></span></div>`;
  }
  /** The card of Needs you's first rows, and its line of how many more. */
  const needsList = (rows, across, more = "") => `<div class="fx-nlist">${rows.map((r) => needsRow(r, across)).join("")}${more}</div>`;

  /** A Home section whose heading, with its count, opens the page that has all of it (`HomeSection`). */
  function hsec(title, count, to, body) {
    const n = count === null ? "" : ` <b>${count}</b>`;
    const link = to ? `${go(...to)}` : "";
    return `<section class="fx-hsec"><h2${link}>${title}${n}${to ? icon("more") : ""}</h2>${body}</section>`;
  }

  /** The 7-day merged line: one bar a day, the numbers said beside it. */
  function mline(days) {
    const peak = Math.max(1, ...days);
    return `<span class="fx-mline" aria-hidden="true">${days.map((n) => (n ? `<i style="height:${Math.max(20, (n / peak) * 100)}%"></i>` : '<i class="z"></i>')).join("")}</span>`;
  }
  const total = (p) => p.merged.reduce((a, b) => a + b, 0);
  const paused = (p) => (p.state === "Paused" ? '<span class="fx-paused">paused</span>' : "");
  const load = (p) =>
    `<p class="fx-load"><b class="${p.needsYou ? "on" : ""}">${p.needsYou}</b> <span class="${p.needsYou ? "on" : ""}">need you</span> · ${p.running} running${p.paused ? ` · ${p.paused} paused` : ""} · ${p.next} next</p>`;
  const merged = (p) => `<p class="fx-merged-l">${mline(p.merged)}<span>${total(p)} merged this week${p.last ? ` · last ${p.last}` : ""}</span></p>`;

  const STATUS = { Active: "passed", Onboarding: "running", Paused: "waiting" };
  /** Where a card or a row of a project leads: its Home, or its setup until it is live. */
  const projLink = (p) => (p.state === "Onboarding" ? go("onboarding") : go("project-home", p.state === "Paused" ? "Paused" : undefined));
  /** The merged PRs, when the last one merged, and the cost at the right. */
  const week = (p) => `<span class="week">${mline(p.merged)}<span>${total(p)} merged${p.last ? ` · ${p.last}` : ""}</span><span class="cost">${p.cost}</span></span>`;
  /** What every overview of a project shows, in three lines; an onboarding project has its repository alone. */
  const summaryLines = (p, end = "") =>
    `<span class="top"><span class="name"><b>${p.name}</b></span><span class="state">${dot(STATUS[p.state])}${p.state}</span>${end}</span>${p.state === "Onboarding" ? `<code>${p.repo}</code>` : `${load(p)}${week(p)}`}`;

  /** Home's card of a project: the whole card is its link. */
  const projCard = (p) => `<div class="fx-proj"${projLink(p)}>${summaryLines(p, '<span class="arrow" aria-hidden="true">→</span>')}</div>`;
  /** The projects on a narrow window, on Home and on Projects: one list, each row its link. */
  const projList = (projects) => `<div class="fx-list">${projects.map((p) => `<div class="fx-projrow"${projLink(p)}>${summaryLines(p)}</div>`).join("")}</div>`;
  /** The switcher's row of a project: the same summary, compact. */
  const projRow = (p, current) =>
    `<div class="fx-prow"${current ? ' aria-current="true"' : ""}${go("project-home")}><span class="name"><b>${p.name}</b>${paused(p)}</span>${load(p)}${merged(p)}</div>`;

  /** A project page's banner (`Callout banner`), its action at the right. */
  const banner = (tone, name, html, action = "") => `<div class="fx-callout fx-banner ${tone === "neutral" ? "" : tone}" role="status"><span class="grow">${icon(name)}<span>${html}</span></span>${action}</div>`;
  const BANNERS = {
    public: banner("neutral", "makePublic", "<b>Public view, read only.</b> Sign in to interact.", `<a href="#"${go("login")}>Sign in</a>`),
    viewer: banner("neutral", "user", "<b>Read only.</b> You can view this project. Your access comes from GitHub: write access to its repository lets you act here."),
  };

  /**
   * The project switcher open (`project-switcher.tsx`): a search, Home with every project's count, each project as its
   * card shows it (on the tab you are on), All projects. Wide, a popover under the header's name; narrow, a sheet.
   */
  function switcherMenu(current) {
    const count = (n) => (n ? `<span class="fx-ncount">${n}</span>` : "");
    const all = PROJECTS.reduce((sum, p) => sum + p.needsYou, 0);
    const home = `<div class="item home${current ? "" : " active"}"${go("home")}><span class="what"><b>Home</b><span class="sub">Your inbox across projects</span></span>${count(all)}</div>`;
    const rows = PROJECTS.map((p) => projRow(p, p.name === current)).join("");
    const foot = `<div class="foot"><div class="item"${go("projects")}>All projects →</div></div>`;
    return `<div class="fx-popover fx-menu fx-switch-menu">${field("Find a project…", { size: "sm" })}${home}<div class="sep"></div>${rows}${foot}</div>`;
  }
  const switcherFloat = (current) => `<div class="mk-float" style="top:48px;left:64px">${switcherMenu(current)}</div>`;
  /** On a narrow window the same menu fills a bottom sheet. */
  const switcherSheet = (current) => sheet([{ html: switcherMenu(current).replace("fx-popover fx-menu fx-switch-menu", "fx-menu fx-switch-menu fx-in-sheet") }], "Go to");

  /** A page that fills the window up to its width, as the app's `Page` does (a flex item with auto margins shrinks). */
  const fill = (html, width) => page(html, width).replace('class="fx-page"', 'class="fx-page fx-fill"');

  return { fill, switcherMenu, switcherFloat, switcherSheet, STATUS, PROJECTS, NEEDS, needsRow, needsList, hsec, mline, total, projLink, projCard, projList, projRow, banner, BANNERS };
})();
