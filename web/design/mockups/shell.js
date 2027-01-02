// The master mockup's registry and the app's frame around every screen. Each area's file calls screen({...});
// start.js draws the page.
//
// screen({ id, area, name, note, frame, tab, states, desktop, phone, narrow, ready })
//   id       unique, the address of the screen: mockups.html#<id>/<state>
//   area     one of AREAS: where the page's menu lists it
//   frame    "project" (a project's tabs, the default), "home" (Home's tabs), "setup" (a project being onboarded: its
//            name in the header, no tabs), "plain" (the header, no tab row: Projects, Admin, Account) or "bare" (no
//            frame: sign-in, a page before the app)
//   project  optional: the project the frame names, when not DATA.project (an onboarding project)
//   tab      the tab it sits under: a project's (Home, Inbox, Chats, Tasks, Runs, Insights, Improve, Settings) or Home's
//            (Overview, Inbox, Chats, Insights)
//   states   the states it can be in, by name; the first is shown first. Every state a person can meet is one: empty,
//            loading, error, each status, a dialog or a sheet open, a viewer without the right, a public visitor
//   desktop  state => the HTML under the header, from 1024 px: usually one page(...)
//   phone    state => the HTML of the narrow layout, between its header and its bottom bar (390 px wide)
//   narrow   optional state => { title, line, back, bottomBar }: the narrow header shows Back and `title` over `line`
//            (a detail page) when `back` is set; `bottomBar: false` hides the bottom bar (a chat, a step); `newChat`
//            puts New chat where the chats icon is (an open chat)
//   frameFor optional state => { tabs: false } to draw a state without its tab row and bottom bar (Home before a
//            first project), or { tab } to draw it under another tab
//   ready    optional (root, state) => runs after each draw, `root` the stage, for a screen's own behaviour
//
// A state whose name starts with "Public visitor" is drawn in the public view's frame: the project's name without the
// switcher, no notifications, Sign in for the avatar, no Settings tab and no counts on its tabs.
// An area split across files shares its parts through one global named after it (`INBOX`, `RUNS_KIT`).

const AREAS = ["Home", "Inbox", "Chats", "Tasks", "Runs", "Insights", "Improve", "Settings", "Projects", "Account and admin", "Sign in and onboarding"];
const SCREENS = [];
const screen = (definition) => SCREENS.push({ frame: "project", states: ["Default"], ...definition });

/** Adds icons for one area: `addIcons({ name: '<path d="..."/>' })`, lucide's paths. */
const addIcons = (more) => Object.assign(ICONS, more);

const PROJECT_TABS = [["Home", "home", "project-home"], ["Inbox", "inbox", "inbox"], ["Chats", "ai", "chats"], ["Tasks", "tasks", "tasks"], ["Runs", "runs", "runs"], ["Insights", "insights", "insights"], ["Improve", "improve", "improve"], ["Settings", "settings", "settings"]];
const HOME_TABS = [["Overview", "home", "home"], ["Inbox", "inbox", "home-inbox"], ["Chats", "ai", "home-chats"], ["Insights", "insights", "home-insights"]];
const BAR_TABS = ["Home", "Inbox", "Chats", "Tasks"];
// What waits on you in the project (its Inbox and Chats tabs), and in every project (the header's inbox and
// chats icons, Home's tabs).
const COUNTS = { Inbox: 4, Chats: 2, everyProject: { Inbox: 7, Chats: 2 } };
/** A tab's count: Inbox and Chats carry theirs, Home's every project's; a public visitor sees none. */
const tabCount = (s, f, label) => (f.visitor ? 0 : s.frame === "home" ? (COUNTS.everyProject[label] ?? 0) : (COUNTS[label] ?? 0));

function sprite() {
  const symbols = Object.entries(ICONS).map(([name, paths]) => `<symbol id="i-${name}" viewBox="0 0 24 24">${paths}</symbol>`);
  symbols.push('<symbol id="i-spin" viewBox="0 0 24 24"><path d="M21 12a9 9 0 1 1-6.219-8.56"/></symbol>');
  return `<svg width="0" height="0" style="position:absolute" aria-hidden="true">${symbols.join("")}</svg>`;
}

/** How a state's frame differs: a public visitor's, or without its tabs. */
const frameOf = (s, state) => ({ visitor: /^Public visitor/.test(state), tabs: true, tab: s.tab, ...(s.frameFor ? s.frameFor(state) : {}) });
const hasTabs = (s, f) => (s.frame === "project" || s.frame === "home") && f.tabs;
const signIn = (narrow) => btn(narrow ? "" : "Sign in", { size: narrow ? "icon-sm" : "sm", variant: "ghost", icon: "user", to: ["login"], aria: narrow ? "Sign in" : undefined });

function tabRow(s, f) {
  if (!hasTabs(s, f)) return "";
  const tabs = (s.frame === "home" ? HOME_TABS : PROJECT_TABS).filter(([label]) => !(f.visitor && label === "Settings"));
  const item = ([label, name, id]) => {
    const on = label === f.tab;
    const count = tabCount(s, f, label) ? badge(tabCount(s, f, label)) : "";
    const apart = label === "Settings" ? ' class="apart"' : "";
    return `<li${apart}><a href="#"${go(id)}${on ? ' aria-current="page"' : ""}>${icon(name)}${label}${count}${on ? LOOP : ""}</a></li>`;
  };
  return `<ul class="fx-tabs mk-tabs">${tabs.map(item).join("")}</ul>`;
}

/** Whether the screen is a project's: elsewhere the chats icon goes to Home's Chats. */
const inProject = (s) => s.frame !== "home" && s.frame !== "plain";

