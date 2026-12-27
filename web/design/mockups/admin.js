// Admin: the factory's admin pages at /admin (web/src/routes/admin.tsx, components/admin/), picked in a left sidebar:
// Invite beta-tester (where the factory can invite) and the Danger zone. Anyone but a factory admin gets the
// page that is not there.
(() => {
  /** A `Callout` as the app draws it: its icon and text in one growing group, then its actions. */
  const note = (tone, name, html, action = "") => `<div class="fx-callout ${tone}" role="${tone === "error" ? "alert" : "status"}"><span class="grow">${icon(name)}<span>${html}</span></span>${action}</div>`;
  const PAGES = [["Invite beta-tester", "mail"], ["Danger zone", "dangerZone"]];
  const section = (title, html) => `<section class="stack" style="gap:12px"><h3 style="font-size:18px;line-height:28px">${title}</h3>${html}</section>`;

  // Invite beta-tester: one email address, the primary one of their GitHub account (admin-invite.tsx)
  function invite({ value = "", sent = false, failed = false, sending = false } = {}) {
    const input = field("ada@example.com", { label: "Email", value: value || undefined, help: "The primary email of their GitHub account." });
    const done = sent ? note("success", "done", "Invitation sent to grace@example.com.") : "";
    const error = failed ? actionError("Could not send the invitation: Supabase answered 429, too many emails sent.") : "";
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
    "Invite beta-tester": ["Invite beta-tester", () => invite()],
    "Sending the invitation": ["Invite beta-tester", () => invite({ value: "grace@example.com", sending: true })],
    "Invitation sent": ["Invite beta-tester", () => invite({ sent: true })],
    "Invitation failed": ["Invite beta-tester", () => invite({ value: "grace@example.com", failed: true })],
    "Danger zone": ["Danger zone", () => danger()],
    "Halting: why": ["Danger zone", () => danger({ form: "halt" })],
    "Factory halted": ["Danger zone", () => danger({ halted: true })],
    "Releasing: why": ["Danger zone", () => danger({ halted: true, form: "release" })],
    "Checking the halt": ["Danger zone", () => danger({ haltUnder: loading("Checking whether the factory is halted…") })],
    "Could not check the halt": ["Danger zone", () => danger({ haltUnder: errorBox("Could not check whether the factory is halted: the API did not answer.") })],
    "Stopping all open runs: why": ["Danger zone", () => danger({ halted: true, stop: "form" })],
    "Runs asked to stop": ["Danger zone", () => danger({ halted: true, stop: "done" })],
    "Factory cannot invite": ["Danger zone", () => danger()],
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

  // a phone: the sidebar is a button that opens its pages in a sheet
  function phone(state) {
    if (state === "Loading") return loading("Loading the admin pages…", { page: true });
    if (state === "Not a factory admin") return NOWHERE;
    const sheetOpen = state === "Pages sheet";
    const [current, body] = STATES[state];
    const picker = btn(current, { icon: PAGES.find(([label]) => label === current)[1], after: "picker", size: "lg" });
    const pages = sheetOpen ? sheet([{ title: "Admin" }, ...pagesOf(state).map(([label, name]) => ({ row: [name, label], current: label === current }))], "Admin pages") : "";
    return `<h2 style="font-size:24px;line-height:32px">Admin</h2>${picker}${body()}${pages}`;
  }
  STATES["Pages sheet"] = ["Danger zone", () => danger()];

  screen({
    id: "admin",
    area: "Account and admin",
    name: "Admin",
    frame: "plain",
    note: "The pages for operating the factory, for a factory admin alone: inviting a beta-tester, and the Danger zone that halts the factory or stops every open run.",
    states: Object.keys(STATES),
    desktop,
    phone,
    narrow: () => ({ title: "Admin" }),
  });
})();
