// The master mockup's building blocks: each returns the HTML of one of the app's components, drawn with the classes of
// css/components.css and css/product.css. Use these over writing the markup again, so one component looks the same on
// every screen; a component the kit lacks is written with the same classes, and added here once two screens need it.
// Every name, number and event in the mockup is invented.

const esc = (text) => String(text).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
const attrs = (pairs) =>
  Object.entries(pairs)
    .filter(([, value]) => value !== undefined && value !== false && value !== null)
    .map(([name, value]) => (value === true ? ` ${name}` : ` ${name}="${esc(value)}"`))
    .join("");

/** An icon of the app's (`ICONS`, web/src/lib/icons.ts): `icon("inbox")`, `icon("time", "lg")`. */
const icon = (name, cls = "") => `<svg class="fx-icon ${cls}" aria-hidden="true"><use href="#i-${name}"/></svg>`;

/** `data-go` makes anything a link to another screen of the mockup: `go("run", "Failed")`. */
const go = (screenId, state) => ` data-go="${screenId}${state ? `/${slug(state)}` : ""}"`;
const slug = (text) => String(text).toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/(^-|-$)/g, "");

/**
 * A `Button`: `btn("Run now", { variant: "default", icon: "start" })`.
 * variant: default (the page's one primary), secondary, tertiary, destructive, ghost, link; size: sm, lg, icon, icon-sm,
 * icon-xs; kbd: its shortcut; pending: its spinner and disabled; to: `go(...)`'s screen and state, as [id, state].
 */
function btn(label, { variant = "secondary", size = "", icon: name, after, kbd, disabled, pending, to, aria } = {}) {
  const lead = pending ? `<svg class="fx-icon fx-spin" aria-hidden="true"><use href="#i-spin"/></svg>` : name ? icon(name) : "";
  const tail = (after ? icon(after) : "") + (kbd ? ` <kbd class="fx-kbd">${kbd}</kbd>` : "");
  const target = to ? go(...to) : "";
  return `<button class="fx-btn ${variant} ${size}"${attrs({ disabled: disabled || pending, "aria-busy": pending, "aria-label": aria })}${target}>${lead}${label}${tail}</button>`;
}

/**
 * `MoreActions`: the `⋯` button with a page's, a card's (`sm`) or the composer's (`top`) other actions, and its menu while
 * `open`: rows of [icon, label, danger], the destructive one last, under a rule.
 */
function moreBtn({ rows = [], open = false, sm = false, start = false, top = false, disabled } = {}) {
  const row = (each) => (typeof each === "string" ? each : named(each)); // a row of its own, as HTML
  const named = ([name, label, danger]) => `${danger && rows.length > 1 ? '<div class="sep"></div>' : ""}<div class="item${danger ? " danger" : ""}">${icon(name)}${label}</div>`;
  const place = `position:absolute;z-index:30;width:224px;${top ? "bottom" : "top"}:calc(100% + 4px);${start ? "left" : "right"}:0`;
  const menu = open ? `<div class="fx-popover fx-menu" role="dialog" aria-label="More actions" style="${place}">${rows.map(row).join("")}</div>` : "";
  return `<span style="position:relative;display:inline-flex">${btn("", { size: sm ? "icon-sm" : "icon", icon: "actions", aria: "More actions", disabled })}${menu}</span>`;
}

