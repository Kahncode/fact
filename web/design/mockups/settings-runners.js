// Settings: the Runners section, a project admin's (web/src/components/runners/runners-section.tsx, pool-card.tsx,
// runner-table.tsx, reconnect-runner.tsx): one card per pool, its priority and cap, its status line, Pause or Resume, Connect a runner, and a
// row per runner and per token waiting to connect.
(() => {
  const P = SETTINGS_PARTS;
  const SINCE = "Dec 23, 2026, 10:42:05 AM";
  const run = (id, title) => `<li><a class="fx-link-mono" href="#"${go("run")}>${id.slice(0, 8)}</a> ${title}</li>`;
  /** atlas's runners: [machine, name, runs as, slots, free, shared, runs, last seen, version, state, status, how each harness signs in]. */
  const RUNNERS = {
    mbp: ["ada-mbp", "Runner 1", "Docker", 2, 1, false, [run("run_01JF3Q8Z", "Wire the settings form to the API")], "12 s ago", "0.28.3", "Connected", "passed", ["Claude Code: subscription"]],
    build: ["build-01", "Runner 2", "Docker", 4, 3, true, [run("run_01JF3K7P", "Show merged PRs per day on Insights")], "8 s ago", "0.28.3", "Connected", "passed", ["Claude Code: api key", "Codex: api key"]],
    studio: ["studio-mac", "Runner 3", "Local", 2, 2, false, [], "30 s ago", "0.28.1", "Connected", "passed", ["Claude Code: api key", "Codex: missing"]],
    ci: ["ci-box", "Runner 4", "Docker", 2, 2, false, [], "5 s ago", "0.28.3", "Docker is not running", "waiting", ["Claude Code: api key"]],
    fresh: ["new-pc", "Runner 7", "Docker", 2, 0, false, [], "4 s ago", "0.28.3", "Loading the project", "running", ["Claude Code: api key"]],
    broke: ["full-disk", "Runner 8", "Docker", 2, 0, false, [], "9 s ago", "0.28.3", "it could not get the atlas project running, and tries again shortly: no space left on device", "failed", ["Claude Code: api key"]],
    old: ["old-laptop", "Runner 5", "Docker", 2, 0, false, [], "3 days ago", "0.27.4", "Disconnected", "queued", ["Claude Code: subscription"]],
  };
  const TOKEN = "Runner 6";
  const isMissing = (signIn) => signIn.endsWith(": missing");
  const signInList = (signIns) => `<ul class="fx-held-runs">${signIns.map((s) => `<li>${isMissing(s) ? chip("waiting", s) : s}</li>`).join("")}</ul>`;

  /** A runner as a row shows it. A quiet project's runners are not asked to serve it, so they are idle, not gone. */
  const shownRunner = (key, o) => (o.quiet ? RUNNERS[key].map((v, i) => ({ 4: 2, 6: [], 7: "3 days ago", 9: "Idle", 10: "queued" })[i] ?? v) : RUNNERS[key]);

  function tableRow(key, o) {
    const [machine, name, as, slots, free, shared, runs, seen, version, state, status, signIns] = shownRunner(key, o);
    const off = state === "Disconnected";
    const who = off ? `<button class="fx-btn link" style="height:auto;padding:0;font-family:var(--font-mono)">${machine}</button>` : mono(machine);
    const slotText = (off ? String(slots) : `${slots} · ${free} free`) + (shared ? `<div class="fx-help">shared with other projects</div>` : "");
    const held = runs.length ? `<ul class="fx-held-runs">${runs.join("")}</ul>` : P.unset;
    const remove = btn("", { variant: "ghost", size: "icon-sm", icon: "delete", aria: `Remove ${machine}`, pending: o.removing === key });
    const action = `<div class="stack" style="gap:4px;align-items:flex-end">${remove}${o.removeError === key ? actionError("Could not do it: the API did not answer.") : ""}</div>`;
    const about = `${name} · ${version} · seen ${seen}`;
    return { cells: [`<div class="fx-runner">${who}<small>${about}</small></div>`, as, slotText, held, signInList(signIns), chip(status, state), action], to: off ? ["settings-runners", "Reconnect a runner"] : undefined };
  }
  const tokenRow = { cells: [`<button class="fx-btn link" style="height:auto;padding:0">${TOKEN}</button>`, P.unset, P.unset, P.unset, P.unset, chip("queued", "Waiting to connect"), `<div style="text-align:right">${btn("", { variant: "ghost", size: "icon-sm", icon: "close", aria: `Cancel ${TOKEN}` })}</div>`], to: ["settings-connect", "Replacing a token"] };

  function listRow(key, o) {
    const [machine, name, as, slots, free, , runs, seen, version, state, status, signIns] = shownRunner(key, o);
    const end = state === "Disconnected" ? icon("more") : btn("", { variant: "ghost", size: "icon-xs", icon: "delete", aria: "Remove" });
    const to = state === "Disconnected" ? ["settings-runners", "Reconnect a runner"] : undefined;
    return { title: `${mono(machine)} <span class="cap">${name}</span>`, facts: [dot(status), state, `${as} · ${slots} slots, ${free} free`, `${runs.length} ${runs.length === 1 ? "run" : "runs"}`, ...signIns.map((s) => (isMissing(s) ? `${dot("waiting")} ${s}` : s)), seen, version], end, to };
  }
  const tokenItem = { title: `<span class="cap" style="font-size:inherit">${TOKEN}</span>`, facts: [dot("queued"), "Waiting to connect"], to: ["settings-connect", "Replacing a token"] };

  /** Runners and tokens of a card: a `DataTable` wide, a list on a phone, then what Remove does. */
  function runners(keys, token, o, n) {
    const shown = n
      ? list([...keys.map((k) => listRow(k, o)), ...(token ? [tokenItem] : [])])
      : table(["Runner", "Runs as", "Slots", "Runs", "Harnesses", "State", ""], [...keys.map((k) => tableRow(k, o)), ...(token ? [tokenRow] : [])]);
    return shown + `<p class="fx-help">The bin removes a runner from this pool: its token stops working, and the runner drops the pool within seconds.</p>`;
  }

  function statusLine(keys, pause, quiet) {
    if (quiet) return chip("queued", "Idle");
    const live = keys.filter((k) => RUNNERS[k][9] !== "Disconnected");
    const slots = live.reduce((s, k) => s + RUNNERS[k][3], 0);
    const free = live.reduce((s, k) => s + RUNNERS[k][4], 0);
    const count = live.length ? chip("passed", `${live.length} ${live.length === 1 ? "runner" : "runners"} connected`) + chip(free ? "passed" : "queued", `${free} of ${slots} slots free`) : chip("failed", "No runner connected");
    const paused = { person: `Paused by a person · ${DATA.me.login}, ${SINCE}`, reserve: "Paused by runner build-01's usage reserve until Dec 23, 2026, 3:00:00 PM", fact: `Paused by fact until a machine is set up · ${SINCE}`, code: `Paused by fact for an error in a workflow's code · ${SINCE}` }[pause];
    return count + (paused ? chip("waiting", paused) : "");
  }

  const pauseForm = (error) =>
    `<div class="row" style="flex-wrap:wrap;align-items:flex-start">${field("Why pause it", { size: "sm", width: 280, value: "Upgrading Docker on build-01" })}${btn("Cancel", { size: "sm" })}${btn("Pause", { variant: "destructive", size: "sm", icon: "held" })}</div>${error ? actionError("Could not pause it: the API did not answer.") : ""}`;

  /** One pool's card. o: keys (its runners), token, priority (0 unless said), cap (none unless said), pause (person, reserve, fact, code), pausing, panel (html above the table). */
  function poolCard(name, o = {}, n = false) {
    const keys = o.keys ?? [];
    const isEmpty = keys.length === 0 && !o.token;
    const pauseBtn = o.pause ? btn("Resume", { size: "sm", icon: "start" }) : o.pausing ? "" : btn("Pause", { variant: "destructive", size: "sm", icon: "held" });
    const connect = isEmpty || o.panel ? "" : btn("Connect a runner", { variant: "default", size: "sm", icon: "add", to: ["settings-connect"] });
    const top = `<div class="row" style="flex-wrap:wrap;gap:8px"><h3 style="font-family:var(--font-mono)">${name}</h3><span class="fx-set-line" style="display:inline">Priority ${o.priority ?? 0} · ${o.cap ? `${o.cap} runs at most` : "No limit on runs"}</span>${statusLine(keys, o.pause, o.quiet)}<span style="flex:1"></span>${pauseBtn}${connect}</div>`;
    const why = o.pause === "person" ? P.line("Paused: “Upgrading Docker on build-01” Runs already going carry on; no new run starts.") : o.pause === "reserve" ? P.line("Paused: “Usage reserve reached on build-01” Runs already going carry on; no new run starts.") : o.pause === "fact" ? P.line("runner <code>studio-mac</code>: harness codex needs CODEX_API_KEY, which is not set there: run <code>fact runner configure</code> on the machine, or on GitHub runners, set it in the repository's Actions secrets Fix it on that machine, then resume the pool.") : o.pause === "code" ? P.line(".fact/workflows/standard.py, line 41: TypeError: Workflow.gate() got an unexpected keyword argument 'level' Fix the workflow, then resume the pool.") : "";
    const idle = o.quiet ? P.line("The project is paused with nothing open, so its runners are not serving it. They pick it up again when you resume it or start something.") : "";
    const none = P.factoryEmpty("No runner yet", "Nothing runs until a machine joins.", btn("Connect a runner", { variant: "default", size: "sm", icon: "add", to: ["settings-connect"] }));
    const rest = isEmpty ? (o.panel ? "" : none) : runners(keys, o.token, o, n);
    return `<div class="fx-surface stack fx-pool" style="gap:12px" role="region" aria-label="Pool ${name}">${top}${o.pausing ? pauseForm(o.pauseError) : ""}${why}${idle}${o.panel ?? ""}${rest}</div>`;
  }
  /** The Runners section: its heading and pencil, its line, then `body` (the cards, or loading, error, no pool). */
  const runnersSection = (bodyHtml, several = false) =>
    `<section class="fx-set-section" id="runners"><div class="fx-set-h"><h2>Runners</h2>${P.pen()}</div>${P.line(`The machines that run this project's tasks. Declared in <code>${P.FILE}</code>; connected from here.${several ? " A run goes to the pool of highest priority that can take it." : ""}`)}${bodyHtml}</section>`;
  Object.assign(P, { poolCard, runnersSection });

  /** A Disconnected runner's panel; `local`: a local factory's, whose runner is `fact dev`'s. */
  const reconnect = (local = false) =>
    card(`<div class="stack" style="gap:12px"><div class="row" style="justify-content:space-between;align-items:flex-start;flex-wrap:nowrap"><h2 style="font-size:18px;line-height:28px">Reconnect <span style="font-family:var(--font-mono);font-size:16px">old-laptop</span></h2>${btn("", { variant: "ghost", size: "icon-sm", icon: "close", aria: "Close" })}</div><p style="font-size:14px">Last seen 3 days ago. Its token still works. ${local ? "Start fact dev in your checkout of fact, on this machine:" : "Check that the machine is on and online, then start its runner there, signed in as the account the runner uses:"}</p>${P.copyBox(local ? "uv run fact dev" : "fact runner start", "the start command")}<p style="font-size:14px">Still disconnected after a minute? ${local ? "Its output says what the runner misses." : "<code>fact runner status</code> says what it misses."}</p><div class="row" style="flex-wrap:wrap">${btn("Set it up again", { size: "sm", icon: "retry", to: ["settings-connect", "Replacing a token"] })}<span class="fx-help">For a machine that was reset or lost its token: makes a new token, and this one stops working.</span></div></div>`);

  const ALL = ["mbp", "build", "studio", "ci", "fresh", "broke", "old"];
  const gpu = (n) => poolCard("gpu", { cap: 3 }, n);
  const STATES = {
    Connected: (n) => poolCard("docker", { keys: ["mbp", "build"], priority: 10 }, n) + gpu(n),
    "Every runner state": (n) => poolCard("docker", { keys: ALL, token: true }, n),
    "Project paused, nothing open": (n) => poolCard("docker", { keys: ["mbp", "build"].slice(0, 1), quiet: true, priority: 10 }, n),
    "No runner connected": (n) => poolCard("docker", { keys: ["old"] }, n),
    "No runner yet": (n) => poolCard("docker", {}, n),
    Pausing: (n) => poolCard("docker", { keys: ["mbp", "build"], pausing: true }, n),
    "Pause error": (n) => poolCard("docker", { keys: ["mbp", "build"], pausing: true, pauseError: true }, n),
    "Paused by a person": (n) => poolCard("docker", { keys: ["mbp", "build"], pause: "person" }, n),
    "Paused by a usage reserve": (n) => poolCard("docker", { keys: ["mbp", "build"], pause: "reserve" }, n),
    "Paused by fact: a machine not set up": (n) => poolCard("docker", { keys: ["mbp", "studio"], pause: "fact" }, n),
    "Paused by fact: a workflow code error": (n) => poolCard("docker", { keys: ["mbp", "studio"], pause: "code" }, n),
    Removing: (n) => poolCard("docker", { keys: ["mbp", "build", "studio"], removing: "studio" }, n),
    "Remove error": (n) => poolCard("docker", { keys: ["mbp", "build", "studio"], removeError: "studio" }, n),
    "Reconnect a runner": (n) => poolCard("docker", { keys: ["mbp", "old"], panel: reconnect() }, n),
    "Reconnect a runner, local factory": (n) => poolCard("docker", { keys: ["mbp", "old"], panel: reconnect(true) }, n),
    "No pool: config unreadable": () => P.factoryEmpty("No runner pool yet", `fact cannot read <code>${P.FILE}</code>, which declares the pools. Once it is fixed, connect a runner here.`, split("Fix with AI", { variant: "destructive", size: "sm", to: ["chat"] })),
    Loading: () => loading("Loading the runners…"),
    Error: () => errorBox("Could not load the runners: the API did not answer."),
  };

  const draw = (state, n) => (state === "Project paused, nothing open" ? HOME_PARTS.BANNERS.pausedQuiet : "") + P.wrap(P.head(P.headActions(), n) + runnersSection(STATES[state](n), state === "Connected"), n);

  screen({
    id: "settings-runners",
    area: "Settings",
    name: "Settings: Runners",
    tab: "Settings",
    note: "The machines that run the project's tasks, one card per pool it declares: who is connected, what each runner holds, and what stops one. Only the project's admins see it.",
    states: Object.keys(STATES),
    desktop: (state) => draw(state, false),
    phone: (state) => draw(state, true),
  });
})();
