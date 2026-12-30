// Chats: the conversation's rows (web/src/components/plan/conversation.tsx, agent-turn, live-turn, turn-work,
// background-list, action-row, pr-card): a person's message, the agent's turn with its folded work, the live turn, the
// background work, a notice, the actions a person asked for and an AI edit's PR card.
(() => {
  const small = (status, pulse = false) => (status === "paused" ? `<i class="fx-dot paused">${icon("held")}</i>` : `<i class="fx-dot ${status}${pulse ? " pulse" : ""}" style="width:8px;height:8px"></i>`);

  /** A person's message; `note` marks one not taken yet (Sending, Queued), `act` its Cancel, `files` what it attaches (chat-attach.js). */
  const user = (text, { who = "You", note, act, files } = {}) =>
    `<li class="fx-msg-user${note ? " pending" : ""}"><span class="who">${who}${note ? ` <span>· ${note}</span>` : ""}</span><div class="text">${text}</div>${files ? `<ul class="files" aria-label="Files">${files.map((file) => `<li>${file}</li>`).join("")}</ul>` : ""}${act ? `<div class="act">${act}</div>` : ""}</li>`;
  /** The person's answers to what the agent asked, as one message: each question with its answer. */
  const answers = (pairs, o) => user(pairs.map(([q, a]) => `<span class="q">${q}</span>${a}`).join("\n"), o);
  const queued = (text) => user(text, { note: "Queued", act: btn("Cancel", { size: "sm", icon: "close" }) });

  /** What a checkpoint edited: `edited([["design/queue.md", "+6 −4"]])`. */
  const edited = (files) => `<li class="fx-note">▸ ${files.map(([path, stat]) => `<b>Edited</b> ${path} <b>${stat}</b>`).join(" · ")}</li>`;

  /** The turn's work, one folded line: `fold("Worked 41s · ran 3 commands", { failed: 1 })`; `open` lists its calls. */
  function fold(line, { failed = 0, open } = {}) {
    const bad = failed ? ` · <b style="color:var(--status-failed)">● ${failed} failed</b>` : "";
    if (!open) return `<details class="fx-disc"><summary>${line}${bad}</summary></details>`;
    const rows = open.map((r) => (r.say ? `<span class="say">${r.say}</span>` : r.failed ? `<span><span class="fx-fcall">${r.failed}</span></span>` : `<span>${r}</span>`));
    return `<details class="fx-disc" open><summary>${line}${bad}</summary><div class="fx-did" role="group" aria-label="What it did">${rows.join("")}</div></details>`;
  }

  /** A turn the agent ended: who, when, its folded work, then its reply: paragraphs, and the files it shows (chat-files.js). */
  const turn = (paras, { who = "Planner", age = "2 h ago", work = "" } = {}) =>
    `<li class="fx-turn"><span class="who"><b>${who}</b><span>${age}</span></span>${work}<div class="reply fx-prose">${paras.map((p) => (p.startsWith("<figure") ? p : `<p>${p}</p>`)).join("")}</div></li>`;

  /** A turn that ended without a reply: a red row saying how, with Open the step. */
  const failedTurn = (how, { who = "Planner", age = "4 min ago" } = {}) =>
    `<li class="fx-turn"><span class="who"><b>${who}</b><span>${age}</span></span><div class="fx-notice error" role="alert"><span>✕ Turn ${how}</span><a href="#" class="fx-link-mono"${go("run")} style="margin-left:auto">Open the step</a></div></li>`;

  /** The live turn: who, the pulsing dot, where it is ("Thinking", a real wait) and its seconds; then what it does. */
  const live = (doing, seconds, { who = "Planner", work = "", reply = "" } = {}) =>
    `<li class="fx-live" aria-live="polite"><b>${who}</b><span class="now">${small("running", true)}${doing}…<span class="t">${seconds}</span></span>${work}${reply ? `<div class="fx-prose">${reply}</div>` : ""}</li>`;
  /** A paused chat's live turn: what paused it, nothing counting. */
  const pausedTurn = (why, { who = "Planner" } = {}) => `<li class="fx-live" aria-live="polite"><b>${who}</b><span class="now">${small("paused")}Paused<span class="why">${why}</span></span></li>`;
  /** The call a live turn waits on, under its folded line. */
  const waitOn = (call) => `<p class="fx-waiton">${call}</p>`;

  /** Background work: rows of [status, "agent" | "command" | "monitor", what, time]. */
  const background = (rows) =>
    `<div class="fx-bg" aria-label="In the background">${rows.map(([s, what, text, t]) => `<div${s === "failed" ? ' class="failed"' : ""}>${small(s, s === "running")}${tag(what, true)}<span>${text}</span><span class="t">${t}</span></div>`).join("")}</div>`;

  /** A command the agent ran by itself, or one run in a chat: a notice without a glyph. */
  const notice = (text) => `<li><div class="fx-notice">${text}</div></li>`;

  /** One step of an action row: ["ok" | "now" | "next" | "bad", text, extra]. */
  function actStep([state, text, extra = ""]) {
    if (state === "ok") return `<li class="ok">${icon("passed")}<span>${text}${extra}</span></li>`;
    if (state === "now") return `<li class="now">${small("running", true)}<span>${text} <span class="t">${extra}</span></span></li>`;
    if (state === "bad") return `<li class="bad">${icon("failed")}<span>${text}</span></li>`;
    return `<li class="next"><i></i>${text}</li>`;
  }
  /** An action the person asked for (Commit plan, Open PR, Send answer): running, failed with Try again, or done. */
  function action(outcome, heading, steps) {
    const lead = { running: small("running", true), failed: `<svg class="fx-icon bad" aria-hidden="true"><use href="#i-failed"/></svg>`, done: `<svg class="fx-icon okc" aria-hidden="true"><use href="#i-done"/></svg>` }[outcome];
    const retry = outcome === "failed" ? `<span class="end">${btn("Try again", { size: "sm", icon: "retry" })}</span>` : "";
    return `<li class="fx-act" aria-label="${heading}"><div class="h">${lead}<b>${heading}</b>${retry}</div><ol>${steps.map(actStep).join("")}</ol></li>`;
  }
  /** What a passed step made, under it: the tasks Commit plan created, each linked. */
  const made = (tasks) => `<span class="made">${tasks.map(([key, title]) => `<a href="#"${go("task")}><code>${key}</code> ${title}</a>`).join("")}</span>`;

  /** An AI edit's PR, ending its conversation: Review PR, the page's main action, while open; View PR once it merged. */
  function prCard(title, number, state = "open", repo = DATA.project) {
    const word = { open: "Open", merged: "Merged", closed: "Closed" }[state];
    const button = btn(state === "open" ? "Review PR" : "View PR", { variant: state === "open" ? "default" : "secondary", after: "external" });
    return `<li class="fx-prcard" aria-label="PR #${number}"><svg class="fx-icon lg" style="color:var(--pr-${state})" aria-hidden="true"><use href="#i-pr"/></svg><span class="grow"><b>${title}</b><span class="cap"><span style="font-family:var(--font-mono)">${repo} #${number}</span> · <span style="color:var(--pr-${state});font-weight:500">${word}</span></span></span>${button}</li>`;
  }

  /** The conversation: its rows, oldest first; `empty` what it says before its first message. */
  const convo = (rows) => `<ol class="fx-convo" aria-label="Conversation">${rows.join("")}</ol>`;

  Object.assign(MK_CHATS, { small, user, answers, queued, edited, fold, turn, failedTurn, live, pausedTurn, waitOn, background, notice, action, made, prCard, convo });
})();
