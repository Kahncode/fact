// Project problems (docs/spec/project-problems.md): the banner on every page of a project, and nowhere else in it.
// Closed, the default, it is one line: the most severe problem, its action at the right, how many more. Opened, each
// other problem is a line of its own under it. A line that does not fit is cut, and shows whole in place once pressed,
// as every banner's (`css/components.css`). `HOME_PARTS.problems(names, o)` draws it; `BANNERS` holds each, closed.
(() => {
  const H = HOME_PARTS;
  const small = (label, name, to) => btn(label, { size: "sm", icon: name, to });
  /** A banner's button, its refusal beside it when `o.refused` gives the API's reason. */
  const act = (label, what, o) => (o.refused ? actionError(`Could not ${what}: ${o.refused}`) : "") + small(label, "start");
  const resume = (o) => act("Resume", "resume", o);
  const aiFix = (o) => split("Fix", { variant: "destructive", size: "sm", to: ["chat"], ...o.start });

  /** Each problem: its line, the error as sent in it, and its actions, an admin's. */
  const PROBLEMS = {
    misconfigured: {
      tone: "error", icon: "error",
      title: "Runner not set up: <code>studio-mac</code>, pool <code>docker</code>: harness codex needs CODEX_API_KEY, which is not set there: run <code>fact runner configure</code> on the machine, or on GitHub runners, set it in the repository's Actions secrets",
      actions: resume,
    },
    codeError: {
      tone: "error", icon: "error",
      title: "Workflow code error stops pool <code>docker</code>: <a href=\"#\">.fact/workflows/standard.py, line 41</a>: TypeError: Workflow.gate() got an unexpected keyword argument 'level'",
      actions: (o) => aiFix(o) + resume(o),
    },
    refused: {
      tone: "attention", icon: "error",
      title: "Newest <code>.fact/</code> refused, runs use the previous version: <a href=\"#\">.fact/workflows/standard.py, line 42</a>: NameError: name 'review_gate' is not defined",
      actions: aiFix,
    },
    accessRefused: {
      tone: "error", icon: "error",
      title: `GitHub refuses fact a repository of ${DATA.project}: nothing in this project runs until fact can read it. <a href="#"${go("settings")}>Check access</a>: project ${DATA.project}: cannot read its home acme/atlas: it is private, or does not exist`,
      actions: () => "",
    },
    noRunner: {
      tone: "error", icon: "error",
      title: "No runner connected: nothing in this project runs until a machine joins the project's pool.",
      actions: () => small("Connect a runner", "settings", ["settings"]),
    },
    signInsDiffer: {
      tone: "attention", icon: "error",
      title: "Machines of pool <code>docker</code> sign in differently: <code>studio-mac</code> lacks Codex. Run <code>fact runner configure</code> there: until then, no run that needs it goes to this pool.",
      actions: () => small("Open Runners", "settings", ["settings"]),
    },
    redBranch: {
      tone: "attention", icon: "error",
      title: '<code>main</code> is red in acme/atlas: <a href="#">test (2/2)</a> and <a href="#">lint</a> failed on <a href="#">85c997c</a>',
      actions: aiFix,
    },
    budget: {
      tone: "attention", icon: "held",
      title: "Work waits for the daily budget until 00:00 UTC: $41.12 of $40.00 spent today, and no subscription can take it",
      actions: (o) => act("Lift for today", "lift it", o),
    },
    reserve: {
      tone: "attention", icon: "held",
      title: "Work waits for usage until Dec 24, 2026, 4:01 AM, no runner pool can take it: Claude Code on <code>linux</code>, five-hour window at 91% (reserve 10%)",
      actions: () => small("Open Runners", "settings", ["settings-runners", "Every harness paused"]),
    },
    paused: {
      tone: "neutral", icon: "held",
      title: `<b>${DATA.project} is paused</b>: fact starts nothing by itself. <a href="#"${go("runs")}>1 run</a> still open.`,
      actions: resume,
    },
    pausedQuiet: {
      tone: "neutral", icon: "held",
      title: `<b>${DATA.project} is paused</b>: fact starts nothing by itself.`,
      actions: resume,
    },
  };

  /** One problem's line: its icon, its text cut to what fits (`whole`: pressed, all of it), its action at the right. */
  const line = (p, o, more = "") =>
    `<div class="fx-pline${o.whole ? " whole" : ""}">${icon(p.icon)}<span class="t">${p.title}</span><span class="acts">${o.readOnly ? "" : p.actions(o)}${more}</span></div>`;

  /** The banner of `names`, most severe first. o: { open, whole (its line pressed), readOnly (no actions), refused (the API's reason), start (Fix's, `split`) }. */
  H.problems = (names, o = {}) => {
    const [first, ...others] = names.map((name) => PROBLEMS[name]);
    const toggle = others.length ? btn(`+${others.length}<span class="w"> more</span>`, { variant: "ghost", size: "sm", after: "picker" }).replace("<button", `<button aria-expanded="${Boolean(o.open)}"`) : "";
    const rest = o.open ? others.map((p) => line(p, { ...o, whole: false })).join("") : "";
    return `<div class="fx-callout fx-banner fx-problems ${first.tone === "neutral" ? "" : first.tone}" role="status">${line(first, o, toggle)}${rest}</div>`;
  };
  for (const name of Object.keys(PROBLEMS)) H.BANNERS[name] = H.problems([name]);

  /** The states of a project's Home that a problem makes: each its banner, and what its Queue shows (`QUEUES`). */
  const SEVERAL = ["misconfigured", "redBranch", "budget"];
  H.PROBLEM_STATES = {
    "No runner connected": { html: H.BANNERS.noRunner, q: "noRunner", quiet: true },
    "Repository refused by GitHub": { html: H.BANNERS.accessRefused, q: "noRunner", quiet: true },
    "Machine not set up": { html: H.BANNERS.misconfigured, q: "paused" },
    "Machine not set up, whole": { html: H.problems(["misconfigured"], { whole: true }), q: "paused" },
    "Several problems": { html: H.problems(SEVERAL), q: "paused" },
    "Several problems, open": { html: H.problems(SEVERAL, { open: true }), q: "paused" },
    "Several problems, no admin": { html: H.problems(SEVERAL, { open: true, readOnly: true }), q: "paused" },
    "Machines sign in differently": { html: H.BANNERS.signInsDiffer, q: "busy" },
    "Default branch red": { html: H.BANNERS.redBranch, q: "busy" },
    "Daily budget reached": { html: H.BANNERS.budget, q: "budgetPaused" },
    "Work waits for usage": { html: H.BANNERS.reserve, q: "runsPaused" },
    "Workflow code error": { html: H.BANNERS.codeError, q: "paused" },
    "Workflow code error, whole": { html: H.problems(["codeError"], { whole: true }), q: "paused" },
    "Newest .fact/ refused": { html: H.BANNERS.refused, q: "busy" },
    "Resume refused": { html: H.problems(["paused"], { refused: "the API answered 503 Service Unavailable" }), q: "paused" },
    "Lift for today refused": { html: H.problems(["budget"], { refused: "the API answered 503 Service Unavailable" }), q: "budgetPaused" },
    "Fix: no runner connected": { html: H.problems(["refused"], { start: { only: true } }), q: "busy", over: agentDialog("Fix", "fix", NO_RUNNER) },
    "Fix: the prompt": { html: H.problems(["refused"], { start: { agent: true } }), q: "busy", over: agentDialog("Fix", "fix") },
  };
})();
