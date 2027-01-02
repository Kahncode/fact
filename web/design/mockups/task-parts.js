// The parts of a task's page (task.js draws its states): its header (detail-header.tsx), the Needs you cards it shows
// (needs-you/gate.tsx, held.tsx, human-task.tsx), its description, its runs (task-runs.tsx) and its sidebar
// (task-sidebar.tsx, task-fields.tsx, task-schedule.tsx). One global, read by task.js alone.
const TASK_PAGE_PARTS = (() => {
  const VIEWER_HINT = "You can view this project, not change it: that needs write access to the repository on GitHub.";
  const PUBLIC_HINT = "This is a public view: it cannot be modified.";
  const PLACEHOLDER = "What you did or found, and what the agent should do next.";
  const area = (placeholder, value = "") => `<textarea class="fx-field" rows="2" placeholder="${placeholder}">${value}</textarea>`;
  const labeled = (label, control, help = "") => `<div class="stack" style="gap:4px"><label class="fx-label">${label}</label>${control}${help ? `<span class="fx-help">${help}</span>` : ""}</div>`;
  const sm = (label, name, variant = "secondary", extra = {}) => btn(label, { icon: name, variant, size: "sm", ...extra });
  const code = (text) => text.replace(/`([^`]+)`/g, '<code style="font-size:13px">$1</code>');

  /** The banner a read-only viewer sees at the top of the project's pages. */
  function banner(t) {
    if (t.viewer === "read") return `<div class="fx-callout banner" role="status">${icon("user")}<span><b>Read only.</b> You can view this project. Your access comes from GitHub: write access to the repository lets you act here.</span></div>`;
    if (t.viewer === "public") return `<div class="fx-callout banner" role="status">${icon("makePublic")}<span><b>Public view, read only.</b> Sign in to interact.</span><a href="#" style="color:var(--sage-ink)"${go("login")}>Sign in</a></div>`;
    return "";
  }
  /** A read-only viewer: every call to action shown, disabled, the first one's tooltip open. */
  function off(t, html) {
    if (!t.viewer) return html;
    const tip = `<span class="fx-tip" style="position:absolute;top:calc(100% + 6px);left:0;width:288px;z-index:5">${t.viewer === "read" ? VIEWER_HINT : PUBLIC_HINT}</span>`;
    return html
      .replace(/<button class="fx-btn (default|secondary|destructive) /g, '<button disabled class="fx-btn $1 ')
      .replace(/<select /g, "<select disabled ")
      .replace(/<textarea /g, "<textarea disabled ")
      .replace('<div class="fx-switch', '<div style="opacity:.5" class="fx-switch')
      .replace("<!--tip-->", tip);
  }

  // The Needs you cards: what the task needs from a person, its buttons on a line of their own at the left.
  const card = (name, lead, reason, body, buttons) =>
    `<section class="fx-callout attention" aria-label="Needs you"><div class="fx-needcard"><p class="why">${icon(name)}<span><b>${lead}</b> ${reason}</span></p>${body}<div class="row" style="gap:8px">${buttons}</div></div></section>`;
  const HANDOFF = "Checks failed twice on test_login_redirect: the redirect races the session cookie when the test server is slow.\nTried: waiting for the cookie before the redirect (still fails 1 in 12).\nNext: the session middleware sets the cookie after the response starts; it may need to move before the redirect.";
  /** Stop, Drop, or the last run and the step: behind ⋯, after Chat. */
  const CARD_MORE = moreBtn({ sm: true });
  const NEEDS = {
    gate: () => card("question", "Needs instruction.", "The agent has a question.", `<p>Should a delivery that keeps failing stop after 5 attempts, or keep retrying once an hour for a day?</p>${labeled("Your answer", area("Your answer"))}`, sm("Answer", "send", "default", { disabled: true }) + split("Chat", { size: "sm", to: ["chat"] }) + CARD_MORE),
    action: () => card("needsHuman", "Needs human action.", "Do what the task says, then choose Done.", labeled("Instructions (optional)", area(PLACEHOLDER)), sm("Done", "done", "default") + split("Chat", { size: "sm", to: ["chat"] })),
    reschedule: () => card("question", "Needs instruction.", "<b>Checks</b> still not passing after 2 attempts.", `<pre class="fx-surface compact" style="margin:0;white-space:pre-wrap;font:13px/20px var(--font-mono)">${HANDOFF}</pre>${labeled("Instructions (optional)", area(PLACEHOLDER))}`, sm("Reschedule", "retry", "default") + split("Chat", { size: "sm", to: ["chat"] }) + CARD_MORE),
    human: () => card("needsHuman", "Needs human action.", "Do what the task says, then choose Done.", "", sm("Done", "done", "default") + split("Chat", { size: "sm", to: ["chat"] }) + CARD_MORE),
  };

  // What shows under the header: Run now's form, Drop's form, a failed refresh from the tracker.
  const BELOW = {
    runNow: () => `<form class="fx-surface fx-tform" aria-label="Run now">${labeled("Instructions for the next run (optional)", area(PLACEHOLDER))}<div class="row" style="gap:8px">${sm("Start", "start", "default")}${sm("Cancel", "")}</div></form>`,
    drop: () => `<form class="fx-surface fx-tform" aria-label="Drop task">${labeled("Reason (optional)", area("Done elsewhere, out of scope, a duplicate…"), "fact closes the task as not planned, with your reason in a comment.")}<div class="row" style="gap:8px">${sm("Drop", "drop", "destructive")}${sm("Cancel", "")}</div></form>`,
    refreshFailed: () => `<div class="fx-callout error tiny" role="alert"><span>Could not refresh from the task tracker: showing fact's last copy. <a href="#">Try again</a></span></div>`,
  };

  const figure = (name, label, value) => `<div class="fx-figure" role="group" aria-label="${label}">${icon(name)}<span>${value}</span></div>`;
  const originKey = (t) => (t.internal ? `<code class="fx-okey">${t.key}</code>` : `<a class="fx-okey" href="#" aria-label="Open ${t.key} in the task tracker">${t.key}${icon("external")}</a>`);
  /** The header: the key over the title, the actions at its right (under it on a phone), the chip and figures, what opened under it. */
  function header(t, narrow) {
    const facts = chip(t.tone, t.state, { sm: false }) + (t.figures ? figure("time", "Run time", t.figures[0]) + figure("cost", "Total cost", t.figures[1]) : "");
    const tip = t.tipOpen ? `<span class="fx-tip" style="position:absolute;top:calc(100% + 6px);right:0;white-space:nowrap;z-index:5">${t.tip}</span>` : "<!--tip-->";
    const main = `<span style="position:relative;display:inline-flex;gap:8px">${t.main}${tip}</span>`;
    const phoneMore = () => btn("", { icon: "actions", size: "icon", aria: "More actions" }).replace("fx-btn secondary icon", "fx-btn secondary icon fx-pmore");
    const others = narrow ? (t.second || t.more ? phoneMore() : "") : (t.second ?? "") + (t.more ? moreBtn({ rows: t.more, open: t.sheetOpen }) : "");
    const acts = `<div class="acts"${narrow ? ' style="justify-content:flex-start"' : ""}>${main}${others}</div>`;
    const title = `<div class="stack"><div>${originKey(t)}</div><h1${narrow ? ' style="font-size:24px;line-height:32px"' : ""}>${t.title}</h1></div>`;
    const top = narrow ? `${title}${acts}` : `<div class="top">${title}${acts}</div>`;
    return `<header class="fx-dhead">${top}<div class="facts">${facts}</div>${t.below ? BELOW[t.below]() : ""}</header>`;
  }

  function description(t) {
    const copy = t.placeholder ? "" : btn("", { icon: "copy", variant: "ghost", size: "icon-xs", aria: "Copy the description" });
    const body = t.placeholder ? loading("Reading the description from the task tracker…") : `<div class="b">${code(t.body)}</div>`;
    return `<section class="fx-surface fx-desc" aria-label="Description"><div class="h"><span class="fx-label">Description</span>${copy}</div>${body}</section>`;
  }
  const runCells = (r) => [`<span class="fx-tstate" style="display:inline-flex;align-items:center;gap:6px">${dot(r[0])}${r[1]}</span>`, r[2], `<span style="white-space:nowrap">${r[3]}</span>`, r[4], r[5], r[6] || ""];
  function runsSection(t, narrow) {
    const head = `<h4 class="fx-grouph">${icon("runs")}Runs${t.placeholder ? "" : ` <b>${t.runs.length}</b>`}</h4>`;
    if (t.placeholder) return `<section class="fx-tgroup">${head}${loading("Loading the runs…")}</section>`;
    if (!t.runs.length) return `<section class="fx-tgroup">${head}<p class="cap" style="font-size:14px">fact has not run this task yet.</p></section>`;
    const html = narrow
      ? list(t.runs.map((r) => ({ title: `${r[1]}, ${r[3]}`, facts: [dot(r[0]), r[2], r[4], r[5], ...(r[6] ? [r[6]] : [])], end: "", to: ["run"] })))
      : table(["Status", "Workflow", "When", ["Duration", "num"], ["Cost", "num"], "PR"], t.runs.map((r) => ({ cells: runCells(r), to: ["run"] })));
    return `<section class="fx-tgroup">${head}${html}</section>`;
  }

  const section = (term, value) => `<div><dt>${term}</dt><dd>${value}</dd></div>`;
  const NONE = muted("None");
  /** A section's tasks: past six, the first five and a button showing them all. */
  const keys = (list, state = "Ready") => (list?.length > 6 ? keyRows(list.slice(0, 5), state) + btn(`Show all ${list.length}`, { variant: "link", size: "sm" }) : keyRows(list, state));
  const keyRows = (list, state) => (list?.length ? `<ul>${list.map((k) => `<li>${Array.isArray(k) ? `${taskRef(k[0], ["task", state])} <span class="n">${k[1]}</span>` : taskRef(k, ["task", state])}</li>`).join("")}</ul>` : NONE);
  const choice = (value, danger = false) => select(value, { size: "" }).replace('class="fx-field "', `class="fx-field sm${danger ? " danger" : ""}"`);
  const readySwitch = (on, hints) => `<div class="fx-switch ${on ? "on" : ""}"><span>${on ? "Ready" : "Planned"}<span class="cap"> · ${on ? hints[0] : hints[1]}</span></span><span class="track"></span></div>`;
  const humanSwitch = `<div class="fx-switch" aria-disabled="true" style="opacity:.6"><span>Never ready<span class="cap"> · only a person does it</span></span><span class="track"></span></div>`;
  const totals = (t) => {
    if (!t.figures) return muted("Never run");
    const rows = [["Runs", t.runs.length], ["Run time", t.figures[0] + (t.state === "Needs you" && t.runs.length ? ` <span class="cap">· waiting for you 12m</span>` : "")], ["Cost", t.figures[1]]];
    return `<div class="fx-kv"><div><dl>${rows.map(([k, v]) => `<dt>${k}</dt><dd>${v}</dd>`).join("")}</dl></div></div>`;
  };
  const otherLabels = (t) => {
    const shown = (t.labels ?? []).filter((l) => !/^(fact:(ready|planned|idea|needs-human)$|priority:|complexity:|type:(?!epic$))/i.test(l));
    return section("Other labels", shown.length ? `<ul class="tags">${shown.map((l) => `<li>${tag(l)}</li>`).join("")}</ul>` : NONE);
  };
  function fields(t) {
    if (t.closed || t.internal) {
      const ready = t.schedule ? section("Ready", readySwitch(true, ["runs when it fires", "the schedule is ignored"])) : "";
      return ready + section("Priority", t.priority) + section("Type", t.type) + section("Complexity", t.complexity) + otherLabels(t);
    }
    const urgent = t.priority === "urgent" || t.priority === "high";
    const type = t.type === "human" ? "human" : choice(t.type);
    return section("Ready", t.type === "human" ? humanSwitch : readySwitch(t.ready, ["the scheduler may start it", "not approved yet"])) + section("Priority", choice(t.priority, urgent)) + section("Type", type) + section("Complexity", choice(t.complexity)) + otherLabels(t);
  }
  function relations(t) {
    if (t.internal) return "";
    const r = t.relations ?? {};
    const waiting = r.hidden ? section("Waiting on", muted("a blocker fact cannot see")) : r.waiting ? section("Waiting on", keys(r.waiting, "Waiting at a gate")) : "";
    return section("Parent", keys(r.parent)) + waiting + section("Sub-issues", NONE) + section("Depends on", keys(r.depends, "Waiting at a gate")) + section("Blocks", keys(r.blocks, "Blocked by another task"));
  }
  const SCHEDULE = `<div class="fx-kv"><div><dl><dt>Cron</dt><dd style="font-family:var(--font-sans)"><span class="fx-cron" style="align-items:flex-end"><span class="c">0 5 1 * * <span>UTC</span></span><span class="e">At 05:00, on day 1 of the month</span></span></dd><dt>Next fire</dt><dd style="font-family:var(--font-sans)">in 9 days</dd><dt>File</dt><dd><a href="#" style="font-size:12px;color:var(--ink);word-break:break-all">.fact/schedules/dependency-review.yaml</a></dd></dl></div></div>`;
  /** The sidebar: its state and queue place, its schedule, its runs added up, fact's labels, its relations. */
  function sidebar(t) {
    const stateLine = `<div class="stack" style="gap:4px"><span class="fx-tstate" style="display:inline-flex;align-items:center;gap:6px">${dot(t.tone)}${t.state}</span>${t.place.startsWith("<") ? t.place : `<span>${t.place}</span>`}</div>`;
    const planned = t.plannedIn ? section("Planned in", `<a class="fx-link-mono" href="#"${go("chat")}>${t.plannedIn}</a>`) : "";
    const schedule = t.schedule ? section("Schedule", SCHEDULE) : "";
    return `<dl class="fx-tside" aria-label="About the task">${section("State and queue place", stateLine)}${schedule}${section("All runs", totals(t))}${planned}${fields(t)}${relations(t)}</dl>`;
  }

  /** The page: its header, then the main column beside the sidebar (on a phone one Details card, last). */
  function detail(t, narrow) {
    const needs = t.needs && !t.placeholder ? NEEDS[t.needs]() : "";
    const main = `<div class="stack">${needs}${description(t)}${runsSection(t, narrow)}</div>`;
    const sheetHtml = narrow && t.sheetOpen ? sheet([{ title: "More actions" }, ...t.sheet.map(([name, label, danger]) => ({ row: [name, label], danger }))], "More actions") : "";
    if (narrow) return `${header(t, true)}${main}<h4 class="fx-grouph">Details</h4><div class="fx-surface">${sidebar(t).replace("fx-tside", "fx-tside narrow")}</div>${sheetHtml}`;
    return `${header(t, false)}<div class="fx-tpage">${main}<aside>${sidebar(t)}</aside></div>`;
  }

  return { banner, off, detail };
})();
