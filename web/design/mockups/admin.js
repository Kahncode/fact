// Admin: the factory's admin pages at /admin (web/src/routes/admin.tsx, components/admin/), picked in a left sidebar:
// Pools, Invite beta-tester (where the factory can invite) and the Danger zone. Anyone but a factory admin gets the
// page that is not there.
(() => {
  /** A `Callout` as the app draws it: its icon and text in one growing group, then its actions. */
  const note = (tone, name, html, action = "") => `<div class="fx-callout ${tone}" role="${tone === "error" ? "alert" : "status"}"><span class="grow">${icon(name)}<span>${html}</span></span>${action}</div>`;
  const PAGES = [["Pools", "pools"], ["Invite beta-tester", "mail"], ["Danger zone", "dangerZone"]];
  const section = (title, html) => `<section class="stack" style="gap:12px"><h3 style="font-size:18px;line-height:28px">${title}</h3>${html}</section>`;
  const help = (text) => `<p class="cap" style="font-size:14px;line-height:20px">${text}</p>`;

  // Pools: the factory project's own pools, in the cards of Settings' Runners section (runners/pool-card.tsx)
  const POOLS_NOTE = `<div class="stack" style="gap:4px">${help("The factory's own pools run onboarding and its other work. No project runs on them.")}${help(`To add or change one, edit ${mono("pools")} in ${mono("fact.yaml")}, or in ${mono("fact.production.yaml")} for the hosted factory.`)}</div>`;
  const RUNNERS = [
    ["liquid", "Docker", "4 · 2 free", `<a class="fx-link-mono" href="#"${go("run")}>2 runs</a>`, "just now", "0.28.3", chip("passed", "Connected")],
    ["ada-mbp", "Docker", "2", muted("—"), "3 days ago", "0.28.1", chip("queued", "Disconnected")],
  ];
  const runnerRows = () => RUNNERS.map(([name, ...rest]) => [mono(name), ...rest, `<div class="row" style="justify-content:flex-end">${btn("Remove", { size: "sm", icon: "close" })}</div>`]);
  const runnerTable = () =>
    table(["Runner", "Runs as", "Slots", "Runs", "Last seen", "Version", "State", ""], runnerRows()) +
    `<p class="fx-help">Remove disconnects that machine from this pool: its token stops working, and the runner drops the pool within seconds.</p>`;
  const PAUSED_CHIP = chip("waiting", "Paused by a person · ada, Dec 23, 2026, 9:40:12 AM");

  /** One `PoolCard`: its name, its priority, its status line, Pause or Resume and Connect a runner, then its runners. */
  function poolCard({ paused = false, pausing = false, none = false } = {}) {
    const status = none ? chip("failed", "No runner connected") : chip("passed", "1 runner connected") + chip("passed", "2 of 4 slots free");
    const pause = paused ? btn("Resume", { size: "sm", icon: "start" }) : pausing ? "" : btn("Pause", { size: "sm", variant: "destructive", icon: "held" });
    const connect = none ? "" : btn("Connect a runner", { size: "sm", variant: "default", icon: "add" });
    const head = `<div class="row" style="flex-wrap:wrap;gap:8px"><h4 style="font:600 16px/24px var(--font-mono)">docker</h4>${muted("Priority 0")}${status}${paused ? PAUSED_CHIP : ""}<span style="flex:1"></span>${pause}${connect}</div>`;
    const form = pausing ? `<div class="row" style="align-items:flex-start;gap:8px">${field("Why pause it", { size: "sm", value: "Moving the runner to a new machine" })}${btn("Cancel", { size: "sm" })}${btn("Pause", { size: "sm", variant: "destructive", icon: "held" })}</div>` : "";
    const line = paused ? help("Paused: “Moving the runner to a new machine” Runs already going carry on; no new run starts.") : "";
    const body = none ? empty("factory", "No runner yet", "Nothing runs until a machine joins.", "section") + `<div class="row" style="justify-content:center">${btn("Connect a runner", { size: "sm", variant: "default", icon: "add" })}</div>` : runnerTable();
    return `<div class="fx-surface stack" role="region" aria-label="Pool docker" style="gap:12px">${head}${form}${line}${body}</div>`;
  }
  const pools = (html) => section("Pools", POOLS_NOTE + html);

  // Invite beta-tester: one email address, the primary one of their GitHub account (admin-invite.tsx)
  function invite({ value = "", sent = false, failed = false, sending = false } = {}) {
    const input = field("ada@example.com", { label: "Email", value: value || undefined, help: "The primary email of their GitHub account." });
    const done = sent ? note("success", "done", "Invitation sent to grace@example.com.") : "";
    const error = failed ? errorBox("Could not send the invitation: Supabase answered 429, too many emails sent.") : "";
    const send = `<div>${btn("Send invitation", { variant: "default", icon: "mail", disabled: !value && !sending, pending: sending })}</div>`;
    return section("Invite beta-tester", `<div class="stack" style="gap:16px;max-width:448px">${input}${error}${done}${send}</div>`);
  }

  // Danger zone: the halt, with Halt or Release, and Stop all open runs, each opening a reason form (admin-danger-zone.tsx)
  const HALT_FACTS = "since Dec 23, 2026, 9:40 AM by ada: “a bad release” Nothing new starts; runs already going carry on.";
  const reasonForm = ({ label, helpText, submit, name, destructive = true, value = "" }) =>
    `<form class="fx-actform" aria-label="${submit}"><label class="fx-label">${label}</label>${textarea("", { rows: 3, value })}<div class="fx-limit-row"><span class="fx-help">${helpText}</span><span class="fx-help">${value.length} / 2000</span></div><div class="row">${btn(submit, { size: "sm", variant: destructive ? "destructive" : "default", icon: name, disabled: !value })}${btn("Cancel", { size: "sm" })}</div></form>`;
  const HALT_FORM = reasonForm({ label: "Why halt it", helpText: "No run starts and no slot is granted until it is released. Runs already going carry on.", submit: "Halt", name: "held", value: "A bad release: every run fails at its checks." });
  const RELEASE_FORM = reasonForm({ label: "Why release it", helpText: "Every pool fills again at once.", submit: "Release", name: "start", destructive: false, value: "" });
  const STOP_FORM = reasonForm({ label: "Reason", helpText: "Each run's next run reads it in its handoff note.", submit: "Stop all open runs", name: "stop", value: "An incident: runners lose their workspace." });
  const STOPPED = note("success", "done", "Asked 4 runs to stop: each ends stopped once its handoff note is written.");
  const dangerButton = (label, name) => `<button class="fx-btn secondary">${icon(name)}${label}</button>`;
  const drow = (title, text, action, under = "") => `<div class="fx-danger-group" role="group"><div class="fx-danger-row"><div><b>${title}</b><span>${text}</span></div>${action}</div>${under}</div>`;

  /** The halt's row in each of its states, then Stop all open runs'. */
  function danger({ halted = false, form = "", haltUnder = "", stop = "" } = {}) {
    const haltOpen = form === "halt" || form === "release";
    const haltRow = halted
      ? drow("The factory is halted", `Halted ${HALT_FACTS}`, haltOpen ? "" : dangerButton("Release factory", "start"), form === "release" ? RELEASE_FORM : haltUnder)
      : drow("Halt the factory", "Nothing new starts in any project, even when a person starts it. Runs already going carry on.", haltOpen || haltUnder ? "" : dangerButton("Halt factory", "held"), form === "halt" ? HALT_FORM : haltUnder);
    const stopRow = drow(
      "Stop all open runs",
      "Each run pushes its work, writes its handoff note with your reason and holds its task. Halt the factory first, or new runs start in their place.",
      stop === "form" ? "" : dangerButton("Stop all open runs", "stop"),
      stop === "form" ? STOP_FORM : stop === "done" ? STOPPED : "",
    );
    return `<section class="fx-danger"><h3>Danger zone</h3><div class="fx-surface">${haltRow}${stopRow}</div></section>`;
  }

  // each state: the page it shows in the sidebar, and its body
  const STATES = {
    Pools: ["Pools", () => pools(poolCard())],
    "A pool paused": ["Pools", () => pools(poolCard({ paused: true }))],
    "Pausing a pool": ["Pools", () => pools(poolCard({ pausing: true }))],
    "No runner yet": ["Pools", () => pools(poolCard({ none: true }))],
    "Pools loading": ["Pools", () => pools(loading("Loading the pools…"))],
    "Pools error": ["Pools", () => pools(errorBox("Could not load the pools."))],
    "Invite beta-tester": ["Invite beta-tester", () => invite()],
    "Sending the invitation": ["Invite beta-tester", () => invite({ value: "grace@example.com", sending: true })],
    "Invitation sent": ["Invite beta-tester", () => invite({ sent: true })],
    "Invitation failed": ["Invite beta-tester", () => invite({ value: "grace@example.com", failed: true })],
    "Danger zone": ["Danger zone", () => danger()],
    "Halting: why": ["Danger zone", () => danger({ form: "halt" })],
    "Factory halted": ["Danger zone", () => danger({ halted: true })],
    "Releasing: why": ["Danger zone", () => danger({ halted: true, form: "release" })],
    "Checking the halt": ["Danger zone", () => danger({ haltUnder: loading("Checking whether the factory is halted…") })],
    "Could not check the halt": ["Danger zone", () => danger({ haltUnder: errorBox("Could not check whether the factory is halted.") })],
    "Stopping all open runs: why": ["Danger zone", () => danger({ halted: true, stop: "form" })],
    "Runs asked to stop": ["Danger zone", () => danger({ halted: true, stop: "done" })],
    "Factory cannot invite": ["Pools", () => pools(poolCard())],
    "Not a factory admin": [null, null],
    Loading: [null, null],
  };
  const pagesOf = (state) => (state === "Factory cannot invite" ? PAGES.filter(([label]) => label !== "Invite beta-tester") : PAGES);
  const NOWHERE = `${pageHead("Not found")}${empty("signpost", "There is no page here", "Wrong turn?", "page")}`;

  function desktop(state) {
    if (state === "Loading") return loading("Loading the admin pages…", { page: true });
    if (state === "Not a factory admin") return page(NOWHERE, "narrow");
    const [current, body] = STATES[state];
    return page(`${pageHead("Admin")}<div style="display:grid;grid-template-columns:13rem 1fr;gap:24px;align-items:start">${sideNav(pagesOf(state), current)}<div class="stack" style="gap:24px">${body()}</div></div>`);
  }

  // a phone: the sidebar is a button that opens its pages in a sheet; the runners' table is a list
  const phonePools = (html) => html.replace(/<div class="fx-wrap">[^]*?<\/table><\/div>/, list(RUNNERS.map(([name, type, slots, , seen, version, state]) => ({ title: mono(name), facts: [type, `${slots} slots`, `seen ${seen}`, version], end: state }))));
  function phone(state) {
    if (state === "Loading") return loading("Loading the admin pages…", { page: true });
    if (state === "Not a factory admin") return NOWHERE;
    const sheetOpen = state === "Pages sheet";
    const [current, body] = STATES[sheetOpen ? "Pools" : state];
    const picker = btn(current, { icon: PAGES.find(([label]) => label === current)[1], after: "picker", size: "lg" });
    const html = current === "Pools" ? phonePools(body()) : body();
    const pages = sheetOpen ? sheet([{ title: "Admin" }, ...pagesOf(state).map(([label, name]) => ({ row: [name, label], current: label === current }))], "Admin pages") : "";
    return `<h2 style="font-size:24px;line-height:32px">Admin</h2>${picker}${html}${pages}`;
  }
  STATES["Pages sheet"] = ["Pools", () => pools(poolCard())];

  screen({
    id: "admin",
    area: "Account and admin",
    name: "Admin",
    frame: "plain",
    note: "The pages for operating the factory, for a factory admin alone: its own pools, inviting a beta-tester, and the Danger zone that halts the factory or stops every open run.",
    states: Object.keys(STATES),
    desktop,
    phone,
    narrow: () => ({ title: "Admin" }),
  });
})();
