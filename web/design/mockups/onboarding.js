// Onboarding: a new project's setup at /projects/<project>/onboarding (web/src/routes/onboarding.tsx,
// components/onboarding/): its chat with the agent up to the PR's merge, then Connect a runner. One thing at a time,
// and nothing of fact's insides: no run, stage, log or cost.
(() => {
  /** A `Callout` as the app draws it: its icon and text in one growing group, then its actions. */
  const note = (tone, name, html, action = "") => `<div class="fx-callout ${tone}" role="${tone === "error" ? "alert" : "status"}"><span class="grow">${icon(name)}<span>${html}</span></span>${action}</div>`;
  const NAME = DATA.projects.find((p) => p.status === "onboarding").name;
  const REPO = `acme/${NAME}`;
  const P = typeof SETTINGS_PARTS === "undefined" ? null : SETTINGS_PARTS;

  const turn = (html, age = "2 minutes ago") => `<div class="fx-turn"><span class="who"><b>Agent</b><span>${age}</span></span><div class="fx-prose stack" style="gap:8px">${html}</div></div>`;
  const you = (text) => `<div class="fx-msg-user"><span class="cap">You</span><div>${text}</div></div>`;
  const live = (label, seconds) => `<div class="fx-live"><b>Agent</b><span class="now">${dot("running", "pulse")}${label}<span class="t">${seconds}</span></span></div>`;
  const FOUND = turn(
    `<p>I read ${mono(REPO)} and wrote fact's config. Here is how it builds and tests, and where each command came from:</p><ul><li>Setup: <code>pnpm install --frozen-lockfile</code>, from <code>.github/workflows/ci.yml</code></li><li>Lint: <code>pnpm lint</code>, from <code>ci.yml</code></li><li>Test: <code>pnpm test</code>, from <code>ci.yml</code></li><li>Build: <code>pnpm build</code>, from <code>package.json</code></li></ul><p>Your tests need PostgreSQL, so I added it: a sandbox of the project's own, built on fact's image.</p><p><b>1.1</b> CI runs on Node 22. Should runs use it too? Recommended: yes.<br><b>1.2</b> ${mono("pnpm test:e2e")} needs a browser. Leave it out of the test step? Recommended: yes.</p>`,
  );
  const CHOICES = `<div class="row" role="group" aria-label="Answer the questions" style="flex-wrap:wrap;gap:8px">${btn("Take every recommendation", { size: "sm" })}${btn("1.1 yes", { size: "sm" })}${btn("1.2 yes", { size: "sm" })}</div>`;
  const ANSWERED = you("Take every recommendation.") + turn("<p>Done: runs use Node 22, and the test step is <code>pnpm test</code> alone. fact's check passes. Open the PR when you are ready.</p>", "just now");

  /** The files the agent writes, folded under the chat. */
  const files = (open = false) => {
    const diff = (path, lines) => `<div class="fx-surface fx-diffcard"><div class="fh"><span>${path}</span><span class="fx-tag muted" style="margin-left:auto">+${lines.length}</span></div><div class="fx-diff">${lines.map((l) => `<div class="add">+${l}</div>`).join("")}</div></div>`;
    const project = diff(".fact/project.yaml", ["fact: ~0.28.3", "extends: stock", "tasks: github"]);
    const repo = diff(".fact/repo.yaml", ["setup: pnpm install --frozen-lockfile", "lint: pnpm lint", "test: pnpm test", "build: pnpm build", "sandbox: .fact/sandbox/Dockerfile"]);
    return `<details class="fx-folded"${open ? " open" : ""}><summary>Show the files fact writes</summary><div>${project}${repo}</div></details>`;
  };

  /** A button off, with why in its tooltip, shown open. */
  const why = (html, text) => `<span style="position:relative;display:inline-flex">${html}<span class="fx-tip" style="position:absolute;bottom:calc(100% + 6px);right:0;width:288px;z-index:5">${text}</span></span>`;
  const ABANDON = btn("Abandon", { icon: "delete" });
  /** The composer, Abandon at its left; o: placeholder, send (primary), openPr (on, off, none), disabled, tip, abandon. */
  function composer({ placeholder = "Ask for a change…", send = false, openPr = "on", disabled = false, tip = "", abandon = true } = {}) {
    const pr = openPr === "none" ? "" : btn("Open PR", { variant: openPr === "on" ? "default" : "secondary", icon: "pr", disabled: openPr !== "on" });
    const prWithWhy = tip ? why(pr, tip) : pr;
    const field = `<div class="fx-sized"><textarea class="fx-field" rows="2" placeholder="${placeholder}"${disabled ? " disabled" : ""}></textarea></div>`;
    return `<div class="fx-composer">${field}<div class="bar">${abandon ? ABANDON : ""}<span class="sp"></span>${btn("Send", { variant: send ? "default" : "secondary", disabled })}${prWithWhy}</div></div>`;
  }

  const ok = (text) => `<li class="ok">${icon("passed")}${text}</li>`;
  const OPENING = `<div class="fx-act"><div class="h">${dot("running", "pulse")}<b>Opening the PR</b></div><ol>${ok("Pushed 3 files to a branch")}<li class="now">${dot("running", "pulse")}Open the PR <span class="t">4s</span></li></ol></div>`;
  const NOT_OPENED = `<div class="fx-act"><div class="h">${icon("failed", "bad")}<b>The PR was not opened</b>${btn("Try again", { size: "sm", icon: "retry" }).replace('class="fx-btn', 'class="end fx-btn')}</div><ol>${ok("Pushed 3 files to a branch")}<li class="bad">${icon("close")}<span>GitHub refused the PR: the App may not open PRs on ${mono(REPO)}.</span></li></ol></div>`;
  const PR_CARD = `<div class="fx-prcard">${`<svg class="fx-icon lg" style="color:var(--pr-open)" aria-hidden="true"><use href="#i-pr"/></svg>`}<span class="grow"><b>Set up fact</b><span class="cap">${mono(`${NAME} #1`)} · <span style="color:var(--pr-open);font-weight:500">Open</span></span></span>${btn("Review PR", { variant: "default", after: "external" })}</div><div class="fx-mergewait" role="status">${dot("running", "pulse")}Waiting for the PR to be merged</div>`;

  /** Nothing open (`StartAgain`): why, and Set it up. */
  const startAgain = (problem) => {
    const why = problem
      ? `<b>The config on the default branch does not work yet.</b> .fact/project.yaml: its fact range ~0.29 does not include this version, 0.28.3. fact can fix it in a new PR.`
      : `<b>${NAME} is not set up.</b> No setup is open: it did not start, or the setup PR was closed without merging.`;
    return `<div class="stack" style="gap:8px">${note("attention", "error", why, btn("Set it up", { variant: "default", icon: "ai" }))}<div>${ABANDON}</div></div>`;
  };
  const abandonDialog = (hasPr) =>
    dialog(
      `Abandon ${NAME}?`,
      `<div class="stack" style="gap:8px;font-size:14px"><p>The project is deleted from fact, and its setup ends. This cannot be undone.</p>${hasPr ? checkbox("Also close the PR on GitHub", true) : '<p class="cap" style="font-size:14px">The repository stays as it is.</p>'}</div>`,
      btn("Cancel") + btn(`Abandon ${NAME}`, { variant: "destructive", icon: "delete" }),
    );

  // the setup's states: what the conversation shows, then the composer under it, then an overlay
  const CHAT = {
    "Reading the repository": () => [live("Thinking…", "14s"), composer({ openPr: "off", disabled: true })],
    "Your turn": () => [FOUND + CHOICES + files(), composer({ placeholder: "Say how you build and test, or ask a question…", send: true, openPr: "off" })],
    "Ready to open the PR": () => [FOUND + ANSWERED + files(), composer()],
    "The files shown": () => [FOUND + ANSWERED + files(true), composer()],
    "Not valid yet": () => [FOUND + ANSWERED.replace("fact's check passes. Open the PR when you are ready.", "fact's check fails: <code>sandbox:</code> names a file I have not written yet. I am adding it.") + files(), composer({ send: true, openPr: "off", tip: ".fact/ does not pass its checks yet" })],
    "Opening the PR": () => [FOUND + ANSWERED + OPENING + files(), composer({ openPr: "off", disabled: true })],
    "PR not opened": () => [FOUND + ANSWERED + NOT_OPENED + files(), composer({ openPr: "off", tip: "The PR was not opened: Try again, or ask the agent for a change" })],
    "Waiting for the merge": () => [FOUND + ANSWERED + PR_CARD + files(), composer({ placeholder: "Ask for a change to this PR…", openPr: "none" })],
    "A member reads": () => [FOUND + ANSWERED + PR_CARD + files(), composer({ placeholder: "Ask for a change to this PR…", openPr: "none", disabled: true, abandon: false })],
    "Abandon asks first": () => [FOUND + ANSWERED + PR_CARD + files(), composer({ placeholder: "Ask for a change to this PR…", openPr: "none" }), abandonDialog(true)],
  };
  const OTHER = {
    "Merged, config not valid": () => startAgain(true),
    "PR closed, nothing open": () => startAgain(false),
    "Abandon, no PR": () => startAgain(false) + abandonDialog(false),
  };

  /** Live (`ProjectLive`): Connect a runner, the panel of Settings without Close, or Open for a member. */
  function liveView(state) {
    const admin = state !== "Live: a member";
    const connected = state === "Live: runner connected";
    const sub = admin ? "Connect a runner, and fact starts on its tasks." : "An admin of the project connects a runner, then fact starts on its tasks.";
    const title = `<div class="stack" style="gap:4px"><h1 style="font-size:30px;line-height:36px">${NAME} is live</h1><p class="cap" style="font-size:14px;line-height:20px">${sub}</p></div>`;
    if (!admin) return title + `<div>${btn(`Open ${NAME}`, { variant: "default", to: ["project-home"] })}</div>`;
    const panel = P ? P.connectPanel({ where: "A Linux server", connected }).replace(/<button[^>]*aria-label="Close"[^]*?<\/button>/, "").replaceAll(DATA.project + " / docker", `${NAME} / docker`).replaceAll(`${DATA.project}/docker`, `${NAME}/docker`) : note("neutral", "info", "Connect a runner: the panel of Settings.");
    const next = connected
      ? btn(`Open ${NAME}`, { variant: "default", to: ["project-home"] })
      : btn("Connect later", { to: ["project-home"] }) + `<span class="cap" style="font-size:14px">fact starts no task until a runner connects. You can connect one later in Settings.</span>`;
    return `${title}${panel}<div class="row" style="flex-wrap:wrap;gap:12px">${next}</div>`;
  }

  const LIVE = ["Live: connect a runner", "Live: runner connected", "Live: a member"];
  const TITLE = (size) => `<h1 style="font-size:${size}px;line-height:${size + 6}px">Set up ${NAME}</h1>`;
  const body = (state) => {
    if (state === "Loading") return TITLE(30) + loading("Loading the setup…", { page: true });
    if (state === "Error") return TITLE(30) + errorBox("Could not load the setup.");
    if (OTHER[state]) return TITLE(30) + OTHER[state]();
    const [conv, comp, over = ""] = CHAT[state]();
    return `${TITLE(30)}<div class="fx-setup-chat"><div class="conv">${conv}</div>${comp}</div>${over}`;
  };
  const desktop = (state) => {
    if (LIVE.includes(state)) return `<div class="fx-page stack" style="max-width:896px;gap:24px">${liveView(state)}</div>`;
    return `<div class="fx-page stack" style="max-width:896px;flex:1;gap:16px;padding-bottom:40px">${body(state)}</div>`;
  };
  const phone = (state) => (LIVE.includes(state) ? liveView(state) : body(state).replaceAll("font-size:30px;line-height:36px", "font-size:24px;line-height:32px"));

  screen({
    id: "onboarding",
    area: "Sign in and onboarding",
    name: "Onboarding: set up a project",
    frame: "setup",
    project: "widgets",
    note: "The first page a new project's person sees: an agent writes fact's config with them, they open its PR and merge it on GitHub, then connect a runner. One thing at a time.",
    states: [...Object.keys(CHAT), ...Object.keys(OTHER), ...LIVE, "Loading", "Error"],
    desktop,
    phone,
    narrow: (state) => ({ title: LIVE.includes(state) ? `${NAME} is live` : `Set up ${NAME}` }),
  });
})();