/** A status: queued, waiting, running, passed, failed (web/src/lib/status.ts's tones). */
const dot = (status, cls = "") => `<i class="fx-dot ${status} ${cls}">${status === "paused" ? icon("held") : ""}</i>`;
/** A `StatusChip`: `chip("running", "Implement")`, small with `{ sm: true }`. */
const chip = (status, label, { sm = true } = {}) => `<span class="fx-chip ${sm ? "sm" : ""}">${dot(status)}${label}</span>`;
/** A tracker label or a small mark: `tag("type:feature")`, quiet with `tag("plan", true)`. */
const tag = (text, muted = false) => `<span class="fx-tag ${muted ? "muted" : ""}">${text}</span>`;
const kbd = (key) => `<kbd class="fx-kbd">${key}</kbd>`;
/** An option of a question an agent asks (`QuestionOptions`), in a `.fx-ask`: [label, why, recommended], numbered from `i` 0. */
const askWords = ([label, why, pick]) => `<span class="t"><b>${label}</b>${pick ? ` <span class="pick">recommended</span>` : ""}<small>${why}</small></span>`;
const askOption = (option, i, off = false) => `<button type="button" class="opt"${off ? " disabled" : ""}>${kbd(i + 1)}${askWords(option)}</button>`;
const mono = (text) => `<span style="font-family:var(--font-mono)">${text}</span>`;
const muted = (text) => `<span class="cap" style="font-size:inherit;line-height:inherit">${text}</span>`;

/** A `Segmented` control: `seg([["Queue", 12], ["All tasks", 86], "Scheduled"], "Queue")`. */
function seg(options, current) {
  const button = (option) => {
    const [label, count] = Array.isArray(option) ? option : [option];
    const n = count === undefined ? "" : ` <b>${count}</b>`;
    return `<button aria-pressed="${label === current}">${label}${n}</button>`;
  };
  return `<div class="fx-seg" role="group">${options.map(button).join("")}</div>`;
}

/** A `FilterChip`: a toggle with an optional count. */
const filter = (label, count, on = false) =>
  `<button class="fx-filter" aria-pressed="${on}">${label}${count === undefined ? "" : ` <b>${count}</b>`}</button>`;

/** The hand-drawn `CountBadge` (the inbox's, a tab's count). */
const BLOB = "M20 2 C 31 1, 39 9, 38 20 C 38 31, 30 39, 19 38 C 8 38, 1 30, 2 19 C 3 9, 10 3, 20 2 Z";
const badge = (value) =>
  `<span class="fx-badge"><svg viewBox="0 0 40 40" preserveAspectRatio="none"><path class="blob" d="${BLOB}"/></svg><span style="position:relative">${value}</span></span>`;

/** The pencil loop around the active tab (`HandCircle`): never anywhere else. */
const LOOP = `<svg class="loop" viewBox="0 0 100 40" preserveAspectRatio="none"><path d="M44 3.2 C 72 2, 96.5 8, 97 19.5 C 97.5 31, 75 37.8, 50 37.5 C 25 37.2, 2.5 31.5, 3 20 C 3.4 9.5, 26 2.4, 57 4.6" stroke-width="1.7" vector-effect="non-scaling-stroke"/><path d="M30 5.5 C 50 3, 80 4.2, 93 12" stroke-width="1.1" opacity=".7" vector-effect="non-scaling-stroke"/></svg>`;

/** A field: `field("Filter tasks…", { size: "sm", width: 220 })`; a value with `value`. */
function field(placeholder, { size = "", width, value, mono: isMono, error, disabled, label, help } = {}) {
  const style = width ? ` style="width:${width}px"` : "";
  const input = `<input class="fx-field ${size} ${isMono ? "mono" : ""} ${error ? "error" : ""}"${style}${attrs({ placeholder, value, disabled })}>`;
  if (!label && !help) return input;
  const helpLine = help ? `<span class="fx-help ${error ? "err" : ""}">${help}</span>` : "";
  return `<div class="stack" style="gap:4px"><label class="fx-label">${label ?? ""}</label>${input}${helpLine}</div>`;
}
/** A search field: its magnifier inside, at the left; `value` what is typed. */
const searchField = (label, placeholder, value = "") =>
  `<span class="fx-searchfield">${icon("search")}<input class="fx-field sm" type="search"${attrs({ "aria-label": label, placeholder, value: value || undefined })}></span>`;
