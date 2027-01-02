// Account: the header's user menu (web/src/components/shell/user-menu.tsx), a popover from 1024 px and a sheet on a
// phone, and the keyboard shortcuts' dialog it opens (shortcuts-help.tsx).
(() => {
  addIcons({ bell: '<path d="M10.268 21a2 2 0 0 0 3.464 0"/><path d="M3.262 15.326A1 1 0 0 0 4 17h16a1 1 0 0 0 .74-1.673C19.41 13.956 18 12.499 18 8A6 6 0 0 0 6 8c0 4.499-1.411 5.956-2.738 7.326"/>' });

  // who the session is, as `describe` names them, and what the menu offers them
  const WHO = {
    "Factory admin": { name: "Ada Lovelace", detail: "Signed in with GitHub", avatar: avatar("AL"), own: ["API tokens", "Admin"] },
    Member: { name: "Grace Hopper", detail: "Signed in with GitHub", avatar: avatar("GH"), own: ["API tokens"] },
    "Signed in by email": { name: "factory admin", detail: "Signed in with an email link", avatar: avatar("FA"), own: ["API tokens", "Admin"] },
    "Local session": { name: "Local session", detail: "fact dev on this machine", avatar: `<span class="fx-avatar local">${icon("user")}</span>`, own: ["API tokens", "Admin"] },
    "Public visitor": { name: "Not signed in", detail: "Public view, read only", avatar: `<span class="fx-avatar local">${icon("user")}</span>`, own: [], visitor: true },
  };
  const OWN = { "API tokens": ["apiTokens", "api-tokens"], Admin: ["admin", "admin"] };
  const THEMES = [["themeLight", "Light"], ["themeDark", "Dark"], ["themeSystem", "System"]];
  const TICK = `<svg class="fx-icon tick" aria-hidden="true"><use href="#i-copied"/></svg>`;
  const SWITCH = (on) => `<span class="fx-switch ${on ? "on" : ""}"><span class="track"></span></span>`;

  const who = (w) => `<div class="who">${w.avatar}<span><b>${w.name}</b><span class="cap">${w.detail}</span></span></div>`;
  const item = (name, label, extra = "", to) => `<div class="item"${to ? go(to) : ""}>${icon(name)}${label}${extra}</div>`;
  const SEP = '<div class="sep"></div>';

  // Notify this device: the switch, or why this browser has none (web/src/components/shell/notify-device.tsx)
  const WHY_NOT = {
    blocked: "This browser blocks fact's notifications. Allow them in the browser's settings for this site.",
    homeScreen: "Here, only an app on the Home Screen can notify you. Tap Share, then Add to Home Screen, and open fact from there.",
    unsupported: "This browser cannot show fact's notifications.",
  };
  const notifyEnd = (notify) => (notify in WHY_NOT ? "" : SWITCH(notify === "on"));
  const notifyWhy = (notify, padding) => (notify in WHY_NOT ? `<div class="cap" style="padding:${padding}">${WHY_NOT[notify]}</div>` : "");

  // Install fact: only where the browser offers it, or an iPhone's or iPad's how-to (web/src/components/shell/install-app.tsx)
  const installHow = (install, padding) => (install === "homeScreen" ? `<div class="cap" style="padding:${padding}">Tap Share, then Add to Home Screen.</div>` : "");

  /** The menu's groups, in the spec's order: who, API tokens, Admin apart, the theme, Install fact, Notify this device, shortcuts, Sign out. */
  function popover(w, notify, install) {
    const own = w.own.map((label) => SEP + item(OWN[label][0], label, "", OWN[label][1])).join("");
    const themes = THEMES.map(([name, label], i) => `<div class="item"${i === 0 ? ' style="font-weight:500"' : ""}>${icon(name)}${label}${i === 0 ? TICK : ""}</div>`).join("");
    const app = install ? SEP + item("install", "Install fact") + installHow(install, "0 8px 6px") : "";
    const device = w.visitor ? "" : SEP + item("bell", "Notify this device", notifyEnd(notify)) + notifyWhy(notify, "0 8px 6px");
    const shortcuts = SEP + item("shortcuts", "Keyboard shortcuts", `<span class="kbds">${kbd("?")}</span>`);
    const session = SEP + (w.visitor ? item("user", "Sign in", "", "login") : item("signOut", "Sign out", "", "login"));
    return `<div class="fx-popover fx-menu" role="menu" style="width:264px;padding:0 4px 4px">${who(w)}${own}${SEP}<div class="grp">Theme</div>${themes}${app}${device}${shortcuts}${session}</div>`;
  }

  /** On a phone: a sheet, no keyboard shortcuts, fact's version at its foot. */
  function phoneSheet(w, notify, install) {
    const own = w.own.map((label) => ({ html: `<div class="it"${go(OWN[label][1])}>${icon(OWN[label][0])}<span>${label}</span></div>` }));
    const themes = THEMES.map(([name, label], i) => (i === 0 ? { html: `<div class="it" aria-current="true">${icon(name)}<span>${label}</span>${TICK}</div>` } : { row: [name, label] }));
    const app = install ? [{ html: `<div class="it">${icon("install")}<span>Install fact</span></div>${installHow(install, "0 12px 6px")}` }] : [];
    const device = w.visitor ? [] : [{ html: `<div class="it">${icon("bell")}<span>Notify this device</span>${notifyEnd(notify)}</div>${notifyWhy(notify, "0 12px 6px")}` }];
    const session = w.visitor ? { html: `<div class="it"${go("login")}>${icon("user")}<span>Sign in</span></div>` } : { row: ["signOut", "Sign out"], danger: true };
    return sheet([{ html: who(w) }, ...own, { title: "Theme" }, ...themes, ...app, ...device, session, { html: `<div class="mono">${DATA.version}</div>` }], "Account");
  }

  // `?`: the shortcuts of every page, then the page's own
  const GO_IN = [[["g", "h"], "Go to Home"], [["g", "t"], "Go to Tasks"], [["g", "r"], "Go to Runs"], [["g", "n"], "Go to Insights"], [["g", "s"], "Go to Settings"]];
  const GO_OUT = [[["g", "h"], "Go to Home"], [["g", "t"], "Go to Projects"], [["g", "r"], "Go to Runs"]];
  const REST = [[["g", "p"], "Open the project switcher"], [["?"], "Show the keyboard shortcuts"], [["/"], "Search or run a command"], [["⌘", "K"], "Search or run a command"]];
  const section = (title, keys) =>
    `<section class="stack" style="gap:4px"><h5 class="fx-label" style="margin:0">${title}</h5><dl class="fx-keys">${keys.map(([k, label]) => `<dt>${k.map(kbd).join("")}</dt><dd>${label}</dd>`).join("")}</dl></section>`;
  const shortcuts = (inProject) => {
    const sections = section("Everywhere", [...(inProject ? GO_IN : GO_OUT), ...REST]) + (inProject ? section("Tasks", [[["c"], "New task"]]) : section("Chats", [[["c"], "New chat"]]));
    return `<div class="mk-backdrop"><div class="fx-popover fx-dialog" role="dialog"><div class="row" style="justify-content:space-between"><h4 style="font-size:18px;line-height:28px">Keyboard shortcuts</h4>${btn("", { variant: "ghost", size: "icon-sm", icon: "close", aria: "Close" })}</div>${sections}</div></div>`;
  };

  /** The page under the menu: atlas's Tasks, quietly. */
  const rows = () => DATA.tasks.slice(0, 5).map((t) => ({ cells: [`${taskRef(t.key)} ${t.title}`, chip(t.status, t.step ?? "Ready")], to: ["task"] }));
  const under = () => page(`${pageHead("Tasks")}${table(["Task", "State"], rows())}`);
  const phoneUnder = () => `<h2 style="font-size:24px;line-height:32px">Tasks</h2>${list(DATA.tasks.slice(0, 5).map((t) => ({ title: t.title, facts: [dot(t.status), t.step ?? "Ready", mono(t.key)], to: ["task"] })))}`;

  const MENU_STATES = {
    ...Object.fromEntries(Object.keys(WHO).map((k) => [k, [k, "off"]])),
    "Install fact offered": ["Factory admin", "off", "offered"],
    "Notify this device on": ["Factory admin", "on"],
    "Notifications blocked": ["Member", "blocked"],
    "iPhone outside the Home Screen": ["Member", "homeScreen", "homeScreen"],
    "Notify, not supported": ["Member", "unsupported"],
  };
  const SHORTCUT_STATES = { "Keyboard shortcuts": true, "Keyboard shortcuts, outside a project": false };
  const desktop = (state) => {
    if (state in SHORTCUT_STATES) return under() + shortcuts(SHORTCUT_STATES[state]);
    const [w, notify, install] = MENU_STATES[state];
    return under() + `<div class="mk-float" style="top:52px;right:16px">${popover(WHO[w], notify, install)}</div>`;
  };
  const phone = (state) => {
    if (state in SHORTCUT_STATES) return phoneUnder() + shortcuts(SHORTCUT_STATES[state]);
    const [w, notify, install] = MENU_STATES[state];
    return phoneUnder() + phoneSheet(WHO[w], notify, install);
  };

  screen({
    id: "account-menu",
    area: "Account and admin",
    name: "User menu and keyboard shortcuts",
    tab: "Tasks",
    note: "The avatar at the header's top right: who is signed in and how, their own pages, the theme, installing fact, this device's notifications, the shortcuts and Sign out. On a phone it is a sheet.",
    states: [...Object.keys(MENU_STATES), ...Object.keys(SHORTCUT_STATES)],
    desktop,
    phone,
  });
})();
