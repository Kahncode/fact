// Settings: a project's Settings tab, an admin's (web/src/routes/settings.tsx, components/settings/): its runners and
// repositories first, then a short look at the config read from its home's .fact/, then the Danger zone. The sections
// with states of their own are screens of their own: settings-repositories, -runners, -connect, -danger.
(() => {
  const P = SETTINGS_PARTS;

  const WORKFLOWS = [["standard", "Your own · a person merges", "standard.yaml"], ["plan", "fact's stock workflow", "plan.yaml"]];
  function workflows(state) {
    const SHOWN = {
      "Workflows loading": () => loading("Loading the workflows…"),
      "Workflows error": () => errorBox("Could not load the workflows: the API did not answer."),
      "No workflow files": () => empty("folder", "No workflow files", "Where do we start?"),
    };
    const row = ([name, about, file]) => `<li><div class="x"><b>${name}</b><small>${about}</small></div><a class="fx-set-link" href="#" style="font-family:var(--font-mono)">${file}${icon("external")}</a></li>`;
    return P.section("Workflows", SHOWN[state] ? SHOWN[state]() : `<ul class="fx-setrows">${WORKFLOWS.map(row).join("")}</ul>`);
  }

  function budget(state) {
    if (state === "No budget") return P.section("Daily budget", `<p>$8.42 spent today <span class="fx-set-line" style="display:inline">No budget is set: no limit.</span></p>`);
    const reached = state === "Budget reached";
    const lifted = state === "Budget lifted";
    const over = reached || lifted;
    const line = reached ? "Reached: no new task starts and runs hold until 00:00 UTC." : lifted ? "Lifted for today by an admin." : "Resets at 00:00 UTC. Once it is reached, no new task starts and runs hold.";
    return P.section("Daily budget", `<div class="stack" style="gap:8px"><p>${over ? "$25.38" : "$8.42"} of $25.00 spent today</p><div class="fx-meter ${reached ? "reached" : ""}" role="meter" aria-label="Daily budget spent"><i style="width:${over ? 100 : 34}%"></i></div>${P.line(line)}</div>`);
  }

  /** The page's sections, in the app's order. */
  function sections(state, n) {
    if (state === "Config unreadable") {
      const noPool = P.factoryEmpty("No runner pool yet", `fact cannot read <code>${P.FILE}</code>, which declares the pools. Once it is fixed, connect a runner here.`, split("Fix with AI", { variant: "destructive", size: "sm", to: ["chat"] }));
      return errorBox(`Could not read ${P.FILE}: line 14: mapping values are not allowed here`) + P.runnersSection(noPool) + P.repositories({}, n) + workflows("Workflows error") + P.dangerZone({}, n);
    }
    const runners = P.runnersSection(P.poolCard("docker", { keys: ["mbp", "build"] }, n));
    return runners + P.repositories({}, n) + budget(state) + workflows(state) + P.dangerZone({}, n);
  }

  const NOTE = {
    "Refreshing from GitHub": `<p class="fx-refreshing" role="status">${dot("running")}Refreshing from GitHub…</p>`,
    "Could not refresh": callout("error", "error", `Could not refresh from GitHub: showing fact's last copy. <button class="fx-btn link" style="height:auto;padding:0">Try again</button>`),
  };
  const ACTIONS = {
    "Edit in review": { edit: "review" },
    "Draft edit": { edit: "draft" },
    "Starting AI edit": { pending: true },
    "AI edit error": {},
  };

  function draw(state, n) {
    if (state === "Loading") return P.wrap(P.head("", n) + loading("Loading the settings…", { page: true }), n);
    if (state === "Error") return P.wrap(P.head("", n) + errorBox("Could not load the settings: the API did not answer."), n);
    if (state === "Member or visitor") {
      const words = `<b>Settings are an admin's.</b> A member, a viewer or a public visitor who opens <code>/projects/${DATA.project}/settings</code> lands on ${DATA.project}'s Home instead, and sees no Settings tab.`;
      return P.wrap(callout("neutral", "info", words, `<a class="fx-set-link" href="#"${go("project-home")}>Open Home →</a>`), n);
    }
    const actions = P.headActions(ACTIONS[state]);
    const failed = state === "AI edit error" ? actionError("Could not start the AI edit: the API did not answer.") : "";
    return P.wrap(P.head(actions, n) + failed + (NOTE[state] ?? "") + sections(state, n), n);
  }

  screen({
    id: "settings",
    area: "Settings",
    name: "Settings",
    tab: "Settings",
    note: "What an admin operates here, runners and repositories, then a short look at the configuration, which is code in .fact/: every change goes through GitHub, by hand or with AI edit. Only the project's admins open it.",
    states: ["Default", "Refreshing from GitHub", "Could not refresh", "Edit in review", "Draft edit", "Starting AI edit", "AI edit error", "Config unreadable", "Workflows loading", "Workflows error", "No workflow files", "Budget reached", "Budget lifted", "No budget", "Member or visitor", "Loading", "Error"],
    desktop: (state) => draw(state, false),
    phone: (state) => draw(state, true),
  });
})();
