// Settings: Repositories (web/src/components/settings/repositories-section.tsx, confirm-repository.tsx, sync-labels.tsx,
// repository-setup/setup-checklist.tsx): a row per repository, opened when it needs something: an admin's confirmation,
// or the setup checks that did not pass, advice only, with fact's one action, Sync labels.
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
  /** atlas-docs once confirmed and set up. */
  const DOCS_SET = CHECKS.filter(([id]) => id !== "labels" && id !== "ci").map(([id, title]) => [id, title, "passed", ""]);

  /** The labels row's action: Sync labels, its answer or its error under it. */
  function syncLabels(sync, n) {
    const answer = { done: `<p class="fx-help" role="status" style="color:var(--ink)">3 of 18 labels changed</p>`, error: actionError("Could not sync the labels: the GitHub App lacks issues: write.") }[sync] ?? "";
    return `<div class="stack" style="gap:8px;align-items:${n ? "flex-start" : "flex-end"}">${btn("Sync labels", { size: "sm", icon: "sync", pending: sync === "pending" })}${answer}</div>`;
  }
  /** The checks that did not pass, a row each, then the passed ones on one line. */
  function checklist(checks, { sync, n, synced } = {}) {
    const done = ([id, , status]) => status === "passed" || (id === "labels" && synced);
    const row = ([id, title, status, message]) =>
      `<li class="${n ? "narrow" : ""}"><div class="x"><b>${title}${status === "unknown" ? ` ${chip("queued", "Unknown")}` : ""}</b><span class="msg">${message}</span></div>${id === "labels" ? syncLabels(sync, n) : ""}${P.link("Open on GitHub")}</li>`;
    const passed = checks.filter(done).map(([, title]) => title).join(", ");
    return `<ul class="fx-setrows" aria-label="Setup checks">${checks.filter((c) => !done(c)).map(row).join("")}</ul>${passed ? `<p class="fx-help">Passed: ${passed}</p>` : ""}`;
  }
  /** A repository's row: its name and facts, its state's chip, then what it needs under a rule at the left. */
  const repository = (name, facts, state, body, open) =>
    `<li><details class="fx-repo"${open ? " open" : ""}><summary><div class="x"><code>${name}</code><small>${facts}</small></div>${state}${icon("more")}</summary><div class="in">${body}</div></details></li>`;

  const REFUSED = `Confirming it needs admin on ${DOCS} on GitHub, which ${DATA.me.login} does not have`;
  /** What a repository waiting for its confirmation shows: o.can (Ada may), o.pending, o.error. */
  function confirmation(o, n) {
    const button = btn("Confirm", { size: "sm", icon: "confirm", disabled: !o.can, pending: o.pending });
    const shown = o.can ? button : P.tipped(button, REFUSED, n ? "left" : "right");
    const side = `<div class="stack" style="gap:8px;align-items:${n ? "flex-start" : "flex-end"}">${shown}${o.error ? actionError("Could not confirm it: GitHub did not answer.") : ""}</div>`;
    const words = `<div class="stack" style="gap:4px;flex:1;min-width:0"><p>No run gets a token for this repository until a project admin who is admin on <code>${DOCS}</code> on GitHub confirms it.</p>${o.can ? "" : `<p class="fx-help">${REFUSED}</p>`}</div>`;
    const pad = o.can ? "" : `<div style="height:${n ? 64 : 48}px"></div>`;
    return `<div style="display:flex;gap:12px;flex-direction:${n ? "column" : "row"}">${words}${side}</div>${pad}`;
  }

  /** The Repositories section, for this screen and the whole page. s: a state of STATES. */
  function repositories(s, n) {
    const read = !s.setup;
    const advice = s.synced ? 2 : 3;
    const home = repository(HOME, "Home · tasks come from GitHub Issues here", read ? chip("waiting", `${advice} suggestions`) : "", read ? checklist(CHECKS, { ...s, n }) : P.line("Setup not read yet."), read);
    const waits = s.confirm && s.confirm !== "error";
    const docsBody = waits ? confirmation(s.confirm, n) + checklist(DOCS_CHECKS, { n }) : read ? checklist(DOCS_SET, { n }) : P.line("Setup not read yet.");
    const docs = repository(DOCS, "docs", waits ? chip("waiting", "To confirm") : read ? chip("passed", "All set") : "", docsBody, waits);
    const errors = (s.setup === "error" ? errorBox("Could not read the repository setup: the API did not answer.") : "") + (s.confirm === "error" ? errorBox("Could not read the repositories waiting for confirmation: the API did not answer.") : "");
    return P.section("Repositories", `<ul class="fx-setrows" aria-label="Repositories">${home}${docs}</ul>${errors}`);
  }
  P.repositories = repositories;

  /** Each state: what waits for a confirmation (null: nothing) and how the setup reads. */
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

  const draw = (state, n) => P.wrap(P.head(P.headActions(), n) + repositories(STATES[state], n), n);

  screen({
    id: "settings-repositories",
    area: "Settings",
    name: "Settings: Repositories",
    tab: "Settings",
    note: "How each of the project's repositories is set up on GitHub, as advice: fact changes no setting there, except its own labels. A repository the config names waits here until an admin of it confirms it.",
    states: Object.keys(STATES),
    desktop: (state) => draw(state, false),
    phone: (state) => draw(state, true),
  });
})();