function wideHeader(s, f) {
  const where = s.frame === "project" || s.frame === "setup" ? s.project ?? DATA.project : "Home";
  const switcher = f.visitor ? `<span class="mk-switcher"><b>${where}</b></span>` : `<button class="fx-btn ghost mk-switcher"${go("projects")}><b>${where}</b>${icon("navGroup")}</button>`;
  const search = `<span class="fx-search"><input class="fx-field sm" placeholder="Search or run a command"><kbd class="fx-kbd">/</kbd></span>`;
  /** The header's icons: what waits on you in every project, from every page. */
  const counter = (label, name, to) => `<span class="mk-bell"><button class="fx-btn ghost icon-sm" aria-label="${label}"${go(to)}>${icon(name, "lg")}</button>${COUNTS.everyProject[label] ? `<span class="mk-bell-n">${badge(COUNTS.everyProject[label])}</span>` : ""}</span>`;
  const inbox = counter("Inbox", "inbox", "home-inbox") + counter("Chats", "ai", f.tab === "Chats" || !inProject(s) ? "home-chats" : "chat-popup");
  const you = f.visitor ? signIn(false) : inbox + avatar(DATA.me.initials);
  const top = `<div class="toprow">${switcher}<span style="margin-left:auto"></span>${search}<button class="fx-btn ghost icon-sm" style="font-family:var(--font-mono)">?</button>${you}</div>`;
  return `<header class="fx-header"><div class="logo"${go("home")}>${pencil("logomark")}</div><div class="main">${top}${tabRow(s, f)}</div></header>`;
}

/** A screen at desktop width: the header, then its page, then the version line. */
function desktopFrame(s, state) {
  if (s.frame === "bare") return `<div class="mk-desk fx-shell">${s.desktop(state)}</div>`;
  return `<div class="mk-desk fx-shell">${wideHeader(s, frameOf(s, state))}${s.desktop(state)}<p class="mk-version">${DATA.version}</p></div>`;
}

function narrowHeader(s, n, f) {
  const left = n.back ? `<span class="ib" aria-label="Back to ${n.title}">${icon("back", "lg")}</span>` : `<span class="ib"${go("home")}>${pencil("logomark", 32)}</span>`;
  const where = n.back
    ? `<span class="where"><b>${n.title}</b><span>${n.line ?? s.project ?? DATA.project}</span></span>`
    : `<span class="where"><b>${s.frame === "project" || s.frame === "setup" ? s.project ?? DATA.project : "Home"}${f.visitor ? "" : " ▾"}</b><span>${n.title ?? f.tab ?? s.name}</span></span>`;
  const you = f.visitor ? signIn(true) : avatar(DATA.me.initials);
  const newChat = `<span class="ib" role="button" aria-label="New chat"${go("chat", "New chat")}>${icon("add")}</span>`;
  const chats = f.visitor || f.tab === "Chats" ? "" : `<span class="ib chats" role="button" aria-label="Chats"${inProject(s) ? go("chat-popup", "Your turn") : go("home-chats")}>${icon("ai")}${badge(COUNTS.everyProject.Chats)}</span>`;
  return `<header class="fx-nbar">${left}${where}<span class="ib">${icon("search")}</span>${n.newChat ? newChat : chats}<span class="ib">${you}</span></header>`;
}

function bottomBar(s, f) {
  if (!hasTabs(s, f)) return "";
  const tabs = s.frame === "home" ? HOME_TABS : PROJECT_TABS.filter(([label]) => BAR_TABS.includes(label));
  const inMore = s.frame === "project" && !BAR_TABS.includes(f.tab);
  const item = ([label, name, id]) => {
    const count = tabCount(s, f, label) ? badge(tabCount(s, f, label)) : "";
    return `<a href="#"${go(id)}${label === f.tab ? ' aria-current="page"' : ""}><span class="ic">${icon(name)}${count}</span>${label}</a>`;
  };
  const more = s.frame === "project" ? `<a href="#"${inMore ? ' aria-current="page"' : ""}><span class="ic">${icon("menu")}</span>More</a>` : "";
  return `<nav class="fx-bbar">${tabs.map(item).join("")}${more}</nav>`;
}

/** A screen in the narrow layout: a phone of 390 by 844. */
function phoneFrame(s, state) {
  const body = s.phone ? s.phone(state) : `<div class="mk-nophone">No narrow layout drawn for this screen yet.</div>`;
  if (s.frame === "bare") return `<div class="mk-phone"><main class="mk-phone-main">${body}</main></div>`;
  const n = { bottomBar: true, ...(s.narrow ? s.narrow(state) : {}) };
  const f = frameOf(s, state);
  const bar = n.bottomBar ? bottomBar(s, f) : "";
  return `<div class="mk-phone">${narrowHeader(s, n, f)}<main class="mk-phone-main">${body}</main>${bar}</div>`;
}

/** Draws each pencil image from its two masks, as `PencilImage` does; SVG masks, since a file:// page refuses CSS ones. */
let pencils = 0;
function drawPencils(root) {
  root.querySelectorAll(".fx-pencil[data-name]:empty").forEach((el) => {
    const layers = [["accent", "sage"], ["line", "ink"]].map(([layer, color]) => {
      const id = `pencil-${++pencils}`;
      const href = `../public/brand/pencil/${el.dataset.name}-${layer}.webp`;
      return `<mask id="${id}" mask-type="alpha"><image href="${href}" width="100%" height="100%" preserveAspectRatio="xMidYMid meet"/></mask><rect width="100%" height="100%" style="fill:var(--${color})" mask="url(#${id})"/>`;
    });
    el.innerHTML = `<svg aria-hidden="true">${layers.join("")}</svg>`;
  });
}
