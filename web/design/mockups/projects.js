// Projects: every project (web/src/routes/projects.tsx, components/projects/projects-table.tsx; docs/spec/ui-home.md,
// The list of projects), found by a search and filtered by state, sorted by what needs you.
(() => {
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
    "Search matches nothing": () => toolbar("orbit", "All", [0, 0, 0, 0]) + noMatch("No project matches."),
    "No projects yet": () => empty("seedling", "No projects yet", "Plant the first one.", "page"),
    Loading: () => loading("Loading the projects…"),
    Error: () => errorBox("Could not load the projects."),
  };

  const item = (p) => ({
    title: `${p.name} ${p.state === "Paused" ? '<span class="fx-paused">paused</span>' : ""}`,
    facts:
      p.state === "Onboarding"
        ? [dot("running"), "Onboarding", mono(p.repo)]
        : [dot(STATUS[p.state]), p.state, p.needsYou ? `<b style="color:var(--ink)">${p.needsYou} need you</b>` : "0 need you", `${p.running} running`, `${H.total(p)} merged`],
    to: p.state === "Onboarding" ? ["onboarding"] : ["project-home"],
  });
  function phone(state) {
    const top = `<div class="row" style="justify-content:space-between"><h2 style="font-size:24px;line-height:32px">Projects</h2>${btn("New project", { variant: "default", to: ["new-project"] })}</div>`;
    const search = (text, on, c) => `${field("Search by name or repository", { value: text || undefined })}<div style="overflow-x:auto">${seg([["All", c[0]], ["Active", c[1]], ["Onboarding", c[2]], ["Paused", c[3]]], on)}</div>`;
    const c = [ALL.length, count("Active"), count("Onboarding"), count("Paused")];
    const PHONE = {
      "Every project": () => search("", "All", c) + list(ALL.map(item)),
      "Filtered: paused": () => search("", "Paused", c) + list(ALL.filter((p) => p.state === "Paused").map(item)),
      "Search matches nothing": () => search("orbit", "All", [0, 0, 0, 0]) + noMatch("No project matches."),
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
