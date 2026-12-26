// Settings: Repositories to confirm and Repository setup (web/src/components/settings/repository-confirmations.tsx,
// repository-setup.tsx, repository-setup/setup-checklist.tsx): a repository waiting for an admin of it, and one
// checklist per repository, advice only, with fact's one action, Sync labels.
(() => {
  const P = SETTINGS_PARTS;
  const HOME = "acme/atlas";
  const DOCS = "acme/atlas-docs";
  const LABELS_ADVICE = "Of fact's 18 labels, 3 missing (fact:idea, fact:auto-merge, fact:needs-review): Sync labels fixes it.";

  /** atlas's checks: [id, title, status, message]. */
  const CHECKS = [
    ["access", "GitHub App access", "passed", `The GitHub App reaches ${HOME} with contents, pull_requests, checks, actions write.`],
    ["merge", "Merge method", "passed", "Squash merging: on, as fact's workflows need."],
    ["delete", "Delete head branches", "advice", "Turn on Automatically delete head branches: each merged task branch stays behind otherwise."],
    ["labels", "fact's labels", "advice", LABELS_ADVICE],
    ["ci", "CI checks .fact/", "passed", "The CI workflow ci.yaml runs fact's .github/actions/check on each PR."],
    ["rules", "Default branch rules", "unknown", "main has branch protection, whose required reviews the App cannot read: check fact[bot] may merge."],
    ["secrets", "Secret scanning", "advice", "Turn on Push protection: GitHub then refuses a push carrying a known token, a second guard behind fact's own check of each push."],
  ];
  const DOCS_CHECKS = [
    ["access", "GitHub App access", "advice", `The GitHub App is not installed on ${DOCS}: install it there.`],
    ["merge", "Merge method", "unknown", "The GitHub App could not read it: not installed on this repository."],
  ];
  const STATUS = { passed: ["passed", "Passed"], advice: ["waiting", "Advice"], unknown: ["queued", "Unknown"] };

  /** The labels row's action: Sync labels, its answer or its error under it. */
  function syncLabels(sync, n) {
    const answer = { done: `<p class="fx-help" role="status" style="color:var(--ink)">3 of 18 labels changed</p>`, error: actionError("Could not sync the labels: the GitHub App lacks issues: write.") }[sync] ?? "";
    return `<div class="stack" style="gap:8px;align-items:${n ? "flex-start" : "flex-end"}">${btn("Sync labels", { size: "sm", icon: "sync", pending: sync === "pending" })}${answer}</div>`;
  }
  function checklist(checks, { sync, n, synced } = {}) {
    const row = ([id, title, status, message]) => {
      const [tone, label] = id === "labels" && synced ? STATUS.passed : STATUS[status];
      const text = id === "labels" && synced ? "All 18 of fact's labels are there." : message;
      const action = id === "labels" ? syncLabels(sync, n) : "";
      return `<li style="${n ? "flex-direction:column;gap:6px" : ""}">${chip(tone, label)}<div class="body"><b style="font-size:14px;font-weight:500">${title}</b><span class="msg">${text}</span><a href="#">Open on GitHub ${icon("external")}</a></div>${action}</li>`;
    };
    return `<ul class="fx-setup" aria-label="Setup checks">${checks.map(row).join("")}</ul>`;
  }
  const setupSection = (repo, roles, checks, more) =>
    P.section(`Repository setup · ${repo}`, P.line(`<code>${repo}</code>, the project's ${roles}. Advice only: fact changes no setting here, you do on GitHub.`) + checklist(checks, more), "");

  const REFUSED = `Confirming it needs admin on ${DOCS} on GitHub, which ${DATA.me.login} does not have`;
  /** Repositories to confirm: o.can (Ada may), o.pending, o.error. */
  function confirmations(o, n) {
    const button = btn("Confirm", { size: "sm", icon: "confirm", disabled: !o.can, pending: o.pending });
    const shown = o.can ? button : P.tipped(button, REFUSED, n ? "left" : "right");
    const side = `<div class="stack" style="gap:8px;align-items:${n ? "flex-start" : "flex-end"}">${shown}${o.error ? actionError("Could not confirm it: GitHub did not answer.") : ""}</div>`;
    const words = `<div class="stack" style="gap:4px"><code style="font-size:14px">${DOCS}</code>${P.line(`Waits for a project admin who is admin on <code>${DOCS}</code> on GitHub.`)}${o.can ? "" : `<p style="font-size:12px;line-height:16px">${REFUSED}</p>`}</div>`;
    const intro = P.line("The project's config names these repositories, and no run gets a token for one until a project admin who is admin on it on GitHub confirms it.");
    const pad = !o.can && !n ? '<div style="height:48px"></div>' : !o.can ? '<div style="height:64px"></div>' : "";
    return P.section("Repositories to confirm", intro + `<ul class="fx-set-rows ${n ? "narrow" : ""}"><li>${words}${side}</li></ul>` + pad, "");
  }

  /** Each state: what Repositories to confirm shows (null: nothing waits) and how the setup reads. */
  const STATES = {
    Checklist: { confirm: null },
    "Syncing labels": { confirm: null, sync: "pending" },
    "Labels synced": { confirm: null, sync: "done", synced: true },
    "Sync error": { confirm: null, sync: "error" },
    "A repository to confirm": { confirm: { can: true } },
    "Confirming": { confirm: { can: true, pending: true } },
    "Confirm error": { confirm: { can: true, error: true } },
    "Confirm disabled": { confirm: { can: false } },
    "Confirmations error": { confirm: "error" },
    "Reading the setup": { confirm: null, setup: "loading" },
    "Setup error": { confirm: null, setup: "error" },
  };

  function body(state, n) {
    const s = STATES[state];
    const confirm =
      s.confirm === "error" ? errorBox("Could not read the repositories waiting for confirmation: the API did not answer.") : s.confirm ? confirmations(s.confirm, n) : "";
    const docs = s.confirm && s.confirm !== "error";
    let setup;
    if (s.setup === "loading") setup = loading("Reading the repository setup on GitHub…");
    else if (s.setup === "error") setup = errorBox("Could not read the repository setup: the API did not answer.");
    else setup = setupSection(HOME, "home · task repository", CHECKS, { sync: s.sync, synced: s.synced, n }) + (docs ? setupSection(DOCS, "repository", DOCS_CHECKS, { n }) : "");
    return confirm + setup;
  }

  const draw = (state, n) => P.wrap(P.head(P.headActions(), n) + body(state, n), n);

  screen({
    id: "settings-repositories",
    area: "Settings",
    name: "Settings: Repository setup",
    tab: "Settings",
    note: "How each of the project's repositories is set up on GitHub, as advice: fact changes no setting there, except its own labels. A repository the config names waits here until an admin of it confirms it.",
    states: Object.keys(STATES),
    desktop: (state) => draw(state, false),
    phone: (state) => draw(state, true),
  });
})();
