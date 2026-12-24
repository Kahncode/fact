// Projects: every project (web/src/routes/projects.tsx, components/projects/projects-table.tsx; docs/spec/ui-home.md,
// The list of projects), found by a search and filtered by state, sorted by what needs you.
(() => {
  addIcons({ filters: '<path d="M2 5h20"/><path d="M6 12h12"/><path d="M9 19h6"/>' });
  const H = HOME_PARTS;
  const STATUS = { Active: "passed", Onboarding: "running", Paused: "waiting", "Built in": "queued" };
  const FACTORY = H.FACTORY;
  const ALL = [...H.PROJECTS, FACTORY];

  const n = (value, strong = false) => `<span style="font-family:var(--font-mono);${strong ? "font-weight:700" : "color:var(--ink-muted)"}">${value}</span>`;
  const nameCell = (p) =>
    `<div class="stack" style="gap:0"><a href="#" style="font:600 16px/24px var(--font-heading);color:inherit;text-decoration:none">${p.name}</a>${p.repo ? `<code class="cap" style="font-family:var(--font-mono)">${p.repo}</code>` : `<span class="cap">${p.about}</span>`}</div>`;
  const merged = (p) =>
    `<span class="row" style="gap:8px;flex-wrap:nowrap;white-space:nowrap">${H.mline(p.merged)}${n(H.total(p), true)}${p.last ? `<span class="cap">· last ${p.last}</span>` : ""}</span>`;
  function row(p) {
    const state = chip(STATUS[p.state], p.state);
    const to = p.state === "Onboarding" ? ["onboarding"] : ["project-home", p.state === "Paused" ? "Paused" : undefined];
    if (p.state === "Onboarding") return { cells: [nameCell(p), state, "", "", `<span class="cap">Setting up: its setup PR waits to be merged</span>`, "", ""], to };
    return { cells: [nameCell(p), state, n(p.needsYou, p.needsYou > 0), n(`${p.running} · ${p.next}`), merged(p), n(p.failed), n(p.cost)], to };
  }
  const COLUMNS = ["Project", "State", ["Needs you", "num"], ["Running · next", "num"], "Merged, 7 days", ["Failed runs", "num"], ["Cost, 7 days", "num"]];
  const count = (state) => ALL.filter((p) => p.state === state).length;
  const toolbar = (text = "", on = "All", c = [ALL.length, count("Active"), count("Onboarding"), count("Paused")]) =>
    `<div class="row" style="flex-wrap:wrap;gap:12px">${field("Search by name or repository", { size: "sm", width: 288, value: text || undefined })}${seg([["All", c[0]], ["Active", c[1]], ["Onboarding", c[2]], ["Paused", c[3]]], on)}</div>`;
  const head = pageHead("Projects", btn("New project", { variant: "default", to: ["new-project"] }), `<p class="cap" style="font-size:14px">Every project the factory works on, with its last 7 days.</p>`);

  const BODY = {
    "Every project": () => toolbar() + table(COLUMNS, ALL.map(row)),
    "Filtered: paused": () => toolbar("", "Paused") + table(COLUMNS, ALL.filter((p) => p.state === "Paused").map(row)),
    "Filters sheet": () => toolbar() + table(COLUMNS, ALL.map(row)),
    "Search matches nothing": () => toolbar("orbit", "All", [0, 0, 0, 0]) + noMatch("No project matches."),
    "No projects yet": () => empty("seedling", "No projects yet", "Plant the first one.", "page"),
    Loading: () => loading("Loading the projects…"),
    Error: () => errorBox("Could not load the projects."),
  };

  const item = (p) => ({
    title: `<span style="font-family:var(--font-heading)">${p.name}</span>`,
    facts:
      p.state === "Onboarding"
        ? [dot("running"), "Onboarding", mono(p.repo)]
        : [dot(STATUS[p.state]), p.state, p.needsYou ? `<b style="color:var(--ink)">${p.needsYou} need you</b>` : "0 need you", `${p.running} running, ${p.next} next`, `${H.total(p)} merged`, ...(Number(p.failed) ? [`${p.failed} failed`] : []), mono(p.cost)],
    end: "",
    to: p.state === "Onboarding" ? ["onboarding"] : ["project-home"],
  });
  function phone(state) {
    const top = `<div class="row" style="justify-content:space-between"><h2 style="font-size:24px;line-height:32px">Projects</h2>${!["No projects yet", "Loading", "Error"].includes(state) ? btn(`Filters${state === "Filtered: paused" ? ` ${mono("<b>1</b>")}` : ""}`, { icon: "filters", size: "lg" }) : ""}</div><div>${btn("New project", { variant: "default", to: ["new-project"] })}</div>`;
    const chipOn = `<div class="row"><button class="fx-filter" aria-pressed="true" aria-label="Remove State: Paused">State: Paused${icon("close")}</button></div>`;
    const search = (text, on) => field("Search by name or repository", { value: text || undefined }) + (on === "All" ? "" : chipOn);
    const labeled = (label, value) => `<div class="stack" style="gap:4px"><span class="fx-label">${label}</span>${select(value, { width: 334 })}</div>`;
    const filtersSheet = () =>
      sheet([{ title: "Filters" }, { html: `<div class="stack" style="padding:0 12px 8px">${labeled("State", `All (${ALL.length})`)}${labeled("Order", "Needs you first")}${btn("Show results", { variant: "default" })}</div>` }], "Filters");
    const PHONE = {
      "Every project": () => search("", "All") + list(ALL.map(item)),
      "Filters sheet": () => search("", "All") + list(ALL.map(item)) + filtersSheet(),
      "Filtered: paused": () => search("", "Paused") + list(ALL.filter((p) => p.state === "Paused").map(item)),
      "Search matches nothing": () => search("orbit", "All") + noMatch("No project matches."),
      "No projects yet": () => empty("seedling", "No projects yet", "Plant the first one.", "section"),
      Loading: () => loading("Loading the projects…"),
      Error: () => errorBox("Could not load the projects."),
    };
    return top + PHONE[state]();
  }

  screen({
    id: "projects",
    area: "Projects",
    name: "Projects",
    frame: "plain",
    note: "Every project the factory works on, the factory's own included, with what needs you and its last 7 days.",
    states: Object.keys(BODY),
    desktop: (state) => HOME_PARTS.fill(head + BODY[state]()),
    phone,
  });
})();
