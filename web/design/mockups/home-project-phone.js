// Home: a project's Home in the narrow layout (docs/spec/mockups/phone, overview()): the banner, then Inbox, Queue,
// Last 7 days and Recently finished one under the other, each a list.
(() => {
  const H = HOME_PARTS;
  const head = (title, count, to) =>
    `<h3 style="font-size:18px;line-height:28px"${to ? go(...to) : ""}>${title}${count === null ? "" : ` <b style="font-family:var(--font-mono);font-size:16px">${count}</b>`} ${to ? icon("more") : ""}</h3>`;
  const sub = (title, n) => `<h4 style="font-size:14px;line-height:20px;color:var(--muted-foreground)">${title} ${mono(n)}</h4>`;
  const quiet = (text) => `<p class="cap" style="font-size:14px">${text}</p>`;

  const inboxItem = (r) => ({ lead: `<span class="fx-ntile ${r.tile}">${icon(r.icon)}</span>`, title: r.title, facts: [r.need, mono(r.key), r.age], to: ["inbox"] });
  function inbox(rows) {
    const body = rows.length ? list(rows.slice(0, 3).map(inboxItem)) + (rows.length > 3 ? `<a class="fx-more" href="#"${go("inbox")}>${rows.length - 3} more</a>` : "") : empty("coffee", "Nothing in your inbox", "", "small");
    return head("Inbox", rows.length, ["inbox"]) + body;
  }
  function queue(q) {
    const { byKey } = H.projectHome;
    const running = q.running.map(([k, status, doing, time]) => ({ title: byKey(k).title, facts: [dot(status), doing, mono(k), mono(time)], to: ["task"] }));
    const next = q.next.map(([k, after], i) => ({ lead: `<b style="font-family:var(--font-mono);width:16px">${i + 1}</b>`, title: byKey(k).title, facts: [mono(k), after ? `after ${mono(after)}` : byKey(k).priority], to: ["task"] }));
    const held = q.held.length ? `<p class="fx-held" style="border:0;padding:0"><span>Held:</span>${q.held.map(([s, n, l]) => `<a href="#"${go("tasks")}>${dot(s)}${n} ${l}</a>`).join("")}</p>` : "";
    return `${head("Queue", running.length + next.length, ["tasks"])}${sub("Running", running.length)}${running.length ? list(running) : quiet("Nothing is running.")}${sub("Next up", next.length)}${next.length ? list(next) : quiet("No task is ready.")}${held}`;
  }
  function week(w) {
    const names = ["Runs", "Tasks done", "Total cost", "Needed a human"];
    const tiles = `<div style="display:grid;grid-template-columns:1fr 1fr;gap:8px">${[0, 1, 2, 4].map((i, n) => stat(names[n], w.tiles[i], "", "", true)).join("")}</div>`;
    const peak = Math.max(1, ...w.runs.map((d) => d.reduce((a, b) => a + b, 0)));
    const colors = ["--chart-auto-merged", "--chart-human-review", "--chart-other", "--chart-failed"];
    const bars = `<div class="fx-bars fx-days" style="height:88px">${w.runs.map((d) => `<span class="col">${d.map((n, i) => (n ? `<i style="height:${(n / peak) * 100}%;background:var(${colors[i]})"></i>` : "")).join("")}</span>`).join("")}</div>`;
    return `${head("Last 7 days", null, ["insights"])}${tiles}<p class="cap">Runs per day</p>${bars}`;
  }
  function finished(rows) {
    const { byKey } = H.projectHome;
    const items = rows.map(([k, out, , when]) => ({ title: byKey(k).title, facts: [dot("passed"), out, mono(k), when], to: ["task"] }));
    return head("Recently finished", null, ["tasks", "Finished"]) + (items.length ? list(items) : empty("seedling", "No finished tasks yet", "", "small"));
  }

  const body = ({ rows, q = "busy", w = "busy", done } = {}) => {
    const P = H.projectHome;
    return inbox(rows ?? P.mine) + queue(P.QUEUES[q]) + week(P.WEEKS[w]) + finished(done ?? P.FINISHED);
  };
  const flat = (b) => b.replace('class="fx-callout fx-banner', 'style="margin:-16px -16px 0" class="fx-callout fx-banner');
  const PHONE = {
    Busy: () => body(),
    Quiet: () => body({ rows: [], q: "quiet", w: "quiet", done: H.projectHome.FINISHED.slice(0, 1) }),
    Paused: () => flat(H.BANNERS.paused) + body({ rows: H.projectHome.mine.slice(0, 2), q: "paused" }),
    "Paused, nothing open": () => flat(H.BANNERS.pausedQuiet) + body({ rows: [], q: "pausedQuiet", w: "quiet", done: H.projectHome.FINISHED.slice(0, 1) }),
    "No runner connected": () => flat(H.BANNERS.noRunner) + body({ rows: [], q: "noRunner", w: "quiet", done: H.projectHome.FINISHED.slice(0, 1) }),
    "Machine not set up": () => flat(H.BANNERS.misconfigured) + body({ rows: H.projectHome.mine.slice(0, 2), q: "paused" }),
    "Daily budget reached": () => flat(H.BANNERS.budget) + body(),
    "Workflow code error": () => flat(H.BANNERS.codeError) + body({ rows: H.projectHome.mine.slice(0, 2), q: "paused" }),
    "Just set up": () => body({ rows: [], q: "empty", w: "empty", done: [] }),
    "Read viewer": () => flat(H.BANNERS.viewer) + body(),
    "Public visitor": () => flat(H.BANNERS.public) + body(),
    "Project switcher open": () => body() + H.switcherSheet(DATA.project),
    Loading: () => head("Inbox", "–", ["inbox"]) + loading("Loading the inbox…") + head("Queue", "–", ["tasks"]) + loading("Loading the queue…"),
    Error: () => head("Inbox", "–", ["inbox"]) + errorBox("Could not load the inbox.") + head("Queue", "–", ["tasks"]) + errorBox("Could not load the queue."),
    "Not found": () => empty("signpost", "No project named atlsa", "Never heard of it.", "section"),
  };
  HOME_PARTS.projectPhone = (state) => PHONE[state]();
})();
