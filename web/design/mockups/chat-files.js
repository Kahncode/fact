// Chats: what the agent shows in a reply beside its text (docs/spec/chat-files.md): a picture or a page in the
// conversation with its caption, the page full screen, and a file still uploading, deleted or not shown. Drawn in the
// draft chat "Group runs by workflow" (#246), whose planner shows the two views it asks about.
(() => {
  const M = MK_CHATS;
  const PICTURE = "The two views, side by side";
  const PAGE = "Runs grouped by workflow";

  /** A file shown where the reply speaks of it: its drawing, still and clipped, one button over it, then its caption. */
  const shown = (caption, drawing, { picture = false, to } = {}) =>
    `<figure class="fx-file"><div class="frame${picture ? "" : " page"}"><div class="still" aria-hidden="true" inert>${drawing}</div><button type="button" aria-label="Open ${caption}"${to ? go(...to) : ""}></button></div><figcaption>${caption}</figcaption></figure>`;
  /** A file with nothing to draw: its icon, its caption and why. */
  const missing = (caption, glyph, why) => `<figure class="fx-file none">${icon(glyph)}<figcaption>${caption}<span>${why}</span></figcaption></figure>`;
  /** A file on its way, while the reply streams: its place is kept. */
  const uploading = (caption) =>
    `<figure class="fx-file none uploading" aria-busy="true"><div class="place"><svg class="fx-icon fx-spin" aria-hidden="true"><use href="#i-spin"/></svg></div><figcaption>${caption}<span>Uploading…</span></figcaption></figure>`;
  /** A page or a picture filling the window. */
  const fullScreen = (caption, drawing) =>
    `<div class="fx-fileview" role="dialog" aria-label="${caption}"><div class="caption"><b>${caption}</b>${btn("", { icon: "close", variant: "ghost", size: "icon-sm", aria: "Close", to: ["chat", "Shows a page"] })}</div><div class="shown">${drawing}</div></div>`;

  // the picture: a sketch of both views, as an image of the agent's
  function sketch() {
    const box = (x, y, w, h, fill = "paper-sunken") => `<rect x="${x}" y="${y}" width="${w}" height="${h}" rx="4" style="fill:var(--${fill});stroke:var(--line)"/>`;
    const words = (x, y, text, weight = 400) => `<text x="${x}" y="${y}" style="fill:var(--ink);font:${weight} 17px var(--font-sans)">${text}</text>`;
    const group = (y, name, rows) => box(24, y, 272, 30, "sage-soft") + words(36, y + 21, name, 500) + rows.map((w, i) => box(36, y + 40 + i * 24, w, 14)).join("");
    const inTable = words(24, 34, "A: groups in the table", 600) + group(52, "standard · 6", [240, 200, 224]) + group(178, "plan · 2", [216, 184]);
    const choice = (y, name, on) => box(344, y, 116, 30, on ? "sage-soft" : "paper-raised") + words(354, y + 21, name, on ? 500 : 400);
    const lines = [140, 112, 128, 96, 140, 120].map((w, i) => box(476, 58 + i * 32, w, 16)).join("");
    const inSidebar = words(344, 34, "B: a filter in the sidebar", 600) + choice(52, "All · 8") + choice(90, "standard · 6", true) + choice(128, "plan · 2") + lines;
    return `<svg viewBox="0 0 640 280" role="img" aria-label="${PICTURE}"><rect width="640" height="280" style="fill:var(--paper-raised)"/>${inTable}<path d="M320 20V260" style="stroke:var(--line)"/>${inSidebar}</svg>`;
  }

  // the page: the Runs tab with a group per workflow, as the agent's HTML draws it at each width
  const TITLE = Object.fromEntries(DATA.tasks.map((task) => [task.key, task.title]));
  const PLANS = [
    { task: "#241", status: "passed", step: "Nothing to do", started: "4 days ago", cost: "$0.12" },
    { task: "#236", status: "passed", step: "Succeeded", started: "5 days ago", cost: "$0.31" },
  ];
  const GROUPS = [["standard", DATA.runs], ["plan", PLANS]];
  const wideRuns = () =>
    table(
      ["Task", "State", "Started", ["Cost", "num"]],
      GROUPS.flatMap(([name, runs]) => [{ group: `${name} · ${runs.length}` }, ...runs.map((r) => [`${mono(r.task)} ${TITLE[r.task]}`, chip(r.status, r.step), `<span style="white-space:nowrap">${r.started}</span>`, r.cost])]),
    );
  const narrowRuns = () =>
    GROUPS.map(([name, runs]) => sectionHead(name, runs.length) + list(runs.map((r) => ({ title: TITLE[r.task], facts: [dot(r.status), r.step, mono(r.task), r.cost] })))).join("");
  const drawnPage = (narrow) =>
    `<div class="stack" style="gap:12px;padding:16px"><div class="row" style="justify-content:space-between"><h3 style="font-size:18px;line-height:28px">Runs</h3>${seg(["By workflow", "By time"], "By workflow")}</div>${narrow ? narrowRuns() : wideRuns()}</div>`;

  const ASKED = M.user("Group the Runs tab by workflow, with each group's count.", { who: DATA.me.name });
  const WORK = M.fold("Worked 1m 24s · ran 2 commands · read 3 files");
  const SHOW_PICTURE = "Two views could do it: a group per workflow in the table, or a filter per workflow in the sidebar.";
  const SHOW_PAGE = "This is the table with a group per workflow, each with its count.";
  const reply = (before, file, after) => M.turn([before, file, after], { age: "just now", work: WORK });

  /** The chat with one reply; `row` takes whether it is drawn narrow. */
  const chatWith = (row, { state = ["waiting", "Waiting for you"], facts = "1 turn · $0.19", overlay } = {}) => ({
    opened: "c-11",
    head: { crumbs: M.taskCrumbs("#246"), title: "Group runs by workflow", facts, state },
    rows: [ASKED, row(false)],
    composer: M.composer({ model: "closed", sendPrimary: true, after: M.commit() }),
    panel: "",
    overlay: overlay?.(false),
    phoneOverlay: overlay?.(true),
    phone: { tabs: false, rows: [ASKED, row(true)], composer: M.phoneComposer({}) },
  });
  const page = (narrow) => reply(SHOW_PAGE, shown(PAGE, drawnPage(narrow), { to: ["chat", "Page full screen"] }), "Should the groups start open or closed?");
  const picture = () => reply(SHOW_PICTURE, shown(PICTURE, sketch(), { picture: true }), "Which view first?");
  const streaming = () => M.live("Thinking", "1m 26s", { work: WORK, reply: `<p>${SHOW_PAGE}</p>${uploading(PAGE)}` });

  M.shown = shown;
  Object.assign(M.STATES, {
    "Shows a picture": () => chatWith(picture),
    "Shows a page": () => chatWith(page),
    "Page full screen": () => chatWith(page, { overlay: (narrow) => fullScreen(PAGE, drawnPage(narrow)) }),
    "File uploading": () => chatWith(streaming, { state: ["running", "Thinking", true], facts: undefined }),
    "File deleted": () => chatWith(() => reply(SHOW_PAGE, missing(PAGE, "delete", "File deleted"), "Should the groups start open or closed?")),
    "File not shown": () => chatWith(() => reply(SHOW_PICTURE, missing(PICTURE, "error", "Not shown: larger than 20 MB"), "Which view first?")),
  });
})();
