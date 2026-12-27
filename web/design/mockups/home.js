// Home: Home's Overview (web/src/components/home/user-home.tsx; docs/spec/ui-home.md, The user home): what needs you
// across projects, then your projects. Before the first project, Home opens New project's first steps (projects-new.js).
(() => {
  const H = HOME_PARTS;
  const SHOWN = 5;
  const yours = H.PROJECTS.filter((p) => p.state !== "Onboarding");
  const needsCount = H.NEEDS.length;

  /** The line under Needs you: how many more, and the chats whose turn it is. */
  const moreLine = () =>
    `<span class="row" style="gap:12px"><a class="fx-more" href="#"${go("home-inbox")}>2 more</a><a class="fx-more" href="#"${go("home-chats")}>2 chats are your turn →</a></span>`;

  const DEPLOYMENT = { tile: "waiting", icon: "needsHuman", title: "Show merged PRs per day on Insights", need: "Needs human action", ask: "Approve the deployment to production so fact can merge the approved PR.", project: "atlas", key: "#226", priority: "medium", age: "4 min ago", unread: true };
  const rowsOf = (state) => (state === "A deployment approval" ? [DEPLOYMENT, ...H.NEEDS] : H.NEEDS).slice(0, SHOWN);

  const NEEDS = {
    deployment: () => H.hsec("Needs you", needsCount + 1, ["home-inbox"], H.needsList(rowsOf("A deployment approval"), true, moreLine())),
    full: () => H.hsec("Needs you", needsCount, ["home-inbox"], H.needsList(H.NEEDS.slice(0, SHOWN), true, moreLine())),
    none: () => H.hsec("Needs you", 0, ["home-inbox"], empty("coffee", "Nothing in your inbox", "", "small")),
    loading: () => H.hsec("Needs you", "–", ["home-inbox"], loading("Loading the inbox…")),
    error: () => H.hsec("Needs you", "–", ["home-inbox"], errorBox("Could not load the inbox: the API did not answer.")),
  };
  const allLink = `<a href="#"${go("projects")}>All projects →</a>`;
  const projectsSection = (body) => `<section class="fx-hsec"><div class="head"><h2>Your projects</h2>${allLink}</div>${body}</section>`;
  const PROJECTS = {
    full: () => projectsSection(`<div class="fx-projs">${yours.map(H.projCard).join("")}</div>`),
    loading: () => projectsSection(loading("Loading the projects…")),
    error: () => projectsSection(errorBox("Could not load the projects: the API did not answer.")),
  };

  const deleted = callout("neutral", "info", "The project <b>orbit</b> was deleted.", `<button class="fx-btn ghost icon-xs" aria-label="Dismiss" style="margin-left:auto">${icon("close")}</button>`);
  const overview = (needs, projects, top = "") => HOME_PARTS.fill(`${pageHead("Home")}${top}<div class="stack" style="gap:24px">${NEEDS[needs]()}${PROJECTS[projects]()}</div>`);

  const DESKTOP = {
    "Things need you": () => overview("full", "full"),
    "A deployment approval": () => overview("deployment", "full"),
    "Nothing needs you": () => overview("none", "full"),
    "A project was deleted": () => overview("full", "full", deleted),
    "No project yet": () => H.newProject.firstPage("steps"),
    "No project yet, a repository reachable": () => H.newProject.firstPage("picker"),
    Loading: () => overview("loading", "loading"),
    Error: () => overview("error", "error"),
  };

  // the narrow layout: Needs you as a list, then the projects as a list
  const needsItem = (r) => ({
    lead: `<span class="fx-ntile ${r.tile}">${icon(r.icon)}</span>`,
    title: r.title,
    facts: [`<span class="fx-pchip">${r.project}</span>`, r.need, r.problem ? r.ask : "", r.priority ?? r.age, r.priority ? r.age : ""].filter(Boolean),
    to: r.chat ? ["chat"] : r.problem ? ["project-home", "Several problems"] : ["home-inbox"],
  });
  const projectItem = (p) => ({
    title: `${p.name} ${p.state === "Paused" ? '<span class="fx-paused">paused</span>' : ""}`,
    facts: [p.needsYou ? `<b style="color:var(--ink)">${p.needsYou} need you</b>` : "0 need you", `${p.running} running`, `${H.total(p)} merged this week`],
    to: ["project-home"],
  });
  const phoneHead = (title, count, to) => `<h3 style="font-size:18px;line-height:28px"${go(to)}>${title}${count === null ? "" : ` <b style="font-family:var(--font-mono);font-size:16px">${count}</b>`} ${icon("more")}</h3>`;
  function phone(state) {
    if (state.startsWith("No project yet")) return H.newProject.firstPhone(state === "No project yet" ? "steps" : "picker");
    const h = `<h2 style="font-size:24px;line-height:32px">Home</h2>`;
    const needs = {
      Loading: () => loading("Loading the inbox…"),
      Error: () => errorBox("Could not load the inbox: the API did not answer."),
      "Nothing needs you": () => empty("coffee", "Nothing in your inbox", "", "small"),
    }[state]?.() ?? list(rowsOf(state).map(needsItem)) + `<a class="fx-more" href="#"${go("home-inbox")}>2 more in Inbox, 2 chats are your turn</a>`;
    const projects = { Loading: () => loading("Loading the projects…"), Error: () => errorBox("Could not load the projects: the API did not answer.") }[state]?.() ?? list(yours.map(projectItem));
    const top = state === "A project was deleted" ? deleted : "";
    const count = state === "Nothing needs you" ? 0 : ["Loading", "Error"].includes(state) ? "–" : needsCount + (state === "A deployment approval" ? 1 : 0);
    return `${top}${h}${phoneHead("Needs you", count, "home-inbox")}${needs}<div class="row" style="justify-content:space-between"><h3 style="font-size:18px;line-height:28px">Your projects</h3>${allLink}</div>${projects}`;
  }

  screen({
    id: "home",
    area: "Home",
    name: "Home: Overview",
    frame: "home",
    tab: "Overview",
    note: "Every project at a glance: what waits on you first, then your projects. Before there is a project, the steps to the first one.",
    states: Object.keys(DESKTOP),
    desktop: (state) => DESKTOP[state](),
    phone,
    frameFor: (state) => ({ tabs: !state.startsWith("No project yet") }),
  });
})();