const textarea = (placeholder, { rows = 2, value = "", disabled } = {}) =>
  `<textarea class="fx-field" rows="${rows}"${attrs({ placeholder, disabled })}>${value}</textarea>`;
const select = (label, { size = "sm", width } = {}) =>
  `<span class="fx-selectwrap"><select class="fx-field ${size}"${width ? ` style="width:${width}px"` : ""}><option>${label}</option></select><svg viewBox="0 0 16 16"><path d="M4 6l4 4 4-4z"/></svg></span>`;
const checkbox = (label, checked = false) => `<label class="fx-opt"><input class="fx-check" type="checkbox"${checked ? " checked" : ""}> ${label}</label>`;
const radio = (label, name, checked = false) => `<label class="fx-opt"><input class="fx-radio" type="radio" name="${name}"${checked ? " checked" : ""}> ${label}</label>`;
const toggle = (label, note, on = false) =>
  `<div class="fx-switch ${on ? "on" : ""}"><span>${label}${note ? `<span class="cap"> · ${note}</span>` : ""}</span><span class="track"></span></div>`;

/** A `Callout`: tone neutral, attention, error or success. */
const callout = (tone, name, html, action = "") =>
  `<div class="fx-callout ${tone === "neutral" ? "" : tone}"><span class="grow">${icon(name)}<span>${html}</span></span>${action}</div>`;
/** Why an action was refused: a red line beside its button (`ActionError`). */
const actionError = (text) => `<p class="fx-action-error" role="alert">${text}</p>`;
/** A page or a section that could not load, and why, with Try again (`ErrorState`). */
const errorBox = (text) => `<div class="fx-error" role="alert"><span>${text}</span>${btn("Try again", { size: "sm", icon: "retry" })}</div>`;

/** `Loading`: inside a page, or the whole page (`{ page: true }`). */
const loading = (text, { page = false } = {}) =>
  `<div class="fx-loading ${page ? "page" : ""}" role="status"><span class="ring" aria-hidden="true"></span><span>${text}</span></div>`;

/**
 * `Empty`: a sketch, its title and one line. size: page (all its page or tab shows), section, small (a list among
 * several). Sketches: coffee, seedling, ticked, clock, folder, signpost, boat, cups, factory.
 */
const SKETCH = { coffee: [140, 117], seedling: [143, 114], ticked: [123, 133], clock: [134, 122], folder: [149, 110], signpost: [95, 173], boat: [159, 103], cups: [105, 156], factory: [117, 141] };
function empty(sketch, title, line = "", size = "section") {
  const scale = { page: 2, section: 1, small: 0.5 }[size];
  const [w, h] = SKETCH[sketch].map((n) => Math.round(n * scale));
  const art = `<span class="fx-sketch" aria-hidden="true" style="width:${w}px;height:${h}px">${pencil(sketch)}</span>`;
  return `<div class="fx-empty ${size === "section" ? "" : size}">${art}<p class="t">${title}</p>${line ? `<p class="d">${line}</p>` : ""}</div>`;
}
/** A filter that matched nothing: one quiet line. */
const noMatch = (text) => `<div class="fx-nomatch">${icon("search")}${text} <button>Clear filters</button></div>`;

/** A `PencilImage` (the logomark, a sketch): drawn from its masks once on the stage (shell.js). */
const pencil = (name, size) => `<span class="fx-pencil" data-name="${name}"${size ? ` style="width:${size}px"` : ""}></span>`;

/** A card (`Surface`): `card(html)`, `card(html, "compact")`. */
const card = (html, variant = "") => `<div class="fx-surface ${variant}">${html}</div>`;
/** A `FoldedCard`: a closed card a long narrow page folds what is read less often into, its number at the right. */
const fold = (title, value, html, open = false) =>
  `<details class="fx-fold"${open ? " open" : ""}><summary><b>${title}</b><span class="v">${value}</span>${icon("more")}</summary><div class="body">${html}</div></details>`;
