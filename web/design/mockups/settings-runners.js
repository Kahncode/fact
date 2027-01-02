// Settings: the Runners section, a project admin's (web/src/components/runners/runners-section.tsx, pool-card.tsx,
// runner-rows.tsx, reconnect-runner.tsx): one card per pool, its priority and cap when set, its status line, Pause or Resume, Connect a runner, and a
// row per runner and per token waiting to connect. A runner's chevron opens the rest.
(() => {
  const P = SETTINGS_PARTS;
  const SINCE = "Dec 23, 2026, 10:42:05 AM";
  const run = (id, title) => `<li><a class="fx-link-mono" href="#"${go("run")}>${id.slice(0, 8)}</a> ${title}</li>`;
  /** atlas's runners: [machine, name, runs as, slots, free, shared, runs, last seen, version, state, status, how each harness signs in, why it is held]. */
  const RUNNERS = {
    mbp: ["ada-mbp", "Runner 1", "Docker", 2, 1, false, [run("run_01JF3Q8Z", "Wire the settings form to the API")], "12 s ago", "0.28.3", "Connected", "passed", ["Claude Code: subscription"]],
    build: ["build-01", "Runner 2", "Docker", 4, 3, true, [run("run_01JF3K7P", "Show merged PRs per day on Insights")], "8 s ago", "0.28.3", "Connected", "passed", ["Claude Code: api key", "Codex: api key"]],
    studio: ["studio-mac", "Runner 3", "Local", 2, 2, false, [], "30 s ago", "0.28.1", "Connected", "passed", ["Claude Code: api key", "Codex: missing"]],
    ci: ["ci-box", "Runner 4", "Docker", 2, 2, false, [], "5 s ago", "0.28.3", "On hold", "waiting", ["Claude Code: api key"], "Docker is not available on this runner"],
    fresh: ["new-pc", "Runner 7", "Docker", 2, 0, false, [], "4 s ago", "0.28.3", "Loading the project", "running", ["Claude Code: api key"]],
    broke: ["full-disk", "Runner 8", "Docker", 2, 0, false, [], "9 s ago", "0.28.3", "Failed to load", "failed", ["Claude Code: api key"], "Could not get the atlas project running, trying again shortly: no space left on device"],
    old: ["old-laptop", "Runner 5", "Docker", 2, 0, false, [], "3 days ago", "0.27.4", "Disconnected", "queued", ["Claude Code: subscription"]],
  };
  const TOKEN = "Runner 6";
  const isMissing = (signIn) => signIn.endsWith(": missing");
  /** A runner as a row shows it. A quiet project's runners are not asked to serve it, so they are idle, not gone. */
  const shownRunner = (key, o) => (o.quiet ? RUNNERS[key].map((v, i) => ({ 4: 2, 6: [], 7: "3 days ago", 9: "Idle", 10: "queued" })[i] ?? v) : RUNNERS[key]);

  const last = (html) => `<div class="row" style="gap:0;flex-wrap:nowrap">${html}</div>`;
  /** A runner's row: its slots, the runs it holds, its state, Remove and its chevron. o.details: whose details are open. */
  function runnerRow(key, o, n) {
    const [machine, name, as, slots, free, shared, runs, seen, version, state, status, signIns, why] = shownRunner(key, o);
    const off = state === "Disconnected";
    const open = o.details === key;
    const who = off ? `<button class="fx-btn link" style="height:auto;padding:0;font-family:var(--font-mono)">${machine}</button>` : mono(machine);
    const facts = off ? `Last seen ${seen}` : `${free} of ${slots} slots free${shared ? " · shared with other projects" : ""}`;
    const held = runs.length ? `<ul class="fx-held-runs">${runs.join("")}</ul>` : "";
    const missing = signIns.filter(isMissing).map((s) => chip("waiting", s)).join("");
    const remove = btn("", { variant: "ghost", size: "icon-sm", icon: "delete", aria: `Remove ${machine}`, pending: o.removing === key });
    const chevron = `<button class="fx-btn ghost icon-sm" aria-label="Details of ${machine}" aria-expanded="${open}"${open ? ' style="transform:rotate(90deg)"' : ""}>${icon("more")}</button>`;
    const error = o.removeError === key ? actionError("Could not do it: the API did not answer.") : "";
    const details = open
      ? `<div class="in">${P.fields([["Name", name], ["Runs as", as], ["Harnesses", signIns.join(", ")], ["fact version", version], ["Last seen", seen]], n)}<p class="fx-help"><code>fact runner configure</code>, on the machine, changes the slots and the sign-ins.</p></div>`
      : "";
    return `<li${off ? go("settings-runners", "Reconnect a runner") : ""}><div class="x">${who}<small>${facts}</small>${held}</div><div class="row" style="gap:6px;flex-wrap:wrap">${missing}${chip(status, state)}</div>${last(remove + chevron)}${why ? `<div style="width:100%">${callout(status === "failed" ? "error" : "attention", status === "failed" ? "failed" : "error", why)}</div>` : ""}${error}${details}</li>`;
  }
  const tokenRow = () =>
    `<li${go("settings-connect", "Replacing a token")}><div class="x"><button class="fx-btn link" style="height:auto;padding:0">${TOKEN}</button></div>${chip("queued", "Waiting to connect")}${last(btn("", { variant: "ghost", size: "icon-sm", icon: "close", aria: `Cancel ${TOKEN}` }))}</li>`;

  /** Runners and tokens of a card. */
  const runners = (keys, token, o, n) => `<ul class="fx-setrows" aria-label="Runners">${keys.map((k) => runnerRow(k, o, n)).join("")}${token ? tokenRow() : ""}</ul>`;

  function statusLine(keys, pause, quiet) {
    if (quiet) return chip("queued", "Idle");
    const live = keys.filter((k) => RUNNERS[k][9] !== "Disconnected");
    const slots = live.reduce((s, k) => s + RUNNERS[k][3], 0);
    const free = live.reduce((s, k) => s + RUNNERS[k][4], 0);
    const count = live.length ? chip(free ? "passed" : "queued", `${free} of ${slots} slots free`) : chip("failed", "No runner connected");
    const paused = { person: `Paused by a person · ${DATA.me.login}, ${SINCE}`, fact: `Paused by fact until a machine is set up · ${SINCE}`, code: `Paused by fact for an error in a workflow's code · ${SINCE}` }[pause];
    return count + (paused ? chip("waiting", paused) : "");
  }

  /** The harnesses an account's usage paused on a pool, and why: [name, until, why]. */
  const HARNESS_PAUSES = {
    claude: ["Claude Code", "Dec 23, 2026, 3:00:00 PM", "five-hour window at 91% (reserve 10%)"],
    codex: ["Codex", "Dec 26, 2026, 9:12:00 AM", "the account refused a session"],
  };
  /** A line per paused harness, each with its own Resume. */
  function harnessPauses(keys, failed) {
    const row = (key) => {
      const [name, until, why] = HARNESS_PAUSES[key];
      const error = failed === key ? actionError("Could not resume it: the API answered 503 Service Unavailable") : "";
      return `<li><div class="x"><b>${name} is paused until ${until}</b><small>${why}</small></div>${btn("Resume", { size: "sm", icon: "start", aria: `Resume ${name}` })}${error}</li>`;
    };
    return `<ul class="fx-setrows" aria-label="Paused harnesses">${keys.map(row).join("")}</ul>`;
  }

  const pauseForm = (error) =>
    `<div class="row" style="flex-wrap:wrap;align-items:flex-start">${field("Why pause it", { size: "sm", width: 280, value: "Upgrading Docker on build-01" })}${btn("Cancel", { size: "sm" })}${btn("Pause", { variant: "destructive", size: "sm", icon: "held" })}</div>${error ? actionError("Could not pause it: the API did not answer.") : ""}`;

  /** One pool's card. o: keys (its runners), token, priority and cap (shown when set), details (the runner whose details are open), pause (person, fact, code), harnesses (those paused for their usage, `HARNESS_PAUSES`), harnessError (the one whose Resume failed), resumeError, pausing, panel (html above the table). */
  function poolCard(name, o = {}, n = false) {
    const keys = o.keys ?? [];
    const limits = [o.priority ? `Priority ${o.priority}` : "", o.cap ? `${o.cap} runs at most` : ""].filter(Boolean).join(" · ");
    const isEmpty = keys.length === 0 && !o.token;
    const pauseBtn = o.pause ? btn("Resume", { size: "sm", icon: "start" }) : o.pausing ? "" : btn("Pause", { size: "sm", icon: "held" });
    const connect = isEmpty || o.panel ? "" : btn("Connect a runner", { variant: "default", size: "sm", icon: "add", to: ["settings-connect"] });
    const refused = o.resumeError ? `<div style="flex-basis:100%;text-align:right">${actionError("Could not resume it: the API answered 503 Service Unavailable")}</div>` : "";
    const top = `<div class="row" style="flex-wrap:wrap;gap:8px"><h3 style="font-family:var(--font-mono)">${name}</h3>${limits ? `<span class="fx-set-line" style="display:inline">${limits}</span>` : ""}${statusLine(keys, o.pause, o.quiet)}<span style="flex:1"></span>${pauseBtn}${connect}${refused}</div>`;
    const why = o.pause === "person" ? P.line("Paused: “Upgrading Docker on build-01” Runs already going stop at their next step; no new run starts.") : o.pause === "fact" ? P.line("runner <code>studio-mac</code>: harness codex needs CODEX_API_KEY, which is not set there: run <code>fact runner configure</code> on the machine, or on GitHub runners, set it in the repository's Actions secrets Fix it on that machine, then resume the pool.") : o.pause === "code" ? P.line(".fact/workflows/standard.py, line 41: TypeError: Workflow.gate() got an unexpected keyword argument 'level' Fix the workflow, then resume the pool.") : "";
    const idle = o.quiet ? P.line("The project is paused with nothing open, so the runners are not serving it. They pick it up again when you resume it or start something.") : "";
    const none = P.factoryEmpty("No runner yet", "Nothing runs until a machine joins.", btn("Connect a runner", { variant: "default", size: "sm", icon: "add", to: ["settings-connect"] }));
    const rest = isEmpty ? (o.panel ? "" : none) : runners(keys, o.token, o, n);
    return `<div class="fx-surface stack fx-pool" style="gap:12px" role="region" aria-label="Pool ${name}">${top}${o.pausing ? pauseForm(o.pauseError) : ""}${why}${o.harnesses ? harnessPauses(o.harnesses, o.harnessError) : ""}${idle}${o.panel ?? ""}${rest}</div>`;
  }
  /** The Runners section: its heading, its line, then `body` (the cards, or loading, error, no pool). */
  const runnersSection = (bodyHtml, several = false) =>
    `<section class="fx-set-section" id="runners"><div class="fx-set-h"><h2>Runners</h2></div>${P.line(`The machines that run this project's tasks.${several ? " A run goes to the pool of highest priority that can take it." : ""}`)}${bodyHtml}</section>`;
  Object.assign(P, { poolCard, runnersSection });

  /** A Disconnected runner's panel; `local`: a local factory's, whose runner is `fact dev`'s. */
  const reconnect = (local = false) =>
    card(`<div class="stack" style="gap:12px"><div class="row" style="justify-content:space-between;align-items:flex-start;flex-wrap:nowrap"><h2 style="font-size:18px;line-height:28px">Reconnect <span style="font-family:var(--font-mono);font-size:16px">old-laptop</span></h2>${btn("", { variant: "ghost", size: "icon-sm", icon: "close", aria: "Close" })}</div><p style="font-size:14px">Last seen 3 days ago. The runner's token still works. ${local ? "Start fact dev in your checkout of fact, on this machine:" : "Check that the machine is on and online, then start the runner there, signed in as the account the runner uses:"}</p>${P.copyBox(local ? "uv run fact dev" : "fact runner start", "the start command")}<p style="font-size:14px">Still disconnected after a minute? ${local ? "The output of fact dev says what the runner misses." : "<code>fact runner status</code> says what the runner misses."}</p><div class="row" style="flex-wrap:wrap">${btn("Set it up again", { size: "sm", icon: "retry", to: ["settings-connect", "Replacing a token"] })}<span class="fx-help">For a machine that was reset or lost its token: makes a new token, and this one stops working.</span></div></div>`);

  const ALL = ["mbp", "build", "studio", "ci", "fresh", "broke", "old"];
  const gpu = (n) => poolCard("gpu", { cap: 3 }, n);
  const STATES = {
    Connected: (n) => poolCard("docker", { keys: ["mbp", "build"], priority: 10 }, n) + gpu(n),
    "A runner's details": (n) => poolCard("docker", { keys: ["mbp", "build"], details: "build" }, n),
    "Every runner state": (n) => poolCard("docker", { keys: ALL, token: true }, n),
    "Project paused, nothing open": (n) => poolCard("docker", { keys: ["mbp", "build"].slice(0, 1), quiet: true, priority: 10 }, n),
    "No runner connected": (n) => poolCard("docker", { keys: ["old"] }, n),
    "No runner yet": (n) => poolCard("docker", {}, n),
    Pausing: (n) => poolCard("docker", { keys: ["mbp", "build"], pausing: true }, n),
    "Pause error": (n) => poolCard("docker", { keys: ["mbp", "build"], pausing: true, pauseError: true }, n),
    "Paused by a person": (n) => poolCard("docker", { keys: ["mbp", "build"], pause: "person" }, n),
    "Resume refused": (n) => poolCard("docker", { keys: ["mbp", "build"], pause: "person", resumeError: true }, n),
    "A harness paused": (n) => poolCard("docker", { keys: ["build"], harnesses: ["claude"] }, n),
    "Every harness paused": (n) => poolCard("docker", { keys: ["build"], harnesses: ["claude", "codex"] }, n),
    "Resume refused: a harness": (n) => poolCard("docker", { keys: ["build"], harnesses: ["claude"], harnessError: "claude" }, n),
    "Paused by fact: a machine not set up": (n) => poolCard("docker", { keys: ["mbp", "studio"], pause: "fact" }, n),
    "Paused by fact: a workflow code error": (n) => poolCard("docker", { keys: ["mbp", "studio"], pause: "code" }, n),
    Removing: (n) => poolCard("docker", { keys: ["mbp", "build", "studio"], removing: "studio" }, n),
    "Remove error": (n) => poolCard("docker", { keys: ["mbp", "build", "studio"], removeError: "studio" }, n),
    "Reconnect a runner": (n) => poolCard("docker", { keys: ["mbp", "old"], panel: reconnect() }, n),
    "Reconnect a runner, local factory": (n) => poolCard("docker", { keys: ["mbp", "old"], panel: reconnect(true) }, n),
    "No pool: config unreadable": () => P.factoryEmpty("No runner pool yet", `fact cannot read <code>${P.FILE}</code>, which declares the pools. Once it is fixed, connect a runner here.`, split("Fix", { variant: "destructive", size: "sm", only: true })),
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
