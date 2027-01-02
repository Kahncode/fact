// Chats: the page around a chat (web/src/components/chats/chats-view.tsx, chat-list, chat-row; plan/plan-header.tsx,
// plan-panel.tsx's PlanLayout): the list as the page's left sidebar, the open chat's header, conversation, composer and
// panel beside it; and the narrow layout's open chat, filling the phone.
(() => {
  // each chat's row opens its state of the `chat` screen
  const OPENS = { "c-12": "Your turn with a question", "c-11": "Draft", "c-10": "Ready to commit", "c-9": "AI edit: Answering", "c-8": "Gate's chat", "c-7": "AI edit: In review", "c-13": "Comparison's chat: changing .fact/", "e-9": "Ended", "e-8": "Plan committed", "e-7": "Plan committed", "e-5": "AI edit: Merged", "e-3": "Plan committed" };
  const ORDER = ["c-13", "c-8", "c-12", "c-11", "c-10", "c-9", "c-7"]; // latest message first
  const STATE_COLOR = { running: "var(--status-running)", passed: "var(--status-passed)", queued: "var(--ink-muted)", paused: "var(--ink-muted)" };
  const TAG = { plan: "plan", "AI edit": "AI edit", gate: "gate", results: "improve" };

  /** A row's state colour, by its dot: what waits on the person is ink. */
  const stateColor = (c) => STATE_COLOR[c.status] ?? "var(--ink)";

  /** The open chat's row, as its header says it (`o.now`: { said, why, last, age }, `MK_CHATS.openRow`), whatever the list has. */
  function followed(c, { opened, now }) {
    if (!now || c.key !== opened) return c;
    const { said: [status, state], ...parts } = now;
    return { ...c, unread: false, status, state, ...parts };
  }
  const chatsOf = (o) => ORDER.map((key) => followed(DATA.chats.find((c) => c.key === key), o)).filter((c) => o.home || !c.project);
  const projectOf = (c) => c.project ?? DATA.project;

  /** One row: its state's dot, the title (semibold while unread), the state's word, the last message, age and tags. */
  function row(c, { home, opened }) {
    const dot = MK_CHATS.small(c.status, c.status === "running").replace('style="', 'style="margin-top:6px;');
    const title = c.unread ? `<b style="font-weight:600">${c.title}</b>` : `<span>${c.title}</span>`;
    const state = `<span class="state" style="color:${stateColor(c)}">${c.state}</span>${c.why ? `<span class="why">${c.why}</span>` : ""}`;
    const tags = home ? `<span class="tags">${tag(projectOf(c), true)}${tag(TAG[c.type], true)}</span>` : "";
    const side = `<span class="side">${c.age}${home ? "" : tag(TAG[c.type], true)}</span>`;
    return `<li${opened === c.key ? ' aria-current="true"' : ""}${OPENS[c.key] ? go("chat", OPENS[c.key]) : ""}>${dot}<span class="body">${title}${state}<span class="last">${c.last}</span>${tags}</span>${side}</li>`;
  }

  /** The chats listed, those whose turn it is, and those the filter shows; `nobody`: none waits on the person. */
  function counted(o) {
    let all = o.none ? [] : chatsOf(o);
    if (o.nobody) all = all.filter((c) => c.state !== "Your turn");
    const turn = all.filter((c) => c.state === "Your turn");
    return { all, turn, shown: o.filter === "Your turn" ? turn : all };
  }

  const filtersOf = ({ all, turn }, o) => seg([["All", all.length], ["Your turn", turn.length], "History"], o.filter ?? "All");
  /** The History's search, over its rows. */
  const historySearch = (q = "") => `<span style="position:relative;display:block">${icon("search").replace("<svg ", '<svg style="position:absolute;left:10px;top:8px;color:var(--ink-muted)" ')}<input class="fx-field sm" style="width:100%;padding-left:32px" type="search" aria-label="Search the chats that ended" placeholder="Title or message" value="${q}"></span>`;
  /** The History under its filter. o.q: what is searched; o.missed: it finds nothing; o.noneEnded: no chat has ended; `rows` draws the rest. */
  function history(o, rows) {
    if (o.noneEnded) return historySearch() + empty("cups", "No chats have ended yet.", "", "small");
    if (o.missed) return historySearch(o.q) + noMatch("No chat matches.");
    const ended = DATA.ended.filter((c) => (o.home || !c.project) && (!o.q || c.found));
    return historySearch(o.q) + rows(ended.map((c) => (o.q ? { ...c, last: c.found } : c)));
  }

  /**
   * The list: its heading with New chat, All and Your turn with their counts, the rows, the keys at its foot.
   * o: { home, opened, now (`followed`), filter (`history`'s options with "History"), none (no chat at all), picking (Home's New chat asks which project), readOnly,
   * start (`split`'s options for New chat) }.
   */
  function chatList(o = {}) {
    const counts = counted(o);
    const newChat = split("New chat", { size: "sm", variant: "default", disabled: o.readOnly, to: o.home ? undefined : ["chat", "New chat"], ...o.start });
    const head = `<div class="row"><${o.opened ? "h2" : "h1"} style="font-size:18px;line-height:28px">Chats</${o.opened ? "h2" : "h1"}><span style="margin-left:auto">${newChat}</span></div>`;
    const filters = `<div style="align-self:flex-start">${filtersOf(counts, o).replace("fx-seg", "fx-seg compact")}</div>`;
    const listed = (chats) => `<ul class="fx-chats" aria-label="Chats">${chats.map((c) => row(c, o)).join("")}</ul>`;
    let rows = o.filter === "History" ? history(o, listed) : listed(counts.shown);
    if (o.nobody) rows = noMatch("Nobody's waiting. You're off the hook!");
    if (o.none) rows = o.opened ? `<p class="cap" style="font-size:14px;padding:24px 0">So quiet in here.</p>` : "";
    const picker = o.picking ? `<div class="mk-float" style="top:64px;right:16px"><div class="fx-popover fx-menu" style="width:224px" role="menu" aria-label="Which project?"><p class="cap" style="padding:4px 8px 6px;margin:0">Which project?</p><div class="item active">atlas</div><div class="item">ledger</div></div></div>` : "";
    const foot = `<p class="foot">${kbd("j")}${kbd("k")} move · ${kbd("c")} new chat</p>`;
    return `<aside class="fx-chatlist" aria-label="Chats" style="position:relative">${head}${filters}${rows}${foot}${picker}</aside>`;
  }

  /** The list's phone layout: it takes the whole page; New chat under the title. */
  function phoneList(o = {}) {
    const counts = counted(o);
    const head = `<div class="row" style="justify-content:space-between"><h2 style="font-size:24px;line-height:32px">Chats</h2>${split("New chat", { variant: "default", to: o.home ? undefined : ["chat", "New chat"], ...o.start })}</div>`;
    const filters = filtersOf(counts, o);
    const listed = (chats) => list(chats.map((c) => ({ lead: MK_CHATS.small(c.status, c.status === "running"), title: c.unread ? c.title : `<span style="font-weight:400">${c.title}</span>`, facts: [`<span style="color:${stateColor(c)}">${c.state}</span>`, ...(c.why ? [c.why] : []), ...(o.home ? [tag(projectOf(c), true)] : []), tag(TAG[c.type], true), c.age], to: OPENS[c.key] ? ["chat", OPENS[c.key]] : undefined })));
    if (o.none) return head + empty("cups", "Sit down for a chat", "The coffee is ready.", "page");
    if (o.nobody) return head + filters + noMatch("Nobody's waiting. You're off the hook!");
    if (o.filter === "History") return head + filters + history(o, listed);
    return head + filters + listed(counts.shown);
  }

  /** The session's header: where it is, the title, its turns, cost and run, its state. */
  function header({ crumbs, title, facts, state, home }) {
    const where = `${home ? `${tag(home, true)} ` : ""}${crumbs}`;
    const line = facts ? `<p class="facts" aria-label="Session"><span class="m">${facts}</span> · <a href="#"${go("run")}>Run</a></p>` : `<p class="facts" aria-label="Session"></p>`;
    return `<header class="fx-shead"><div class="t"><nav class="fx-crumbs" aria-label="Breadcrumb">${where}</nav><h1>${title}</h1>${line}</div><span role="status">${chip(state[0], state[1], { sm: false }).replace(`fx-dot ${state[0]}`, `fx-dot ${state[0]}${state[2] ? " pulse" : ""}`)}</span></header>`;
  }
  const taskCrumbs = (key) => `<a href="#"${go("tasks")}>Tasks</a> / ${key ? `<a href="#"${go("task")} style="font-family:var(--font-mono)">${key}</a>` : "<span>New task</span>"}`;

  /** The open chat beside the list: its header, conversation and composer, its panel at the right edge. */
  const session = ({ head, rows, composer, panel, overlay = "" }) =>
    `<section class="fx-session" aria-label="Chat"><div class="main">${header(head)}${MK_CHATS.convo(rows)}${composer}</div>${panel}${overlay}</section>`;
  const view = (listHtml, sessionHtml) => `<div class="fx-chatsview">${listHtml}${sessionHtml}</div>`;
  /** Nothing open: the empty state invites to start a chat. */
  const none = () => `<section class="fx-chatnone" aria-label="Chat">${empty("cups", "Sit down for a chat", "The coffee is ready.", "page")}</section>`;

  /**
   * The narrow layout's open chat: Chat | Plan, then the conversation, where it is on its first line, with the composer,
   * or the panel alone; `tabs: false`, no switch while there is no panel. Its title, state and cost are in the header (`narrow`).
   */
  function phoneChat({ crumbs, tabs, tab = "Chat", rows, plan = "", composer = "", overlay = "" }) {
    const where = `<li class="fx-crumbs">${crumbs}</li>`;
    const body = tab === "Chat" ? MK_CHATS.convo([where, ...rows]) + composer : plan;
    const top = tabs === false ? "" : `<div class="top">${seg(tabs ?? [["Chat"], ["Plan", 0]], tab)}</div>`;
    return `<div class="mk-fill fx-pchat">${top}${body}${overlay}</div>`;
  }
  /** The narrow header of an open chat: Back, its title over its project, state and cost, no bottom bar. */
  function narrow(head) {
    const cost = head?.facts?.split(" · ").find((fact) => fact.startsWith("$"));
    const line = [DATA.project, head?.state[1], cost && mono(cost)].filter(Boolean).join(" · ");
    return { back: true, title: head?.title ?? "Rename the queue states", line, bottomBar: false, newChat: true };
  }

  Object.assign(MK_CHATS, { chatList, phoneList, header, taskCrumbs, session, view, none, phoneChat, narrow });
})();