/** A section's heading with its count and its link to everything: `sectionHead("Runs", 4, ["All runs", "runs"])`. */
function sectionHead(title, count, link) {
  const n = count === undefined ? "" : ` <b>${count}</b>`;
  const more = link ? `<a class="fx-link-mono" href="#"${go(link[1], link[2])} style="font-family:var(--font-sans);font-size:12px">${link[0]} →</a>` : "";
  return `<div class="fx-section-h"><h4>${title}${n}</h4>${more}</div>`;
}
/** A page's title row: its h1, then its actions on the right. */
const pageHead = (title, actions = "", sub = "") =>
  `<div class="fx-pagehead"><div class="stack" style="gap:4px"><h1>${title}</h1>${sub}</div><div class="row">${actions}</div></div>`;
/** A page: `page(html)` is wide (1280), `page(html, "narrow")` 896. */
const page = (html, width = "wide") => `<div class="fx-page"${width === "narrow" ? ' style="max-width:896px"' : ""}>${html}</div>`;

/** A task's link to fact's page, and its badge to the tracker: `taskRef("#233")`. */
const taskRef = (key, to = ["task"]) =>
  `<span style="display:inline-flex;align-items:center;gap:2px"><a class="fx-link-mono" href="#"${go(...to)}>${key}</a><a class="fx-ext" href="#" aria-label="Open in the task tracker">${icon("external")}</a></span>`;
/** A PR: its state's colour (open, merged, closed) and its number. */
const prRef = (number, state = "open") => `<a class="fx-pr" href="#"><svg class="fx-icon" style="color:var(--pr-${state})" aria-hidden="true"><use href="#i-pr"/></svg><span>#${number}</span></a>`;
const avatar = (initials) => `<span class="fx-avatar">${initials}</span>`;

/**
 * A `DataTable`: `table(["Task", "State", ["Cost", "num"]], rows)`, each row a list of cells or
 * `{ cells, group, to, selected }`: a `group` row spans the table, `to` makes the row a link ([screen, state]).
 */
function table(columns, rows, { foot } = {}) {
  const th = columns.map((c) => (Array.isArray(c) ? `<th class="${c[1]}">${c[0]}</th>` : `<th>${c}</th>`)).join("");
  const num = (i) => Array.isArray(columns[i]) && columns[i][1] === "num";
  const tr = (row) => {
    if (row.group) return `<tr class="group"><td colspan="${columns.length}">${row.group}</td></tr>`;
    const cells = Array.isArray(row) ? row : row.cells;
    const cls = [row.to ? "row-link" : "", row.selected ? "selected" : ""].join(" ").trim();
    const link = row.to ? go(...row.to) : "";
    return `<tr class="${cls}"${link}>${cells.map((cell, i) => `<td${num(i) ? ' class="num"' : ""}>${cell}</td>`).join("")}</tr>`;
  };
  const tfoot = foot ? `<tfoot><tr>${foot.map((cell, i) => `<td${num(i) ? ' class="num"' : ""}>${cell}</td>`).join("")}</tr></tfoot>` : "";
  return `<div class="fx-wrap"><table class="fx-table"><thead><tr>${th}</tr></thead><tbody>${rows.map(tr).join("")}</tbody>${tfoot}</table></div>`;
}

/** `SideNav`: `sideNav([["Queue", "queue", 3], ["All tasks", "tasks"]], "Queue")`; a group as { group, items }. */
function sideNav(items, current) {
  const link = ([label, name, count], sub = false) =>
    `<li><a href="#" class="${sub ? "sub" : ""}"${label === current ? ' aria-current="page"' : ""}>${icon(name)}${label}${count === undefined ? "" : `<b>${count}</b>`}</a></li>`;
  const entry = (item) =>
    item.group
      ? `<div role="group"><h5>${icon("navGroup")}${item.group}</h5><ul>${item.items.map((i) => link(i, true)).join("")}</ul></div>`
      : `<ul>${link(item)}</ul>`;
  return `<nav class="fx-side">${items.map(entry).join("")}</nav>`;
}

