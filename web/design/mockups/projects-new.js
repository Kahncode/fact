// Projects: New project (web/src/routes/new-project.tsx, components/projects/new-project.tsx, repository-picker.tsx,
// first-steps.tsx; docs/spec/ui-home.md, New project and Before the first project). Its first-project page is also
// Home's before there is a project (home.js reads HOME_PARTS.newProject).
(() => {
  const REPOS = [["acme/atlas", "atlas"], ["acme/billing"], ["acme/docs-site"], ["acme/harbor", "harbor"], ["acme/ledger", "ledger"], ["acme/mobile-app"], ["acme/widgets", "widgets"], ["kahncode/fact"]];
  const HOME = "acme/billing";
  const install = `<a class="l" href="#">Install the GitHub App on it</a>`;

  /** The repository picker: a filter, then a card of radios; a project's home is disabled and links to it. */
  function picker({ selected, filter = "", repos = REPOS } = {}) {
    const radioRow = ([name, project]) =>
      `<label class="${project ? "off" : ""}"><input class="fx-radio" type="radio"${name === selected ? " checked" : ""}${project ? " disabled" : ""}><code>${name}</code>${project ? `<span>home of <a href="#"${go("project-home")}>${project}</a></span>` : ""}</label>`;
    const rows = repos.length ? repos.map(radioRow).join("") : `<p>No repository matches <q>${filter}</q>.</p>`;
    return `${field("Filter repositories", { value: filter || undefined })}<fieldset class="fx-repos">${rows}</fieldset><p class="note">Not listed? ${install}.</p>`;
  }
  const PICKER = {
    loading: () => loading("Loading the repositories fact can reach on GitHub…"),
    none: () => `<p class="fx-surface" style="font-size:14px;color:var(--muted-foreground)">The GitHub App reaches no repository you are an admin of yet. <a class="l" href="#">Install it on one</a>.</p>`,
    notSetUp: () => `<div class="stack" style="gap:8px">${errorBox("The GitHub App is not set up: GITHUB_APP_ID and GITHUB_APP_PRIVATE_KEY are missing.").replace(/<button[\s\S]*<\/button>/, "")}<a class="l" href="#" style="font-size:14px">How to set up the GitHub App</a></div>`,
    error: () => errorBox("Could not list the repositories."),
  };
  const homeSection = (body) =>
    `<section><h2>Home repository</h2><p class="note">The repository that will hold the project's <code>.fact/</code> folder.</p>${body}</section>`;

  const rcard = (on, title, help) => `<label class="fx-rcard ${on ? "on" : ""}"><input class="fx-radio" type="radio"${on ? " checked" : ""}><span><b>${title}</b><span>${help}</span></span></label>`;
  const tasks = `<div class="fx-rcards"><h3>Tasks</h3>${rcard(true, `GitHub issues of <code>${HOME}</code>`, "fact runs the issues you label <code>fact:ready</code>, and creates its labels on the repository.")}${rcard(false, "fact's own tasks", "Tasks live in fact only: planned in fact, or scheduled from <code>.fact/schedules/</code>.")}</div>`;
  const SETUP = {
    choose: `<p class="note">Your coding agent writes <code>${HOME}/.fact</code>, from a prompt fact gives you on the next page, and opens a PR for you to merge. You can change any of this later with AI edit in Settings.</p>${tasks}`,
    has: callout("neutral", "info", `<code>${HOME}</code> already has a <code>.fact/</code> folder. fact uses it as it is.`),
    checking: loading(`Checking ${HOME} for a .fact/ folder…`),
  };
  /** The form under a picked home: its name, how it is set up, Create project. */
  function create({ setup = "choose", name = "billing", tooLong = false, pending = false, failed = false } = {}) {
    const help = tooLong ? `<span class="fx-limit"><span class="fx-help err">Too long: 200 characters at most, this has 214.</span><span class="fx-count err">214 / 200</span></span>` : "";
    const nameField = `<div class="stack" style="gap:4px;max-width:384px"><label class="fx-label">Project name</label><input class="fx-field mono ${tooLong ? "error" : ""}" value="${name}">${help}</div>`;
    const off = tooLong || setup === "checking";
    const button = btn("Create project", { variant: "default", icon: "add", disabled: off, pending, to: off || pending ? undefined : ["onboarding"] });
    const err = failed ? errorBox("Could not create the project: a project named billing exists already.").replace(/<button[\s\S]*<\/button>/, "") : "";
    return `<section><h2>Name the project</h2>${nameField}</section><section><h2>Set up the project</h2>${SETUP[setup]}</section><div class="stack" style="gap:12px;align-items:flex-start">${button}${err}</div>`;
  }

  /** The first steps, while the App reaches no repository the person is an admin of (`first-steps.tsx`). */
  const steps = () =>
    `<ol class="fx-steps" aria-label="Steps to your first project"><li><span class="n">1</span><div class="b"><h3>Give fact access to a repository</h3><p class="sm">Install the GitHub App on one you are an admin of. You come back here after.</p>${btn("Install the GitHub App", { variant: "default", after: "external" })}</div></li><li><span class="n">2</span><div class="b"><p>Pick it and name the project</p></div></li><li><span class="n">3</span><div class="b"><p>Connect a runner for its tasks: your computer or a cloud server</p></div></li><li><span class="n">4</span><div class="b"><p>Merge the setup PR</p></div></li></ol>`;
  const lead = `<p class="lead">A project is a GitHub repository fact works on: it reads its issues as tasks and opens pull requests for them.</p>`;
  const body = (html) => `<div class="fx-hp">${html}</div>`;

  /** The page: New project, or "Start your first project" before there is one. */
  const STATES = {
    "Choosing a repository": () => homeSection(picker()),
    "Repository picked": () => homeSection(picker({ selected: HOME })) + create(),
    "Checking the repository": () => homeSection(picker({ selected: HOME })) + create({ setup: "checking" }),
    "Home already has .fact/": () => homeSection(picker({ selected: HOME })) + create({ setup: "has" }),
    "Name too long": () => homeSection(picker({ selected: HOME })) + create({ name: "billing-and-invoicing-service-for-every-region-of-the-company-with-its-own-ledger-".repeat(3).slice(0, 214), tooLong: true }),
    Creating: () => homeSection(picker({ selected: HOME })) + create({ pending: true }),
    "Could not create": () => homeSection(picker({ selected: HOME })) + create({ failed: true }),
    "Repository list loading": () => homeSection(PICKER.loading()),
    "Filter matches nothing": () => homeSection(picker({ filter: "payments", repos: [] })),
    "No GitHub App installed": () => homeSection(PICKER.none()),
    "GitHub App not set up": () => homeSection(PICKER.notSetUp()),
    "Could not list the repositories": () => homeSection(PICKER.error()),
  };
  const firstBody = (mode) => (mode === "steps" ? steps() : lead + homeSection(picker()));
  HOME_PARTS.newProject = {
    firstPage: (mode) => HOME_PARTS.fill(pageHead("Start your first project") + body(firstBody(mode)), "narrow"),
    firstPhone: (mode) => `<h2 style="font-size:24px;line-height:32px">Start your first project</h2>${body(firstBody(mode))}`,
  };

  screen({
    id: "new-project",
    area: "Projects",
    name: "New project",
    frame: "plain",
    note: "Pick the repository fact works on, name the project and say where its tasks come from. Creating it opens its setup.",
    states: Object.keys(STATES),
    desktop: (state) => HOME_PARTS.fill(pageHead("New project") + body(STATES[state]()), "narrow"),
    phone: (state) => `<h2 style="font-size:24px;line-height:32px">New project</h2>${body(STATES[state]())}`,
  });
})();
