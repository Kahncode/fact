// Chats: what a person attaches to a message (docs/spec/chat-files.md, What a person attaches): the row of files above
// the message field, each with its upload's progress and Remove, a file the composer refused, and the files in the
// person's message. Drawn in the draft chat "Group runs by workflow" (#246), as chat-files.js.
(() => {
  const M = MK_CHATS;
  const PICTURE = "runs-tab.png";
  const DOCUMENT = "grouping-notes.pdf";

  /** What the person attached as a picture: the Runs tab as it is, its runs in one long table. */
  function screenshot(width) {
    const bar = (x, y, w, fill) => `<rect x="${x}" y="${y}" width="${w}" height="12" rx="4" style="fill:var(--${fill});stroke:var(--line)"/>`;
    const row = (w, i) => bar(24, 68 + i * 26, w, "paper-sunken") + bar(248, 68 + i * 26, 72, i % 3 ? "paper-sunken" : "sage-soft") + bar(352, 68 + i * 26, 48, "paper-sunken");
    return `<svg viewBox="0 0 424 240" preserveAspectRatio="xMidYMid slice" width="${width}" role="img" aria-label="${PICTURE}"><rect width="424" height="240" style="fill:var(--paper-raised)"/><text x="24" y="40" style="fill:var(--ink);font:600 18px var(--font-sans)">Runs</text>${[184, 152, 200, 168, 136, 192].map(row).join("")}</svg>`;
  }

  /** One file above the message field: `picture` its drawing, else its name and size; `sent` its upload's percentage. */
  function attached(name, size, { picture, sent } = {}) {
    const what = picture ? `<span class="thumb">${picture}</span>` : `<span class="t"><span>${name}</span><span class="size">${size}</span></span>`;
    const progress = sent === undefined ? "" : `<span class="up">${sent}%<span class="fx-meter" role="meter" aria-label="Uploading ${name}" aria-valuenow="${sent}" aria-valuemin="0" aria-valuemax="100"><i style="width:${sent}%"></i></span></span>`;
    return `<li class="fx-attach">${what}${progress}${btn("", { variant: "ghost", size: "icon-sm", icon: "close", aria: `Remove ${name}` })}</li>`;
  }
  const row = (files) => `<ul class="fx-attached" aria-label="Attached files">${files.join("")}</ul>`;
  /** A file of a sent message that is no picture: its name and size, downloaded when pressed. */
  const download = (name, size) => `<a href="#" class="fx-msgfile">${icon("download")}<span class="name">${name}</span><span class="size">${size}</span></a>`;

  const READY = [attached(PICTURE, "412 KB", { picture: screenshot(424) }), attached(DOCUMENT, "1.8 MB")];
  const REFUSED = `<p class="err" role="alert">video.mov was not attached: it is larger than 20 MB</p>`;
  const MESSAGE = "Group the Runs tab by workflow, with each group's count. This is the tab today, and what we noted.";
  const REPLY = "The state, then the task. This is the tab today, and what we noted.";

  /** The chat with a message being written, its files above the field. */
  const writing = (o) => ({
    opened: "c-11",
    head: { crumbs: M.taskCrumbs("#246"), title: "Group runs by workflow", facts: "1 turn · $0.19", state: ["waiting", "Waiting for you"] },
    rows: [M.user("Group the Runs tab by workflow.", { who: DATA.me.name }), M.turn(["Which part of the tab do you look at first?"], { age: "just now", work: M.fold("Worked 38s · read 3 files") })],
    composer: M.composer({ model: "closed", sendPrimary: true, after: M.commit(), ...o }),
    panel: "",
    phone: { tabs: false, composer: M.phoneComposer(o) },
  });

  /** The chat with the files in the person's message, and the agent's answer to them. */
  const sent = () => ({
    ...writing({}),
    rows: [
      M.user(MESSAGE, { who: DATA.me.name, files: [M.shown(PICTURE, screenshot(424), { picture: true }), download(DOCUMENT, "1.8 MB")] }),
      M.turn(["The table mixes both workflows, and your notes ask for the count beside each name. I would group the rows and keep the newest first in each group.", "Should the groups start open or closed?"], { age: "just now", work: M.fold("Worked 52s · read 4 files") }),
    ],
  });

  Object.assign(M.STATES, {
    "Files attached": () => writing({ value: REPLY, attached: row(READY) }),
    "Attached file uploading": () => writing({ value: REPLY, attached: row([...READY, attached("runs-export.csv", "6.4 MB", { sent: 60 })]), sendOff: true }),
    "Attached file refused": () => writing({ value: REPLY, attached: row(READY), line: REFUSED }),
    "Message with files": sent,
  });
})();