/** `ContentTabs`: `contentTabs(["Prompt", "Transcript"], "Transcript")`. */
const contentTabs = (labels, current) =>
  `<div class="fx-ctabs" role="tablist">${labels.map((l) => `<button role="tab" aria-selected="${l === current}">${l}</button>`).join("")}</div>`;
/** A `StatTile`: `stat("Runs", "48", "+6 vs last week", "up")`. */
const stat = (label, value, note = "", trend = "", sm = false) =>
  `<div class="fx-stat ${sm ? "sm" : ""}"><span class="k">${label}</span><span class="v">${value}</span>${note ? `<span class="n ${trend}">${note}</span>` : ""}</div>`;
/** `KeyValue` groups: `keyValue([["State", [["Priority", "high"]]]])`. */
const keyValue = (groups) =>
  `<div class="fx-kv">${groups.map(([title, pairs]) => `<div><h5>${title}</h5><dl>${pairs.map(([k, v]) => `<dt>${k}</dt><dd>${v}</dd>`).join("")}</dl></div>`).join("")}</div>`;

/** A popover menu: rows of [icon, label, extra], "-" for a separator, { group } for a title, { danger } last. */
function menu(rows, width = 280) {
  const row = (r) => {
    if (r === "-") return '<div class="sep"></div>';
    if (r.group) return `<div class="grp">${r.group}</div>`;
    const [name, label, extra = ""] = r.row;
    return `<div class="item ${r.danger ? "danger" : ""} ${r.active ? "active" : ""}">${name ? icon(name) : ""}${label}${extra}</div>`;
  };
  return `<div class="fx-popover fx-menu" style="width:${typeof width === "number" ? `${width}px` : width}">${rows.map(row).join("")}</div>`;
}
/** A modal `Dialog` (and `ConfirmDialog`) over a backdrop, centred on the frame: its title beside the close button. */
const dialog = (title, body, actions) =>
  `<div class="mk-backdrop"><div class="fx-popover fx-dialog" role="dialog"><div class="row" style="justify-content:space-between;flex-wrap:nowrap"><h4 style="font-size:18px;line-height:28px">${title}</h4><button class="fx-btn ghost icon-sm" aria-label="Close">${icon("close")}</button></div>${body}<div class="row" style="justify-content:flex-end">${actions}</div></div></div>`;
/** A narrow layout's bottom `Sheet` over its scrim: rows of [icon, label, count], { title }, { danger }, { current }. */
function sheet(rows, label = "") {
  const row = (r) => {
    if (r.title) return `<h6>${r.title}</h6>`;
    if (r.html) return r.html;
    const [name, text, count] = r.row;
    const n = count === undefined ? "" : `<span class="n">${count}</span>`;
    return `<div class="it ${r.danger ? "danger" : ""}"${r.current ? ' aria-current="page"' : ""}>${icon(name)}<span>${text}</span>${n}</div>`;
  };
  return `<div class="mk-scrim"><div class="fx-sheet" role="dialog" aria-label="${label}">${rows.map(row).join("")}</div></div>`;
}

/** The narrow layout's list: `list([{ title, facts: [dot("running"), "Implement", mono("#231")], to: ["task"] }])`. */
function list(rows) {
  const row = (r) => {
    const facts = (r.facts ?? []).map((f) => (f.startsWith("<i ") ? f : `<span>${f}</span>`)).join("");
    const end = r.end ?? (r.to ? icon("more") : "");
    return `<div class="it"${r.to ? go(...r.to) : ""}>${r.lead ?? ""}<span class="x"><b>${r.title}</b>${facts ? `<span class="sub">${facts}</span>` : ""}</span>${end}</div>`;
  };
  return `<div class="fx-list">${rows.map(row).join("")}</div>`;
}
