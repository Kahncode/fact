// Chats: the docked composer (web/src/components/plan/composer.tsx, session-actions, model-picker, command-menu): the
// message field, then ⋯ (Pause, End chat, Discard), the model picker, Attach, Dictate, Send and the commit; the `/` command menu above the field,
// the model picker's menu above its button; and the narrow layout's composer at the phone's bottom edge.
(() => {
  // the harnesses' marks, in their own view boxes (the sprite's are 24 by 24): Claude's in its orange, OpenAI's in the text's
  const CLAUDE = '<svg class="fx-mark claude" viewBox="0 0 256 257" aria-hidden="true"><path d="m50.228 170.321 50.357-28.257.843-2.463-.843-1.361h-2.462l-8.426-.518-28.775-.778-24.952-1.037-24.175-1.296-6.092-1.297L0 125.796l.583-3.759 5.12-3.434 7.324.648 16.202 1.101 24.304 1.685 17.629 1.037 26.118 2.722h4.148l.583-1.685-1.426-1.037-1.101-1.037-25.147-17.045-27.22-18.017-14.258-10.37-7.713-5.25-3.888-4.925-1.685-10.758 7-7.713 9.397.649 2.398.648 9.527 7.323 20.35 15.75L94.817 91.9l3.889 3.24 1.555-1.102.195-.777-1.75-2.917-14.453-26.118-15.425-26.572-6.87-11.018-1.814-6.61c-.648-2.723-1.102-4.991-1.102-7.778l7.972-10.823L71.42 0 82.05 1.426l4.472 3.888 6.61 15.101 10.694 23.786 16.591 32.34 4.861 9.592 2.592 8.879.973 2.722h1.685v-1.556l1.36-18.211 2.528-22.36 2.463-28.776.843-8.1 4.018-9.722 7.971-5.25 6.222 2.981 5.12 7.324-.713 4.73-3.046 19.768-5.962 30.98-3.889 20.739h2.268l2.593-2.593 10.499-13.934 17.628-22.036 7.778-8.749 9.073-9.657 5.833-4.601h11.018l8.1 12.055-3.628 12.443-11.342 14.388-9.398 12.184-13.48 18.147-8.426 14.518.778 1.166 2.01-.194 30.46-6.481 16.462-2.982 19.637-3.37 8.88 4.148.971 4.213-3.5 8.62-20.998 5.184-24.628 4.926-36.682 8.685-.454.324.519.648 16.526 1.555 7.065.389h17.304l32.21 2.398 8.426 5.574 5.055 6.805-.843 5.184-12.962 6.611-17.498-4.148-40.83-9.721-14-3.5h-1.944v1.167l11.666 11.406 21.387 19.314 26.767 24.887 1.36 6.157-3.434 4.86-3.63-.518-23.526-17.693-9.073-7.972-20.545-17.304h-1.36v1.814l4.73 6.935 25.017 37.59 1.296 11.536-1.814 3.76-6.481 2.268-7.13-1.297-14.647-20.544-15.1-23.138-12.185-20.739-1.49.843-7.194 77.448-3.37 3.953-7.778 2.981-6.48-4.925-3.436-7.972 3.435-15.749 4.148-20.544 3.37-16.333 3.046-20.285 1.815-6.74-.13-.454-1.49.194-15.295 20.999-23.267 31.433-18.406 19.702-4.407 1.75-7.648-3.954.713-7.064 4.277-6.286 25.47-32.405 15.36-20.092 9.917-11.6-.065-1.686h-.583L44.07 198.125l-12.055 1.555-5.185-4.86.648-7.972 2.463-2.593 20.35-13.999-.064.065Z"/></svg>';
  const OPENAI = '<svg class="fx-mark" viewBox="100 100 411 411" aria-hidden="true"><path fill-rule="evenodd" clip-rule="evenodd" d="M252.794 108.802C289.191 99.0484 326.265 110.305 351.148 135.135C385.113 126.072 422.85 134.862 449.492 161.505C476.136 188.149 484.925 225.888 475.862 259.85V259.854C500.696 284.735 511.95 321.81 502.198 358.207C492.447 394.602 464.161 421.084 430.215 430.217C421.083 464.162 394.603 492.448 358.206 502.199C321.812 511.951 284.734 500.693 259.852 475.864C225.887 484.927 188.15 476.137 161.507 449.495C134.864 422.851 126.073 385.111 135.136 351.149C110.304 326.266 99.0496 289.192 108.801 252.795C118.552 216.4 146.84 189.918 180.784 180.785C189.917 146.841 216.396 118.553 252.794 108.802ZM374.292 407.145C374.292 411.271 372.092 415.086 368.517 417.148L283.723 466.102C302.487 480.585 327.555 486.459 352.217 479.852C386.997 470.532 410.068 439.312 410.555 405.006V317.717C410.555 315.08 409.125 312.621 406.843 311.303L374.292 292.509V407.145ZM251.868 415.897C248.296 417.959 243.893 417.959 240.317 415.897L155.526 366.942C152.366 390.436 159.811 415.08 177.866 433.136H177.863C203.325 458.594 241.896 462.962 271.85 446.232L347.449 402.586C349.735 401.268 351.148 398.8 351.148 396.163V358.579L251.868 415.897ZM368.602 220.628C366.319 219.309 363.474 219.318 361.191 220.637L328.641 239.431L427.921 296.749C431.496 298.811 433.697 302.627 433.697 306.752V404.661C455.622 395.654 473.244 376.881 479.851 352.218C489.169 317.442 473.668 281.85 444.201 264.274L368.602 220.628ZM177.303 206.34C155.377 215.348 137.756 234.122 131.148 258.783C121.832 293.561 137.331 329.153 166.799 346.727L242.398 390.373C244.68 391.692 247.525 391.684 249.807 390.366L282.357 371.572L183.078 314.253C179.504 312.189 177.303 308.375 177.303 304.251V206.34ZM259.849 279.145V331.858L305.5 358.213L351.15 331.858V279.145L305.5 252.789L259.849 279.145ZM327.276 144.9C308.512 130.418 283.445 124.543 258.782 131.15C224.002 140.471 200.931 171.691 200.445 205.995V293.286C200.445 295.923 201.875 298.381 204.158 299.7L236.707 318.493V203.856C236.707 199.731 238.909 195.916 242.483 193.853L327.276 144.9ZM433.137 177.867C407.675 152.407 369.103 148.038 339.149 164.769L263.55 208.415C261.265 209.734 259.852 212.202 259.852 214.838V252.423L359.132 195.105C362.703 193.041 367.108 193.041 370.682 195.105L455.473 244.06C458.635 220.567 451.189 195.922 433.135 177.867H433.137Z"/></svg>';
  /** The field's words between the click that started a chat and the agent's first reply. */
  const BEFORE = "Add anything it should know…";
  const HANDLE = '<svg viewBox="0 0 10 10" aria-hidden="true"><path d="M1 1 9 9M5 1 9 5"/></svg>';
  /** A `read` viewer's reason, on every control that writes. */
  const READ_ONLY = "You can view this project, not change it: that needs write access to the repository on GitHub.";

  /** The model picker's menu: grouped by harness, the default marked, the pick ticked, a choice off with its reason. */
  function models({ off = "No runner pool has Codex" } = {}) {
    const opt = (mark, name, { desc = "", sel = false, disabled = false } = {}) =>
      `<div class="opt${sel ? " sel hl" : ""}${disabled ? " off" : ""}" role="menuitemradio" aria-checked="${sel}"${disabled ? ' aria-disabled="true"' : ""}>${mark}${name}${desc ? `<span class="desc">${desc}</span>` : ""}${sel ? icon("passed") : ""}</div>`;
    const rows = [`<div class="grp">Claude Code</div>`, opt(CLAUDE, "Opus", { desc: "default", sel: true }), opt(CLAUDE, "Sonnet"), `<div class="grp">Codex</div>`, ...["Astra", "Sol"].map((name) => opt(OPENAI, name, { desc: off, disabled: true }))];
    return `<div class="fx-popover fx-models" role="menu" aria-label="Model">${rows.join("")}</div>`;
  }
  const picker = (open = false, disabled = false) =>
    `<span class="fx-anchor">${open ? models() : ""}<button class="fx-btn secondary" aria-haspopup="menu" aria-expanded="${open}"${disabled ? " disabled" : ""}>${CLAUDE}Opus${icon("picker")}</button></span>`;

  /** The `/` menu: the repository's skills, then the session's commands; the active row on accent. */
  function commands() {
    const opt = (cmd, arg, desc, hl = false) => `<div class="opt${hl ? " hl" : ""}" role="option" aria-selected="${hl}"><span class="cmd">${cmd}</span><span class="arg">${arg}</span><span class="desc">${desc}</span></div>`;
    return `<div class="fx-popover fx-slash" role="listbox" aria-label="Commands"><div class="grp">Skills of the repository</div>${opt("/fact-diagnose", "&lt;run or task link&gt;", "Diagnose a fact task or run from its link: why it is held, blocked, stuck or failed", true)}${opt("/next-in-backlog", "[theme]", "Survey the backlog and open ideas, and choose what to plan next")}<div class="grp">Session</div>${opt("/compact", "[what to keep]", "Free up context by summarizing the conversation so far")}</div>`;
  }

  /** The commit beside Send: "Commit plan", off, until there is one; then what it writes ("Commit 3 tasks"), primary; Open PR. */
  function commit({ label = "Commit plan", glyph = "done", ready = false, off = false } = {}) {
    if (!ready) return btn(label, { icon: glyph, disabled: true });
    return btn(label, { variant: "default", icon: glyph, disabled: off });
  }

  /**
   * What the agent asks, in every chat: one question at a time on top of the message field, its options numbered, the
   * agent's pick marked. A click answers and shows the next one without an answer; the last sends them all as one message.
   * The arrows only look, and the card folds to one line. One that takes
   * several options has checkboxes, and Next or Send; an open one has its text alone. Words of the person's own go in the
   * field. o: { at, of, text, options: [label, why, recommended], several (the options checked, by index), all (every
   * question has a recommendation), picked (the option chosen before, by index), folded, answered (how many are) }.
   */
  function ask({ at = 1, of = 1, text, options = [], several, all = true, picked, folded, answered = at - 1 }, off = false) {
    const toggle = btn("", { variant: "ghost", size: "icon-sm", icon: folded ? "unfold" : "fold", aria: folded ? "Show the question" : "Fold the question", to: ["chat", folded ? "Your turn with a question" : "Your turn: the question folded"] });
    if (folded) return `<div class="fx-ask folded" role="group" aria-label="The agent asks"><div class="h">${icon("question")}<b>${text}</b>${of > 1 ? `<span class="n">${answered} of ${of} answered</span>` : ""}${toggle}</div></div>`;
    const pager = of > 1 ? `<span class="n">${at} of ${of}</span>${btn("", { variant: "ghost", size: "icon-sm", icon: "back", aria: "Previous question", disabled: at === 1 })}${btn("", { variant: "ghost", size: "icon-sm", icon: "forward", aria: "Next question", disabled: at === of })}` : "";
    const row = (option, i) =>
      several
        ? `<label class="opt">${kbd(i + 1)}<input class="fx-check" type="checkbox"${several.includes(i) ? " checked" : ""}${off ? " disabled" : ""}>${askWords(option)}</label>`
        : askOption(option, i, off).replace('class="opt"', i === picked ? 'class="opt picked" aria-pressed="true"' : 'class="opt"');
    const acts = [
      of > 1 ? btn("Skip", { variant: "tertiary", size: "sm", disabled: off || several?.length > 0 }) : "",
      of > 1 && all ? btn("Take every recommendation", { variant: "tertiary", icon: "approve", size: "sm", disabled: off }) : "",
      several ? btn(at < of ? "Next" : "Send", { icon: at < of ? undefined : "send", size: "sm", disabled: off || !several.length }) : "",
    ].join("");
    return `<div class="fx-ask" role="group" aria-label="The agent asks"><div class="h"><b>${text}</b>${pager}${toggle}</div>${options.map(row).join("")}${acts ? `<div class="row" style="justify-content:flex-end">${acts}</div>` : ""}</div>`;
  }
  const OWN_WORDS = "Or answer in your own words…";

  /**
   * What the agent needs allowed (`RequestCard`), in the question's place and before any question. o: { at, of, text (what will happen, its object
   * linked), why, allow (the button's words) }.
   */
  function request({ at = 1, of = 1, text, why, allow = "Allow" }) {
    const place = of > 1 ? `<span class="n">${at} of ${of}</span>` : "";
    return `<div class="fx-ask" role="group" aria-label="The agent asks to act"><div class="h">${icon("approve")}<b>${text}?</b>${place}</div><p class="fx-allow-why">${why}</p><div class="row fx-allow-acts">${btn("Deny", { variant: "tertiary", size: "sm" })}${btn(allow, { variant: "default", size: "sm", icon: "approve" })}</div></div>`;
  }
  /** Allow all actions: the first row of `⋯` (`cls`: a menu's row, or a sheet's), and what the composer says under its bar while it is on. */
  const allowRow = (on, cls = "item") => `<div class="${cls}">${icon("approve")}<span>Allow all actions</span><span class="fx-switch${on ? " on" : ""}" role="switch" aria-checked="${Boolean(on)}"><span class="track"></span></span></div>`;
  const allowOn = (on) => (on ? `<p class="fx-allow-on" role="status">${icon("approve")}<span>Allow all actions is on in this chat</span>${btn("Turn off", { variant: "link", size: "sm" })}</p>` : "");

  /** Attach, in every chat's composer: opens the device's files (on a phone its photos and camera too). */
  const attach = (disabled) => btn("", { size: "icon", icon: "attach", aria: "Attach files", disabled });

  /** Dictate, beside Attach; while it listens (`o.listening`, its seconds), the time in its place, and Stop in Send's. */
  const dictate = (o, disabled) => (o.listening ? `<span class="fx-listen" role="status"><i class="fx-dot failed pulse"></i>${mono(o.listening)}</span>` : btn("", { size: "icon", icon: "dictate", aria: "Dictate", disabled }));

  /**
   * The composer. opts: ask (`ask`'s options: what the agent asks), request (`request`'s: what it needs allowed), allowAll (Allow all actions is on), placeholder, value, off (an action runs: field and buttons off), readOnly (a viewer), discard
   * ("Discard", "Discard draft" or false), pause, end (End chat is in ⋯: the chat has nothing to write or send), model (false, "closed", "open"), sendPrimary, after (the commit's
   * HTML), beside (New chat), moreOpen (⋯ open), menu (the `/` menu open), line (what the composer says under its bar),
   * attached (the message's files above the field, chat-attach.js), listening (dictating: how long).
   */
  function composer(o = {}) {
    const off = o.off || o.readOnly;
    const rows = [...(o.pause === false ? [] : [["held", "Pause"]]), ...(o.end ? [["done", "End chat"]] : []), ...(o.discard === false ? [] : [["delete", o.discard ?? "Discard", true]])];
    const more = rows.length ? moreBtn({ rows: [allowRow(o.allowAll), ...rows], start: true, top: true, open: o.moreOpen }) : "";
    const model = o.model && !o.off ? picker(o.model === "open", o.readOnly) : "";
    const send = o.listening ? btn("Stop", { variant: "default", icon: "stop" }) : btn("Send", { variant: o.sendPrimary ? "default" : "secondary", icon: "send", disabled: off || o.sendOff });
    const field = `<textarea class="fx-field" rows="2" placeholder="${o.ask ? OWN_WORDS : (o.placeholder ?? "Message the agent…")}"${off ? " disabled" : ""}>${o.value ?? ""}</textarea>`;
    const tip = o.readOnly ? `<div class="mk-float" style="bottom:calc(100% - 4px);right:0"><span class="fx-tip" role="tooltip">${READ_ONLY}</span></div>` : "";
    return `<form class="fx-composer" aria-label="Message the agent" style="position:relative">${o.request ? request(o.request) : o.ask ? ask(o.ask, off) : ""}${o.attached ?? ""}<div class="fx-sized">${o.menu ? commands() : ""}${field}${o.readOnly ? "" : HANDLE}</div><div class="bar">${more}${model}${attach(off)}${dictate(o, off)}<span class="acts">${o.beside ?? ""}${send}${o.after ?? ""}</span></div>${allowOn(o.allowAll)}${o.line ?? ""}${tip}</form>`;
  }
  /** The narrow layout's composer: the field, then ⋯ (Pause, the model, Discard), Attach, Dictate, the commit and Send. */
  function phoneComposer(o = {}) {
    const off = o.off || o.readOnly;
    const more = o.more === false ? "" : btn("", { size: "icon", icon: "actions", aria: "More actions", disabled: off });
    const commitBtn = o.commit ?? btn("Commit plan", { size: "sm", icon: "done", disabled: true });
    const send = o.listening ? btn("", { size: "icon", variant: "default", icon: "stop", aria: "Stop dictating" }) : btn("", { size: "icon", variant: o.sendPrimary === false ? "secondary" : "default", icon: "send", aria: "Send", disabled: off || o.sendOff });
    const field = `<textarea class="fx-field" rows="1" placeholder="${o.ask ? OWN_WORDS : (o.placeholder ?? "Message the agent…")}"${off ? " disabled" : ""}>${o.value ?? ""}</textarea>`;
    return `<form class="bar" aria-label="Message">${o.request ? request(o.request) : o.ask ? ask(o.ask, off) : ""}${o.menu ? `<div style="position:relative">${commands()}</div>` : ""}${o.attached ?? ""}${field}<div class="row">${more}${attach(off)}${dictate(o, off)}<span class="gap"></span>${commitBtn}${send}</div>${allowOn(o.allowAll)}${o.line ?? ""}</form>`;
  }
  /** The model picker as the narrow layout's sheet. */
  function modelSheet() {
    const it = (mark, name, extra = "", cur = false) => ({ html: `<div class="it"${cur ? ' aria-current="true"' : ""}>${mark}<span>${name}</span>${extra}</div>` });
    const off = `<span class="cap">No runner pool has Codex</span>`;
    return sheet([{ title: "Claude Code" }, it(CLAUDE, "Opus", `<span class="cap">default</span>${icon("passed")}`, true), it(CLAUDE, "Sonnet"), { title: "Codex" }, ...["Astra", "Sol"].map((name) => ({ html: `<div class="it" aria-disabled="true">${OPENAI}<span>${name}</span>${off}</div>` }))], "Model");
  }
  /** ⋯ in an open chat: Allow all actions, Pause, Change model, End chat (`end`: it has nothing to write or send), then Discard apart. */
  const moreSheet = (allowAll = false, { end = false, discard = "Discard", pause = true } = {}) => sheet([{ html: allowRow(allowAll, "it") }, ...(pause ? [{ row: ["held", "Pause"] }] : []), { row: ["ai", "Change model"] }, ...(end ? [{ row: ["done", "End chat"] }] : []), { row: ["delete", discard], danger: true }], "More actions");

  Object.assign(MK_CHATS, { CLAUDE, BEFORE, READ_ONLY, composer, commit, phoneComposer, modelSheet, moreSheet });
})();
