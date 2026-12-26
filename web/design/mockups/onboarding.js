// Onboarding: a new project's setup at /projects/<project>/onboarding (web/src/routes/onboarding.tsx,
// components/onboarding/): a checklist that ticks itself, one step open at a time. The GitHub App reached the home at
// creation; then its `.fact/project.yaml` must read, written by the person's own agent from the prompt the page gives;
// then a runner connects. Nothing of fact's insides: no run, stage, log or cost.
(() => {
  /** A `Callout` as the app draws it: its icon and text in one growing group, then its actions. */
  const note = (tone, name, html, action = "") => `<div class="fx-callout ${tone}" role="${tone === "error" ? "alert" : "status"}"><span class="grow">${icon(name)}<span>${html}</span></span>${action}</div>`;
  const NAME = DATA.projects.find((p) => p.status === "onboarding").name;
  const REPO = `acme/${NAME}`;
  const P = typeof SETTINGS_PARTS === "undefined" ? null : SETTINGS_PARTS;

  const PROBLEM = "project acme declares fact '~0.27' in .fact/project.yaml; this factory runs fact 0.28.0: move its range in .fact/project.yaml and its workflows to it";
  const prompt = (fix) =>
    (fix
      ? `fact cannot read the \`.fact/\` on \`main\` of \`${REPO}\`, in this checkout, so the project \`${NAME}\` is not live yet. fact is a software factory: it turns a repository's tasks into reviewed pull requests, running coding agents through the workflows \`.fact/\` names. Your job is to fix \`.fact/\` so fact can read it.\n\nWhat fact says:\n\n\`\`\`text\n${PROBLEM}\n\`\`\`\n\n`
      : `You are setting up fact on \`${REPO}\`, in this checkout. fact is a software factory: it turns a repository's tasks into reviewed pull requests, running coding agents through the workflows its \`.fact/\` folder names. Your job is to write that folder so fact can run this project's tasks.\n\n`) +
    `fact's docs for agents, at the version this factory runs (fact 0.28.0):\n\n- What fact is, and its terms: https://app.sofact.dev/docs/agents/0.28.0-3f9c1b7a2e/fact.md\n- What goes in \`.fact/\`: https://app.sofact.dev/docs/agents/0.28.0-3f9c1b7a2e/project-folder.md\n- The rules and the schema of \`project.yaml\`: https://app.sofact.dev/docs/agents/0.28.0-3f9c1b7a2e/config.md\n- What the stock image holds, and how to add to it: https://app.sofact.dev/docs/agents/0.28.0-3f9c1b7a2e/sandboxes.md\n- The check: https://app.sofact.dev/docs/agents/0.28.0-3f9c1b7a2e/check.md\n- Examples that pass the check: https://app.sofact.dev/docs/agents/0.28.0-3f9c1b7a2e/examples.md\n\nRead them before you write anything, and write for that version only. For a workflow of the project's own, which most projects do not need, read https://app.sofact.dev/docs/agents/0.28.0-3f9c1b7a2e/workflows.md too.\n\nStart from these files, written for the project \`${NAME}\`. Its tasks are the GitHub issues of \`${REPO}\`. Its runs go to the runner pool \`default\`; keep it.\n\n\`.fact/project.yaml\`:\n\n\`\`\`yaml\nname: ${NAME}\nfact: '>=0.28'\nextends: stock\n…\n\`\`\`\n\nBefore you push, run fact's check at this factory's version. It needs only \`uv\`, nothing of fact installed:\n\n\`\`\`sh\nuvx --python 3.15 --from 'fact-sdk @ git+https://github.com/Kahncode/fact@3e1f9c2…#subdirectory=sdk' fact-check .fact\n\`\`\``;
  const agentPrompt = (fix) => `<div class="fx-agentprompt"><div class="paste"><span>Paste this into your coding agent, in your checkout of ${mono(REPO)}.</span>${btn("Copy prompt", { variant: "default", size: "sm", icon: "copy" })}</div><pre aria-label="The prompt">${prompt(fix).replaceAll("<", "&lt;")}</pre></div>`;
  const waiting = (webhooks) => `<div class="fx-waiting" role="status"><span>${dot("running", "pulse")}Waiting for ${mono(".fact/")} on ${mono("main")}</span>${webhooks ? "" : btn("Check again", { size: "sm", icon: "sync" })}</div>`;
  const problem = note("error", "failed", `<b>The ${mono(".fact/project.yaml")} on ${mono("main")} does not read.</b> ${PROBLEM}. Give your agent this prompt to fix it.`);

  const unread = note("error", "failed", `<b>fact could not read ${mono(REPO)} on GitHub.</b> cannot read .fact/project.yaml of ${REPO}: GitHub answered 502`);

  /** The checklist: each step a dot and its title, the open one unfolded under it. */
  const step = (state, title, body = "") => {
    const status = { done: "passed", open: "running", todo: "queued" }[state];
    const open = state === "open" || (body && state === "done");
    return `<li${state === "open" ? ' aria-current="step"' : ""}><div class="h">${dot(status)}<span>${title}</span></div>${open && body ? `<div class="body">${body}</div>` : ""}</li>`;
  };
  const steps = (config, runner) => `<ol class="fx-steps">${step("done", `fact reaches ${mono(REPO)}`)}${config}${runner}</ol>`;
  const configOpen = ({ fix = false, down = false, webhooks = true } = {}) => step("open", `${mono(".fact/project.yaml")} reads on ${mono("main")}`, `${down ? unread : ""}${fix ? problem : ""}${agentPrompt(fix)}${waiting(webhooks && !down)}`);
  const configDone = step("done", `${mono(".fact/project.yaml")} reads on ${mono("main")}`);
  const ABANDON = `<div>${btn("Abandon", { icon: "delete" })}</div>`;
  const abandonDialog = dialog(
    `Abandon ${NAME}?`,
    `<div class="stack" style="gap:8px;font-size:14px"><p>The project is deleted from fact. This cannot be undone.</p><p class="cap" style="font-size:14px">The repository stays as it is, with any pull request your agent opened.</p></div>`,
    btn("Cancel") + btn(`Abandon ${NAME}`, { variant: "destructive", icon: "delete" }),
  );

  /** Connect a runner: the panel of Settings without Close, then Connect later or Open; a member is sent to the project. */
  function runnerBody(state) {
    if (state === "Live: a member") return `<p class="cap" style="font-size:14px">An admin of the project connects a runner, then fact starts on its tasks.</p><div>${btn(`Open ${NAME}`, { variant: "default", icon: "enter", to: ["project-home"] })}</div>`;
    const connected = state === "Live: runner connected";
    const panel = P ? P.connectPanel({ where: "A Linux server", connected }).replace(/<button[^>]*aria-label="Close"[^]*?<\/button>/, "").replaceAll(DATA.project + " / docker", `${NAME} / docker`).replaceAll(`${DATA.project}/docker`, `${NAME}/docker`) : note("neutral", "info", "Connect a runner: the panel of Settings.");
    const next = connected
      ? btn(`Open ${NAME}`, { variant: "default", icon: "enter", to: ["project-home"] })
      : btn("Connect later", { icon: "scheduled", to: ["project-home"] }) + `<span class="cap" style="font-size:14px">fact starts no task until a runner connects. You can connect one later in Settings.</span>`;
    return `${panel}<div class="row" style="flex-wrap:wrap;gap:12px">${next}</div>`;
  }

  const SETUP = {
    "Waiting for .fact/": () => steps(configOpen(), step("todo", "Connect a runner")) + ABANDON,
    "No webhooks: Check again": () => steps(configOpen({ webhooks: false }), step("todo", "Connect a runner")) + ABANDON,
    "The config pushed does not read": () => steps(configOpen({ fix: true }), step("todo", "Connect a runner")) + ABANDON,
    "The home cannot be read": () => steps(configOpen({ down: true }), step("todo", "Connect a runner")) + ABANDON,
    "A member reads": () => steps(configOpen(), step("todo", "Connect a runner")),
    "Abandon asks first": () => steps(configOpen(), step("todo", "Connect a runner")) + ABANDON + abandonDialog,
  };
  const LIVE = ["Live: connect a runner", "Live: runner connected", "Live: a member"];
  const live = (state) => steps(configDone, step(state === "Live: runner connected" ? "done" : "open", "Connect a runner", runnerBody(state)));

  const title = (state, size) => {
    const isLive = LIVE.includes(state);
    const sub = isLive && state !== "Live: a member" ? `<p class="cap" style="font-size:14px;line-height:20px">Connect a runner, and fact starts on its tasks.</p>` : "";
    return `<div class="stack" style="gap:4px"><h1 style="font-size:${size}px;line-height:${size + 6}px">${isLive ? `${NAME} is live` : `Set up ${NAME}`}</h1>${sub}</div>`;
  };
  const body = (state, size) => {
    if (state === "Loading") return title(state, size) + loading("Loading the setup…", { page: true });
    if (state === "Error") return title(state, size) + errorBox("Could not load the setup: the API did not answer.");
    return title(state, size) + (LIVE.includes(state) ? live(state) : SETUP[state]());
  };
  const desktop = (state) => `<div class="fx-page stack" style="max-width:896px;gap:24px">${body(state, 30)}</div>`;
  const phone = (state) => body(state, 24);

  screen({
    id: "onboarding",
    area: "Sign in and onboarding",
    name: "Onboarding: set up a project",
    frame: "setup",
    project: "widgets",
    note: "The first page a new project's person sees: a checklist that ticks itself. Their own coding agent writes fact's config from the prompt the page gives, they merge it on GitHub, then they connect a runner. A home that already reads opens on the runner step.",
    states: [...Object.keys(SETUP), ...LIVE, "Loading", "Error"],
    desktop,
    phone,
    narrow: (state) => ({ title: LIVE.includes(state) ? `${NAME} is live` : `Set up ${NAME}` }),
  });
})();
