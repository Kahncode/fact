// Settings: the Danger zone at the end of a project's Settings (web/src/components/settings/danger-zone.tsx and its
// rows): pause and resume, Make public or Make private, Delete project with its typed-name dialog.
(() => {
  const P = SETTINGS_PARTS;
  const ME = DATA.project;
  const PAUSE_LINE = "fact starts nothing by itself in a paused project. Runs already going finish, and you can still start work. With nothing open, fact stops syncing the project until someone opens it.";
  const BUSY = "A project with a run in progress cannot be deleted. Wait for it, stop it, or pause the project.";

  /** The Danger zone's three rows. o: paused, isPublic, busy (a run open), pending (which button), error (which row). */
  function dangerZone(o = {}, n = false) {
    const err = (row, text) => (o.error === row ? actionError(text) : "");
    const pause = P.dangerRow(
      o.paused ? "This project is paused" : "Pause this project",
      PAUSE_LINE,
      btn(o.paused ? "Resume project" : "Pause project", { icon: o.paused ? "start" : "held", pending: o.pending === "pause" }),
      n,
      err("pause", "Could not pause or resume the project: the API did not answer."),
    );
    const visibility = o.isPublic
      ? P.dangerRow("This project is public", "Anyone, signed in or not, reads its runs, logs, transcripts and tasks. Making it private stops that from now on.", btn("Make private", { icon: "makePrivate", pending: o.pending === "private" }), n, err("private", "Could not make the project private: the API did not answer."))
      : P.dangerRow("Make this project public", "Anyone, signed in or not, could read its runs, logs, transcripts and tasks. Every repository must be public on GitHub.", btn("Make public", { icon: "makePublic" }), n);
    const deleteButton =
      o.busy && !o.paused
        ? btn("Pause project", { icon: "held", pending: o.pending === "delete-pause" })
        : btn("Delete project", { icon: "delete", disabled: o.busy });
    const remove = P.dangerRow("Delete this project", o.busy ? BUSY : "Deletes its runs, tasks, costs and notifications from fact; GitHub keeps everything.", deleteButton, n);
    return P.danger(pause + visibility + remove);
  }
  P.dangerZone = dangerZone;

  /** A `Dialog`: its title and close icon, then its content; centred over the frame. */
  const modal = (title, body) =>
    `<div class="mk-backdrop" style="padding:0 16px"><div class="fx-popover fx-dialog" role="dialog" aria-label="${title}" style="width:100%;max-width:448px"><div class="row" style="justify-content:space-between;flex-wrap:nowrap"><h2 style="font-size:18px;line-height:28px">${title}</h2>${btn("", { variant: "ghost", size: "icon-sm", icon: "close", aria: "Close" })}</div>${body}</div></div>`;
  /** The typed name that enables the destructive button, the API's refusal over the buttons. */
  function typedName(typed, action, icon, { pending, error } = {}) {
    const input = `<label class="stack" style="gap:4px;font-size:14px"><span>Type <b style="font-family:var(--font-mono);font-weight:500">${ME}</b> to confirm</span><input class="fx-field mono" autocomplete="off"${typed ? ` value="${typed}"` : ""}></label>`;
    const buttons = `<div class="row" style="justify-content:flex-end">${btn("Cancel")}${btn(action, { variant: "destructive", icon, disabled: typed !== ME, pending })}</div>`;
    return `<div class="stack" style="gap:12px">${input}${error ? actionError(error) : ""}${buttons}</div>`;
  }

  const EXPOSED = ["step logs and agent transcripts", "prompts and handoff notes", "task bodies, comments and answers", "run costs and tokens", "the whole run history, past runs included"];
  function makePublic(typed, more) {
    const list = `<div class="stack" style="gap:4px;font-size:14px"><p>Anyone, signed in or not, can then read ${ME}:</p><ul style="margin:0;padding-left:20px">${EXPOSED.map((i) => `<li>${i}</li>`).join("")}</ul></div>`;
    const risk = `<p style="font-size:14px">Agents echo whatever they read or run: environment values, file contents, command output. A secret that reaches a log becomes public with it. fact scrubs what visitors see, but the scrubber is best-effort, not a guarantee.</p>`;
    const after = P.line("Making the project private again stops access, but cannot recall what was already seen or cached elsewhere. Every repository of the project must be public on GitHub; fact checks when you confirm.");
    return modal(`Make ${ME} public`, list + risk + after + typedName(typed, "Make public", "makePublic", more));
  }
  function deleteDialog(typed, more = {}) {
    const goes = more.counting
      ? "its runs (with their steps, logs and outputs) and tasks, its costs and its notifications"
      : "its 48 runs (with their steps, logs and outputs) and 64 tasks, its costs ($112.40) and its notifications";
    const body = `<p style="font-size:14px">This deletes ${ME} from fact at once, with ${goes}. It cannot be undone.</p>${P.line("Nothing on GitHub changes: issues, labels, pull requests, branches and the App installation stay as they are, so adding the repository again picks them up.")}`;
    return modal(`Delete ${ME}`, body + typedName(typed, "Delete project", "delete", more));
  }

  const ZONE = {
    Default: {},
    Pausing: { pending: "pause" },
    Paused: { paused: true },
    "Pause error": { error: "pause" },
    Public: { isPublic: true },
    "Making private": { isPublic: true, pending: "private" },
    "Make private error": { isPublic: true, error: "private" },
    "Run in progress": { busy: true },
    "Run in progress, pausing": { busy: true, pending: "delete-pause" },
    "Run in progress, paused": { busy: true, paused: true },
  };
  const DIALOG = {
    "Make public": () => makePublic(""),
    "Make public, name typed": () => makePublic(ME),
    "Making public": () => makePublic(ME, { pending: true }),
    "Make public refused": () => makePublic(ME, { error: "Could not make the project public: acme/atlas-docs is not public on GitHub." }),
    "Delete project, counting": () => deleteDialog("", { counting: true }),
    "Delete project": () => deleteDialog(""),
    "Delete project, name typed": () => deleteDialog(ME),
    Deleting: () => deleteDialog(ME, { pending: true }),
    "Delete error": () => deleteDialog(ME, { error: "Could not delete the project: a run started meanwhile." }),
  };

  const draw = (state, n) => {
    const zone = dangerZone(ZONE[state] ?? {}, n);
    const banner = state.endsWith("aused") ? P.pausedBanner() : "";
    return banner + P.wrap(P.head(P.headActions(), n) + zone, n) + (DIALOG[state] ? DIALOG[state]() : "");
  };

  screen({
    id: "settings-danger",
    area: "Settings",
    name: "Settings: Danger zone",
    tab: "Settings",
    note: "The end of a project's Settings, in red: what stops the factory working on it, what opens it to anyone, and what deletes it. Each action that cannot be taken back asks for the project's name.",
    states: [...Object.keys(ZONE), ...Object.keys(DIALOG)],
    desktop: (state) => draw(state, false),
    phone: (state) => draw(state, true),
  });
})();
