// The banners every signed-in page can carry, under the header (web/src/components/shell/*-banner.tsx): a new version
// deployed, the factory halted (Release for a factory admin, which opens its reason form under it), an upgrade.
(() => {
  const banner = (tone, name, html, action = "") => `<div class="fx-callout ${tone} fx-banner" role="status"><span class="grow">${icon(name)}<span>${html}</span></span>${action}</div>`;

  const NEW_VERSION = banner("", "info", "A new version of fact is available. Reload to use it.", btn("Reload", { size: "sm", icon: "sync" }));
  const HALT_LINE = `<b>The factory is halted</b> since Dec 23, 2026, 9:40 AM by ada: “a bad release” Nothing new starts; runs already going carry on.`;
  const halted = (admin) => banner("error", "held", HALT_LINE, admin ? btn("Release", { size: "sm", icon: "start" }) : "");
  const UPGRADE = banner("attention", "sync", "fact is upgrading to a new version. Work resumes by itself once it is in place.");

  /** `ReleaseForm`, opened from the banner: why the factory may start work again. */
  const releaseForm = (value = "") =>
    `<div class="fx-banner-form"><div class="fx-actform" style="max-width:640px"><label class="fx-label">Why release it</label>${textarea("", { rows: 3, value })}<div class="fx-limit-row"><span class="fx-help">Every pool fills again at once.</span><span class="fx-help">${value.length} / 2000</span></div><div class="row">${btn("Release", { variant: "default", size: "sm", icon: "start", disabled: !value })}${btn("Cancel", { size: "sm" })}</div></div></div>`;

  const BANNERS = {
    "New version": () => NEW_VERSION,
    "Factory halted": () => halted(false),
    "Factory halted, factory admin": () => halted(true),
    "Releasing the factory": () => halted(true).replace(/<button[^]*<\/button>/, "") + releaseForm("The release is rolled back."),
    Upgrading: () => UPGRADE,
    "Every banner at once": () => NEW_VERSION + halted(true) + UPGRADE,
  };

  /** The page under the banners: a project's Home, quietly. */
  const under = () => {
    const rows = DATA.tasks.filter((t) => ["needs-you", "running"].includes(t.state)).map((t) => ({ cells: [`${taskRef(t.key)} ${t.title}`, chip(t.status, t.step)], to: ["task"] }));
    return page(`${pageHead(DATA.project)}${sectionHead("Needs you and running", rows.length, ["All tasks", "tasks"])}${table(["Task", "State"], rows)}`);
  };
  const phoneUnder = () => {
    const rows = DATA.tasks.filter((t) => ["needs-you", "running"].includes(t.state)).map((t) => ({ title: t.title, facts: [dot(t.status), t.step, mono(t.key)], to: ["task"] }));
    return `${sectionHead("Needs you and running", rows.length)}${list(rows)}`;
  };
  // on a phone the banner spans the main column's width, above the page
  const phoneBanner = (state) => `<div class="mk-fill"><div style="display:flex;flex-direction:column">${BANNERS[state]()}</div><div class="stack" style="padding:16px;gap:16px">${phoneUnder()}</div></div>`;

  screen({
    id: "banners",
    area: "Sign in and onboarding",
    name: "Banners on every page",
    tab: "Home",
    note: "What every signed-in page may carry under its header: a deploy happened, the factory is halted, or it is upgrading. None reloads or acts on its own.",
    states: Object.keys(BANNERS),
    desktop: (state) => BANNERS[state]() + under(),
    phone: phoneBanner,
  });
})();
