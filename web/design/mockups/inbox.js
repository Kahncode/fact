// Inbox: the parts both Inbox screens share (web/src/components/inbox/, needs-you/): an item's tinted icon, its row, the
// Needs you card and its gate forms. The items are in inbox-items.js and inbox-cards.js, the pane in inbox-pane.js, the
// screens in inbox-screen.js and inbox-home.js; `INBOX` is the area's one shared name.
const INBOX = (() => {
  /** `NEED_LOOKS` and `NOTIFICATION_TYPE_ICONS` (model.ts): each look's icon, tint and name. */
  const LOOKS = {
    action: { icon: "needsHuman", tone: "waiting", label: "Needs human action" },
    instruction: { icon: "question", tone: "waiting", label: "Needs instruction" },
    prs_ready: { icon: "pr", tone: "pr", label: "Review" },
    run_failed: { icon: "failed", tone: "failed", label: "Run failed" },
    error: { icon: "error", tone: "failed", label: "Error" },
    warning: { icon: "error", tone: "waiting", label: "Warning" },
    chat_open: { icon: "ai", tone: "waiting", label: "Chat open" },
    task_filed: { icon: "planned", tone: "sage", label: "Idea" },
    secret_scrubbed: { icon: "secret", tone: "waiting", label: "Secret scrubbed" },
    // a workflow's own (`step_notice`), by its severity
    notice: { icon: "info", tone: "muted", label: "Notice" },
    notice_warning: { icon: "error", tone: "waiting", label: "Notice" },
  };

  /** `NotificationTypeIcon`: 24 px in a row, 20 px (`sm`) in the pane and on the card. */
  const tile = (look, sm = false) => `<span class="fx-ntype ${LOOKS[look].tone}${sm ? " sm" : ""}" aria-hidden="true">${icon(LOOKS[look].icon)}</span>`;
  const code = (text) => String(text).replace(/`([^`]+)`/g, "<code>$1</code>");

  /**
   * `InboxRowView`: { look, title, ask, priority, age, unread, quiet, resolved, project }; `opened` is the open row,
   * `to` the screen and state it opens.
   */
  function row(r, { opened = false, to } = {}) {
    const high = r.priority === "urgent" || r.priority === "high";
    const cls = ["t", r.quiet ? "quiet" : "", r.unread && !r.quiet ? "unread" : ""].join(" ");
    const project = r.project ? tag(r.project, true) : "";
    const end = `<span class="end">${r.priority ? `<span class="p${high ? " high" : ""}">${r.priority}</span>` : ""}<span>${r.age}</span></span>`;
    const text = `<span class="x"><span class="${cls}">${code(r.title)}</span><span class="a"><b>${LOOKS[r.look].label}</b> · ${code(r.ask)}</span>${project}</span>`;
    const link = to ? go(...to) : "";
    return `<li><div class="fx-irow${r.resolved ? " resolved" : ""}"${opened ? ' aria-current="true"' : ""}${link}>${tile(r.look)}${text}${end}</div></li>`;
  }
  const rows = (html) => `<ul class="fx-irows">${html}</ul>`;

  /** `StarvedProjectRows`: a project with nothing to start, which opens its Queue. */
  const starvedRow = (project) =>
    `<li><div class="fx-irow"${go("tasks")}>${icon("queue", "idle")}<span class="x"><span class="t unread">Nothing is running</span><span class="a" style="color:var(--ink-muted)">The queue is empty.</span>${project ? tag(project, true) : ""}</span></div></li>`;

  /** A project's problem in Home's Inbox: its most severe one, how many more, and it opens the project, whose banner acts. `look` is its severity's. */
  const problemRow = (project, title, more, { look = "error", state = "Several problems" } = {}) =>
    `<li><div class="fx-irow"${go("project-home", state)}>${tile(look)}<span class="x"><span class="t unread">${code(title)}</span><span class="a"><b>Project problem</b> · ${more}</span>${tag(project, true)}</span><span class="end"><span>5 min</span></span></div></li>`;

  /** `NeedsYouCard`: its need's line, the message as sent, the body, the actions on a line of their own, the error. */
  function needsCard({ look, lead, reason, message = "", body = "", actions = "", error = "" }) {
    const first = lead ?? (LOOKS[look].label.startsWith("Needs") ? `${LOOKS[look].label}.` : "Needs you.");
    const line = `<p class="fx-nline">${tile(look, true)}<span><b>${first}</b> ${code(reason)}</span></p>`;
    const sent = message ? `<p class="fx-reading">${code(message)}</p>` : "";
    const buttons = actions ? `<div class="row">${actions}</div>` : "";
    const fail = error ? actionError(error) : "";
    return `<section aria-label="Needs you" class="fx-callout attention fx-ncard">${line}${sent}${body}${buttons}${fail}</section>`;
  }

  /** `CardActions`: the primary, Chat, and `⋯` with its other buttons; with no Chat they are in view, but on a phone. */
  function cardActions(primary, more, chat, o) {
    if (!o.phone && !chat) return primary + more;
    return primary + chat + (more ? moreBtn({ sm: true }) : "");
  }

  /** A `Field` with its limit (`GATE_NOTE_MAX`, 4,000): the counter from 90 %, past it the error line. */
  function noteField(label, placeholder, { value = "", count, over = false, disabled = false, rows: n = 3 } = {}) {
    const area = `<textarea class="fx-field${over ? " error" : ""}" rows="${n}"${attrs({ placeholder, disabled })}>${value}</textarea>`;
    const why = over ? `<span class="fx-help err">Too long: 4,000 characters at most, this has ${count}.</span>` : "";
    const limit = count ? `<span class="fx-limit">${why}<span class="fx-count${over ? " err" : ""}">${count} / 4,000</span></span>` : "";
    return `<div class="stack" style="gap:4px"><label class="fx-label">${label}</label>${area}${limit}</div>`;
  }

  /** `StopForm` in the card, as the run page's: a reason, or terminate at once. */
  const stopForm = () =>
    card(`<label class="fx-label">Reason</label>${textarea("", { rows: 2 })}<span class="fx-help">The next run reads it in its handoff note.</span>${checkbox("Terminate at once, only when no worker runs this run's version. No handoff note is written and the workspace stays")}<div class="row" style="gap:8px">${btn("Stop run", { variant: "destructive", size: "sm", icon: "stop" })}${btn("Cancel", { variant: "ghost", size: "sm" })}</div>`, "compact");

  /** The viewer's tooltip over a disabled answer (`ReadOnlyHint`, VIEWER_HINT of lib/access.ts). */
  const VIEWER_HINT = "You can view this project, not change it: that needs write access to its repository on GitHub.";

  /** `FIELDS` of gate.tsx: each need's reason, field and primary action. */
  const FIELDS = {
    action: { look: "action", reason: "Do this, then choose Done.", label: "Instructions (optional)", placeholder: "What you did or found, and what the agent should do next.", submit: "Done", icon: "done" },
    instruction: { look: "instruction", reason: "The agent has a question.", label: "Your answer", placeholder: "Your answer", submit: "Answer", icon: "send" },
    retry: { look: "instruction", reason: "The checks still fail: try again, or stop the run.", label: "Instructions (optional)", placeholder: "What the next fix session should know.", submit: "Try again", icon: "retry" },
  };

  /**
   * A gate's card (`GateCard`): what it asks, its field, then its primary action, Stop and Chat. o: { keys (the inbox's
   * `a`/`x` on the buttons), phone (Stop behind ⋯), note: { value, count, over }, readOnly, stopping,
   * options (a question's: [label, why, recommended]), optionsLong (with the answer typed, each is past the limit) }.
   */
  function gateCard(need, question, o = {}) {
    const f = FIELDS[need];
    const note = o.note ?? {};
    const off = o.readOnly || note.over || (need === "instruction" && !note.value);
    const options = o.options ? `<div class="fx-ask" role="group" aria-label="The agent asks">${o.options.map((each, i) => askOption(each, i, o.readOnly || note.over || o.optionsLong)).join("")}${o.optionsLong ? '<span class="fx-help">With your answer, an option is over 4,000 characters: shorten your answer to pick it.</span>' : ""}</div>` : "";
    const placeholder = o.options ? "Or answer in your own words…" : f.placeholder;
    const body = `<p class="fx-reading">${code(question)}</p>${options}${noteField(f.label, placeholder, { ...note, disabled: o.readOnly })}${o.stopping ? stopForm() : ""}`;
    const primary = btn(`${f.submit}${o.keys ? ` ${kbd("a")}` : ""}`, { variant: "default", size: "sm", icon: f.icon, disabled: off });
    const stop = btn(`Stop${o.keys ? ` ${kbd("x")}` : ""}`, { variant: "destructive", size: "sm", icon: "stop", disabled: o.readOnly || o.stopping });
    const chat = split("Chat", { size: "sm", disabled: o.readOnly, to: o.readOnly ? undefined : ["chat", "Gate's chat: starting"] });
    const actions = cardActions(primary, stop, chat, o);
    const hint = o.readOnly && !o.phone ? `<span class="fx-tip" role="tooltip">${VIEWER_HINT}</span>` : "";
    return needsCard({ look: f.look, reason: f.reason, body, actions }).replace("</section>", `${hint}</section>`);
  }

  /** `DecisionCard`: a project's own gate, a choice: Approve and Decline, or the names its workflow gave them. */
  function choiceCard(question, o = {}) {
    const note = o.note ?? {};
    const body = `<p class="fx-reading">${code(question)}</p>${noteField("Note (optional)", "Why, or what the run should know", { ...note, disabled: o.readOnly })}`;
    const off = o.readOnly || note.over;
    const approve = btn(`${o.approve ?? "Approve"}${o.keys ? ` ${kbd("a")}` : ""}`, { variant: "default", size: "sm", icon: "approve", disabled: off });
    const decline = btn(`${o.decline ?? "Decline"}${o.keys ? ` ${kbd("x")}` : ""}`, { size: "sm", icon: "decline", disabled: off });
    const chat = split("Chat", { size: "sm", disabled: o.readOnly, to: o.readOnly ? undefined : ["chat", "Gate's chat: starting"] });
    return needsCard({ look: "instruction", reason: "Choose how the run goes on.", body, actions: approve + decline + chat });
  }

  return { LOOKS, tile, code, row, rows, starvedRow, problemRow, needsCard, cardActions, noteField, gateCard, choiceCard, VIEWER_HINT };
})();
