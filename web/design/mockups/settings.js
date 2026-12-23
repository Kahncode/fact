// Settings: a project's Settings tab, an admin's (web/src/routes/settings.tsx, components/settings/): its config, read
// from its home's .fact/ and shown read-only, one section after another, then its runners and the Danger zone. The
// sections with states of their own are screens of their own: settings-repositories, -runners, -connect, -danger.
(() => {
  const P = SETTINGS_PARTS;
  const WF = ".fact/workflows/standard.yaml";

  function general(n, f) {
    const tracker = `GitHub Issues on <code>${f ? "acme/factory" : "acme/atlas"}</code>`;
    const pairs = [["Name", mono(f ? "_factory" : DATA.project)], ["Task tracker", tracker], ["fact versions", mono("~0.28.0")], ["Plan workflow", mono("plan")], ["Agent harnesses", "In each workflow's code"]];
    return P.section("General", P.fields(pairs, n), f ? "" : P.pen());
  }

  const REPOS = [
    ["acme/atlas", "home · main", ["setup: pnpm install", "lint: pnpm lint", "test: pnpm test"]],
    ["acme/atlas-docs", "docs · main", ["setup: uv sync", "build: uv run mkdocs build"]],
  ];
  function repositories(f) {
    const row = ([name, line, commands]) => `<li class="stack" style="gap:6px"><span><code>${name}</code> <span class="fx-set-line" style="display:inline">${line}</span></span>${P.codeList(commands)}</li>`;
    return P.section("Repositories", `<ul class="stack" style="gap:12px;margin:0;padding:0;list-style:none" aria-label="Repositories">${REPOS.map(row).join("")}</ul>${f ? "" : `<a class="fx-set-link" href="#"${go("settings-repositories")}>Repository setup →</a>`}`, f ? "" : P.pen());
  }

  const STAGES = [
    ["implement", "Claude Code", "Opus", "<code>.fact/prompts/implement.md</code>", P.unset],
    ["checks", P.unset, P.unset, "<code>.fact/prompts/fix.md</code>", "3"],
    ["review", "Claude Code", "Sonnet", "<code>.fact/prompts/review.md</code>", P.unset],
    ["wait_for_ci", P.unset, P.unset, P.unset, "2"],
  ];
  function stages(n) {
    if (n) return list(STAGES.map(([stage, harness, model, prompt, retries]) => ({ title: mono(stage), facts: [harness, model, prompt, `retries ${retries}`].filter((x) => x !== P.unset && x !== `retries ${P.unset}`) })));
    return table(["Stage", "Harness", "Model", "Prompt", ["Retries", "num"]], STAGES.map(([stage, ...rest]) => [`<code>${stage}</code>`, ...rest]));
  }
  const wfHead = (name, path, from, f) =>
    `<div class="row" style="justify-content:space-between;flex-wrap:wrap"><h3>${name} <code class="cap" style="font-size:14px;font-weight:400">${path}</code>${from ? ` <span class="cap" style="font-size:14px;font-weight:400">from fact's stock workflows</span>` : ""}</h3>${f ? "" : P.pen(path)}</div>`;
  function workflows(state, n, f) {
    const intro = f ? "" : P.line("Each workflow's file opens on GitHub with its pencil; edit the config with Edit on GitHub at the top of the page.");
    const SHOWN = {
      "Workflows loading": () => loading("Loading the workflows…"),
      "Workflows error": () => errorBox("Could not load the workflows."),
      "No workflow files": () => empty("folder", "No workflow files", "Where do we start?"),
    };
    if (SHOWN[state]) return P.section("Workflows", intro + SHOWN[state](), P.pen());
    const takes = P.fields([["Takes", P.codeList(["type:feature", "type:bug", "type:chore"])], ["Complexities", P.codeList(["trivial", "standard", "complex"])]], n);
    const ship = `<section class="stack" style="gap:8px" aria-label="Change set ship"><h4 style="font:500 14px/20px var(--font-sans)">Change set <code>ship</code></h4>${P.fields([["Auto-merge", "Off"], ["Merge method", "squash"]], n)}</section>`;
    const standard = `<article class="stack" style="gap:12px" aria-label="standard">${wfHead("standard", WF, false, f)}${takes}${stages(n)}${ship}</article>`;
    const plan = `<article class="stack" style="gap:12px" aria-label="plan">${wfHead("plan", ".fact/workflows/plan.yaml", true, f)}${P.line("Every stage keeps its code's prompt and retries.")}</article>`;
    return P.section("Workflows", intro + standard + plan, f ? "" : P.pen());
  }

  function budget(state, n) {
    const reached = state === "Budget reached";
    const pairs = [
      ["Budget", "$25.00 a day"],
      ["Spent today", `${reached ? "$25.38 of $25.00 (102%)" : "$8.42 of $25.00 (34%)"} <span class="fx-set-line" style="display:inline">since 00:00 UTC</span>`],
      ["Unknown cost", "2 steps reported no cost: they count nothing"],
      ["State", reached ? "Reached: no new task starts and runs hold until 00:00 UTC" : "Under the budget"],
    ];
    return P.section("Daily budget", P.fields(pairs, n));
  }
  const experiments = (n) => P.section("Experiments", P.fields([["implement-model", P.codeList(["opus 50%", "sonnet 50%"])], ["review-prompt", P.codeList(["short 30%", "long 70%"])]], n));

  /** The factory project's Runner pools, in place of Runners. */
  const factoryPool = (n) => P.section("Runner pools", P.fields([["Pool", `<code>_factory/default</code> <span class="fx-set-line" style="display:inline">docker</span>`], ["Priority", "0"], ["Max concurrent runs", "4"], ["Active runs", "1 of 4"]], n), "");
  const factoryNote = () =>
    `<div class="stack" style="gap:12px;align-items:flex-start">${P.line("The factory project ships with fact: its config changes only with an upgrade, and its runner pools are the factory setting <code>pools</code>. Connect and pause its runners in Admin, Pools.")}${btn("Open Pools", { size: "sm", icon: "pools", to: ["admin"] })}</div>`;

  /** The page's sections, in the app's order. */
  function sections(state, n) {
    const f = state === "Factory project";
    if (state === "Config unreadable") {
      const noPool = P.factoryEmpty("No runner pool yet", `fact cannot read <code>${P.FILE}</code>, which declares the pools. Once it is fixed, connect a runner here.`, split("Fix with AI", { variant: "destructive", size: "sm", to: ["chat"] }));
      return errorBox(`Could not read ${P.FILE}: line 14: mapping values are not allowed here`) + workflows("Workflows error", n, false) + P.runnersSection(noPool) + P.dangerZone({}, n);
    }
    const runners = f ? factoryPool(n) : P.runnersSection(P.poolCard("docker", { keys: ["mbp", "build"] }, n));
    const zone = f ? "" : P.dangerZone({}, n);
    return (f ? factoryNote() : "") + general(n, f) + repositories(f) + workflows(state, n, f) + runners + budget(state, n) + experiments(n) + zone;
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
    if (state === "Error") return P.wrap(P.head("", n) + errorBox("Could not load the settings."), n);
    if (state === "Member or visitor") {
      const words = `<b>Settings are an admin's.</b> A member, a viewer or a public visitor who opens <code>/projects/${DATA.project}/settings</code> lands on ${DATA.project}'s Home instead, and sees no Settings tab.`;
      return P.wrap(callout("neutral", "info", words, `<a class="fx-set-link" href="#"${go("project-home")}>Open Home →</a>`), n);
    }
    const factory = state === "Factory project";
    const actions = factory ? "" : P.headActions(ACTIONS[state]);
    const failed = state === "AI edit error" ? `<p class="fx-help err" role="alert">Could not start the AI edit: the API did not answer.</p>` : "";
    return P.wrap(P.head(actions, n) + failed + (NOTE[state] ?? "") + sections(state, n), n);
  }

  screen({
    id: "settings",
    area: "Settings",
    name: "Settings",
    tab: "Settings",
    note: "A project's configuration, read from its .fact/ in git and shown read-only: every change goes through GitHub, by hand or with AI edit. Only the project's admins open it.",
    states: ["Default", "Refreshing from GitHub", "Could not refresh", "Edit in review", "Draft edit", "Starting AI edit", "AI edit error", "Config unreadable", "Workflows loading", "Workflows error", "No workflow files", "Budget reached", "Factory project", "Member or visitor", "Loading", "Error"],
    desktop: (state) => draw(state, false),
    phone: (state) => draw(state, true),
  });
})();
