// Home and Projects' shared pieces (web/src/components/home/, projects/): Needs you's rows, a project's card and its
// switcher row, the 7-day merged line, a project page's banners. One global, HOME_PARTS, read by home.js,
// home-project.js, projects.js and projects-new.js; css/home.css draws them.
const HOME_PARTS = (() => {
  /** The projects as their cards show them: 7 days of merges, the last one; `harbor` is paused. */
  const PROJECTS = [
    { name: "atlas", repo: "acme/atlas", state: "Active", needsYou: 4, running: 2, next: 2, merged: [1, 0, 2, 1, 0, 2, 1], last: "2 h ago", failed: 1, cost: "$38.40" },
    { name: "ledger", repo: "acme/ledger", state: "Active", needsYou: 2, running: 1, next: 1, merged: [0, 1, 0, 0, 1, 0, 1], last: "yesterday", failed: 0, cost: "$12.10" },
    { name: "harbor", repo: "acme/harbor", state: "Paused", needsYou: 0, running: 0, next: 3, merged: [1, 0, 0, 0, 0, 0, 0], last: "6 days ago", failed: 0, cost: "$2.75" },
    { name: "widgets", repo: "acme/widgets", state: "Onboarding", needsYou: 0, running: 0, next: 0, merged: [0, 0, 0, 0, 0, 0, 0], failed: 0, cost: "$0.00" },
  ];

  /** The factory project: in the switcher and on Projects, never a card on Home. */
  const FACTORY = { name: "factory", about: "The factory's own work: its upkeep and its reports", state: "Built in", needsYou: 0, running: 1, next: 0, merged: [0, 1, 0, 0, 0, 1, 0], last: "3 days ago", failed: 0, cost: "$6.20" };

  /** What waits on a person, by priority (`needs-you.tsx`); `chat` rows are the chats whose turn it is, after them. */
  const NEEDS = [
    { tile: "waiting", icon: "needsHuman", title: "Add the deploy key to the repository's secrets", need: "Needs human action", ask: "Create the key, then add it as DEPLOY_KEY.", project: "atlas", key: "#240", priority: "high", age: "22 min ago", unread: true },
    { tile: "waiting", icon: "gate", title: "Retry failed webhook deliveries with backoff", need: "Gate", ask: "Review: the retry budget is per delivery, not per hook.", project: "atlas", key: "#228", priority: "high", age: "38 min ago", unread: true },
    { tile: "waiting", icon: "question", title: "Fix the flaky login test", need: "Needs instruction", ask: "Failed 3 times at Checks: retry, or say what to change.", project: "atlas", key: "#224", priority: "urgent", age: "2 h ago" },
    { tile: "pr", icon: "pr", title: "Export the ledger to CSV", need: "Review", ask: "PR #88 waits for your review", project: "ledger", key: "#57", priority: "medium", age: "3 h ago" },
    { tile: "sage", icon: "planned", title: "Cache the repository list so the picker opens at once", need: "Idea", ask: "a run filed it", project: "atlas", key: "#233", priority: "low", age: "5 h ago" },
    { tile: "waiting", icon: "ai", title: "Rename the queue states", need: "Your turn", ask: "1.1 Should Blocked become Waiting? Recommended: yes.", project: "atlas", age: "2 h ago", chat: true, unread: true },
  ];

  const HIGH = new Set(["urgent", "high"]);
  /** One row of Needs you: a project's inbox item opens it in the inbox, a chat its chat. */
  function needsRow(r, across) {
    const to = r.chat ? go("chat") : go(across ? "home-inbox" : "inbox");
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
    `<p class="fx-load"><b class="${p.needsYou ? "on" : ""}">${p.needsYou}</b> <span class="${p.needsYou ? "on" : ""}">need you</span> · ${p.running} running · ${p.next} next</p>`;
  const merged = (p) => `<p class="fx-merged-l">${mline(p.merged)}<span>${total(p)} merged this week${p.last ? ` · last ${p.last}` : ""}</span></p>`;

  /** Home's card of a project: the whole card is its link. */
  const projCard = (p) =>
    `<div class="fx-proj"${go("project-home", p.state === "Paused" ? "Paused" : undefined)}><span class="top"><span class="name"><b>${p.name}</b>${paused(p)}</span><span class="arrow" aria-hidden="true">→</span></span>${load(p)}${merged(p)}</div>`;
  /** The switcher's row of a project: the same summary, compact. */
  const projRow = (p, current) =>
    `<div class="fx-prow"${current ? ' aria-current="true"' : ""}${go("project-home")}><span class="name"><b>${p.name}</b>${paused(p)}</span>${load(p)}${merged(p)}</div>`;

  /** A project page's banner (`Callout banner`), its action at the right. */
  const banner = (tone, name, html, action = "") => `<div class="fx-callout fx-banner ${tone === "neutral" ? "" : tone}" role="status">${icon(name)}<span>${html}</span>${action}</div>`;
  const BANNERS = {
    public: banner("neutral", "makePublic", "<b>Public view, read only.</b> Sign in to interact.", `<a href="#"${go("login")}>Sign in</a>`),
    viewer: banner("neutral", "user", "<b>Read only.</b> You can view this project. Your access comes from GitHub: write access to its repository lets you act here."),
    paused: banner("neutral", "held", `Paused. No new tasks start in ${DATA.project}; runs in progress continue.`, btn("Resume", { size: "sm", icon: "start" })),
    noRunner: banner("error", "error", "No runner connected: nothing in this project runs until a machine joins its pool.", btn("Connect a runner", { size: "sm", icon: "settings", to: ["settings"] })),
    misconfigured: banner("error", "error", "Runner pool <code>docker</code> paused until its runner is set up: runner <code>studio-mac</code>: harness codex needs CODEX_API_KEY, which is not set there: run <code>fact runner configure</code> on the machine, or on GitHub runners, set it in the repository's Actions secrets", btn("Resume", { size: "sm", icon: "start" })),
    codeError: banner("error", "error", "Runner pool <code>docker</code> paused by an error in a workflow's code: .fact/workflows/standard.py, line 41: TypeError: Workflow.gate() got an unexpected keyword argument 'level'", split("Fix with AI", { variant: "destructive", size: "sm", to: ["chat"] }) + btn("Resume", { size: "sm", icon: "start" })),
    budget: banner("attention", "held", "Daily budget of $40.00 reached ($41.12 spent today): no new task starts and runs in progress hold at their next runner step until 00:00 UTC.", btn("Lift for today", { size: "sm", icon: "start" })),
  };

  /**
   * The project switcher open (`project-switcher.tsx`): a search, Home with every project's count, each project as its
   * card shows it (on the tab you are on), All projects. Wide, a popover under the header's name; narrow, a sheet.
   */
  function switcherMenu(current) {
    const count = (n) => (n ? `<span class="fx-ncount">${n}</span>` : "");
    const all = PROJECTS.reduce((sum, p) => sum + p.needsYou, 0);
    const home = `<div class="item home${current ? "" : " active"}"${go("home")}><span class="what"><b>Home</b><span class="sub">Your inbox across projects</span></span>${count(all)}</div>`;
    const rows = [...PROJECTS, FACTORY].map((p) => projRow(p, p.name === current)).join("");
    const foot = `<div class="foot"><div class="item"${go("projects")}>All projects →</div></div>`;
    return `<div class="fx-popover fx-menu fx-switch-menu">${field("Find a project…", { size: "sm" })}${home}<div class="sep"></div>${rows}${foot}</div>`;
  }
  const switcherFloat = (current) => `<div class="mk-float" style="top:48px;left:64px">${switcherMenu(current)}</div>`;
  /** On a narrow window the same menu fills a bottom sheet. */
  const switcherSheet = (current) => sheet([{ html: switcherMenu(current).replace("fx-popover fx-menu fx-switch-menu", "fx-menu fx-switch-menu fx-in-sheet") }], "Go to");

  /** A page that fills the window up to its width, as the app's `Page` does (a flex item with auto margins shrinks). */
  const fill = (html, width) => page(html, width).replace('class="fx-page"', 'class="fx-page fx-fill"');

  return { FACTORY, fill, switcherMenu, switcherFloat, switcherSheet, PROJECTS, NEEDS, needsRow, needsList, hsec, mline, total, projCard, projRow, banner, BANNERS };
})();
