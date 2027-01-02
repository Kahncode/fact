// A step's output (web/src/components/output/): the toolbar, the log's numbered ANSI lines, a transcript's rows (text,
// folded work, calls, subagents, notices, the answer), and the step panel around them (components/run/step-panel.tsx).
// Added to RUNS_KIT, the Runs area's one shared name.
Object.assign(RUNS_KIT, (() => {
  const mark = (text, query) => (query ? text.split(query).join(`<mark>${query}</mark>`) : text);

  // ---- the bar over the log and the transcript (output-toolbar.tsx, search-box.tsx, transcript-view.tsx) ----
  const stepper = (n) => `<span class="fx-errors" role="group" aria-label="Errors"><span>${n} ${n === 1 ? "error" : "errors"}</span><span class="steps"><button aria-label="Previous error">‹</button><button aria-label="Next error">›</button></span></span>`;
  /** { query, pos, errors, live, raw }: raw makes Download a menu (the transcript's). */
  function toolbar({ query = "", pos = "", errors = 0, live = false, raw = false } = {}) {
    const search = `<span class="fx-search">${field("Search", { size: "sm", width: 160, value: query || undefined })}</span>${query ? `<span class="fx-tpos">${pos}</span>` : ""}`;
    const liveBadge = live ? `<span class="fx-livebadge">${dot("running")}Live</span>` : "";
    return `<div class="fx-otbar">${search}${errors ? stepper(errors) : ""}<span class="sp"></span>${liveBadge}${btn("Download", { size: "sm", icon: "download", aria: raw ? "Download: Transcript, Raw transcript" : undefined })}</div>`;
  }
  /** The button over a list scrolled up: what arrived since (`6 new`), or `Latest` once the step ended. */
  const latest = (label) => (label ? `<button class="fx-btn default fx-latest">${icon("latest")}${label}</button>` : "");

  // ---- the log (log-view.tsx): numbered lines, ANSI colours from the 16-colour palette, lifted in dark ----
  const A = (n, text, bold) => `<span style="color:var(--ansi-${n})${bold ? ";font-weight:700" : ""}">${esc(text)}</span>`;
  const LOG = [
    A(8, "14:02:11 ") + "workspace ready at /workspace/atlas (main @ 4f1c2aa)",
    A(8, "14:02:12 ") + A(12, "info", true) + " starting claude_code 2.3.1 · opus",
    A(8, "14:09:40 ") + "$ uv run ruff check .",
    A(8, "14:09:41 ") + A(2, "All checks passed!"),
    A(8, "14:09:41 ") + "$ uv run pytest api/tests -q",
    A(8, "14:09:44 ") + "collected 214 items",
    A(8, "14:10:25 ") + "api/tests/test_checks.py ........" + A(1, "F", true) + "..",
    A(8, "14:10:25 ") + A(1, "FAILED api/tests/test_checks.py::test_flaky_runs_once - assert 2 == 1"),
    A(8, "14:10:25 ") + A(3, "warning: 3 tests took over 2 s (api/tests/test_runs.py::test_finish 3.2 s)"),
    A(8, "14:10:25 ") + A(1, "1 failed", true) + ", " + A(2, "213 passed") + " in 41.2s",
    A(8, "14:13:02 ") + "$ uv run pytest api/tests -q",
    A(8, "14:13:44 ") + A(2, "214 passed", true) + " in 41.9s",
    A(8, "14:16:03 ") + "committed 9c2e7d1 " + A(5, "feat(checks): retry a flaky check once"),
    A(8, "14:16:04 ") + A(15, "(output truncated by the harness)"),
  ];
  /** A longer log, scrolled up: the test run's progress lines between its start and its end. */
  const LONG = [...LOG.slice(0, 6), ...["api/tests/test_access.py", "api/tests/test_artifacts.py", "api/tests/test_auth.py", "api/tests/test_chats.py", "api/tests/test_gates.py", "api/tests/test_inbox.py", "api/tests/test_insights.py", "api/tests/test_projects.py", "api/tests/test_runners.py", "api/tests/test_runs.py", "api/tests/test_settings.py", "api/tests/test_steps.py", "api/tests/test_tasks.py", "api/tests/test_tokens.py", "api/tests/test_webhooks.py"].map((f, i) => A(8, `14:${String(10 + Math.floor(i / 4)).padStart(2, "0")}:${String(10 + i * 3).padStart(2, "0")} `) + f + " " + A(2, "....................")), ...LOG.slice(6)];
  const lline = (n, html) => `<div class="fx-lline"><span class="n">${n}</span><span>${html}</span></div>`;
  /** { live, latest, query, lines }: a step's log, its copy button in a column of its own. */
  function logView({ live = false, label, query = "", lines = LOG, first = 1 } = {}) {
    const rows = lines.map((html, i) => lline(first + i, query ? mark(html, query) : html)).join("");
    return toolbar({ query, pos: "1 of 3", live }) + `<div class="fx-ofill"><div class="rows">${rows}</div>${btn("", { variant: "ghost", size: "icon-xs", icon: "copy", aria: "Copy the log" }).replace("fx-btn", "fx-btn copy")}${latest(label)}</div>`;
  }

  // ---- a transcript's rows (transcript-items.tsx, transcript-calls.tsx, notice-row.tsx) ----
  const row = (n, html) => `<div class="fx-trow"><span class="n">${n ?? ""}</span><div class="x">${html}</div></div>`;
  const text = (t, role = "agent") => `<div class="fx-ttext ${role === "user" ? "user" : ""}">${t}</div>`;
  /** A call: { label, failed, open, input, result, hl, note } */
  function call(c) {
    const head = c.failed ? `<span class="fx-fcall">${c.label} · failed</span>` : `${c.label}${c.note ? `<span class="q"> · ${c.note}</span>` : ""}`;
    const body = c.open ? `<div class="b"><div class="stack" style="gap:2px"><span class="k">Input</span><pre>${c.input}</pre></div><div class="stack" style="gap:2px"><span class="k">${c.failed ? "Error" : "Result"}</span><pre>${c.result}</pre></div></div>` : "";
    return `<div class="fx-call ${c.hl ? "hl" : ""}"><span class="s">${c.open ? "▾" : "▸"} ${head}</span>${body}</div>`;
  }
  /** Folded tool calls: "Worked 41s · read 6 files", its failed calls counted in red; open, its calls. */
  function work(summary, { failed = 0, calls } = {}) {
    const bad = failed ? ` · <span class="bad">● ${failed} failed</span>` : "";
    const open = Boolean(calls);
    return `<div class="fx-work ${open ? "open" : ""}"><div class="l"><span aria-hidden="true">${open ? "▾" : "▸"}</span><span>${summary}${bad}</span></div>${open ? `<div class="calls" role="group" aria-label="Tool calls">${calls.map(call).join("")}</div>` : ""}</div>`;
  }
  const sub = (name, task, status, word, time, errors = 0) =>
    `<button class="fx-sub">${dot(status)}<b>${name}</b><span class="t">${task}</span>${errors ? `<span class="bad">● ${errors} ${errors === 1 ? "error" : "errors"}</span>` : ""}<span class="q">${word}</span><span class="q" style="font-family:var(--font-mono)">${time}</span></button>`;
  const GLYPH = { compaction: "⟲", rate_limit: "◷", api_retry: "↻", background_task: "▶", unknown: "?" };
  const notice = (type, t, severity = "") => `<div style="padding:4px 0"><div class="fx-notice ${type === "unknown" ? "unknown" : severity}"><span aria-hidden="true">${GLYPH[type]}</span>${type === "unknown" ? `Not understood yet: ${t}` : t}</div></div>`;
  const endFail = (outcome) => `<div class="fx-endfail"><span aria-hidden="true">✕</span>Step failed · ${outcome}</div>`;
  const fieldList = (pairs) => `<dl class="fx-rfields">${pairs.map(([k, v]) => `<div><dt>${k}</dt><dd>${v}</dd></div>`).join("")}</dl>`;
  /** The Answer card: its outcome, its fields (or JSON), its usage line. */
  const answer = ({ outcome = "passed", fields, usage, bad = false }) =>
    `<section class="fx-answer ${bad ? "bad" : ""}" aria-label="Answer"><div class="h"><h3>Answer <span class="o">${outcome}</span></h3><span style="margin-left:auto">${seg(["Fields", "JSON"], "Fields")}</span></div>${fieldList(fields)}<p class="u">${usage}</p></section>`;
  /** A transcript: its bar, then its numbered rows; `latest` the button over them. */
  const transcript = (bar, rows, label) => toolbar({ raw: true, ...bar }) + `<div class="fx-trans">${rows.join("")}${latest(label)}</div>`;

  // ---- the step panel (step-panel.tsx): its title, attempts, details folded under one line, then its output ----
  const drows = (pairs) => `<dl class="fx-drows">${pairs.map(([k, v]) => `<div><dt>${k}</dt><dd>${v}</dd></div>`).join("")}</dl>`;
  // the models that answered a step on OpenRouter's router (`models: true`), its main one first
  const MODELS = [["z-ai/glm-5.4", "24 calls · 340K in · 18K out · $1.21"], ["moonshotai/kimi-k2", "5 calls · 61K in · 2.4K out · $0.31"], ["qwen/qwen3-coder", "2 calls · 11K in · 600 out · $0.08"]];
  /** What ran a step: Claude Code, a model on a provider (`provider`), several of them (`models`), or a script that called one (`script`). */
  const harnessRows = (s) => {
    if (s.script) return [["Model", "subquadratic/subq-snap-1.3"]];
    if (s.models) return [["Harness and model", `pi · openrouter · z-ai/glm-5.4<span class="cap" style="display:block">and 2 other models</span>`], ["Model asked for", "openrouter/auto-code"], ["Harness version", mono("1.11.0")]];
    if (s.provider) return [["Harness and model", "pi · openrouter · z-ai/glm-5.4"], ["Harness version", mono("1.11.0")]];
    return [["Harness and model", "claude-code · claude-opus-5-5"], ["Model asked for", "opus"], ["Harness version", mono("2.3.1")]];
  };
  /** step: { status, state, time, cost, attempt, harness, provider, models, script, open } */
  function stepDetails(s) {
    const cost = s.cost ? `<span class="mono">cost ${s.cost}</span>` : "";
    const status = drows([["State", `${dot(s.status)} ${s.state}`], ["Executor", s.executor ?? "agent"], ...(s.harness === false ? [] : harnessRows(s)), ["Started", s.started ?? "yesterday"], ["Ended", s.ended ?? "yesterday"], ["Duration", mono(s.time)], ["Waiting for you", mono(s.wait ?? "0s")]]);
    const usage = drows([["Cost", `<b style="font-family:var(--font-mono)">${s.cost ?? "—"}</b>`], ...(s.script ? [["Tokens in · out", "9.4K · 0"], ["Cache read · write", "0 · 0"]] : [["Tokens in · out", "412K · 21K"], ["Cache read · write", "1.4M · 96K"], ["Turns", "31"], ["Peak context", "118K"]])]);
    const models = s.models ? `<section aria-label="Models that answered" class="stack" style="gap:4px;grid-column:1/-1"><h3 style="font-size:16px;line-height:24px">Models that answered</h3>${drows(MODELS.map(([model, used]) => [model, mono(used)]))}</section>` : "";
    return `<details class="fx-sdet"${s.open ? " open" : ""}><summary>${dot(s.status)}<span>${s.state}</span><span class="mono">${s.time}</span>${cost}<span class="k">Details</span></summary><div class="grid">${status}${s.harness === false ? "" : usage}${models}</div></details>`;
  }
  /** The Tasks tab, the tasks a step filed: Created and Edited apart; a key the mirror no longer has shows alone. */
  const filed = () =>
    `<div class="stack" style="gap:12px;flex:1;overflow:auto"><div class="fx-filed"><h5>Created</h5><ul><li><a href="#"${go("task")}>Drop the unused retry helper</a><span class="k">#243</span><a class="fx-ext" href="#" aria-label="Open in the task tracker">${icon("external")}</a></li><li>${taskRef("#244")}</li></ul></div><div class="fx-filed"><h5>Edited</h5><ul><li><a href="#"${go("task")}>Import tasks from a CSV file</a><span class="k">#236</span><a class="fx-ext" href="#" aria-label="Open in the task tracker">${icon("external")}</a></li></ul></div></div>`;
  /** p: { title, attempts: [labels], attempt, details, before, tabs, tab, body } */
  function stepPanel(p) {
    const head = `<div class="hd"><div class="stack" style="gap:0"><h2>${p.title}</h2>${RUN_GRAPH.about(p.title)}</div>${btn("", { variant: "ghost", size: "icon-sm", icon: "close", aria: "Close the step panel", to: ["run", p.back ?? "Succeeded with a merged PR"] })}</div>`;
    const output = p.tabs ? `<section aria-label="Output" class="stack" style="gap:8px;flex:1;min-height:0">${contentTabs(p.tabs, p.tab)}${p.body}</section>` : "";
    return `<aside class="panel" aria-label="Step ${p.title}"><span class="grip" aria-hidden="true"></span>${head}${contentTabs(p.attempts, p.attempt)}${p.before ?? ""}${stepDetails(p.details)}${output}</aside>`;
  }

  return { mark, toolbar, latest, logView, LOG, LONG, row, text, call, work, sub, notice, endFail, answer, fieldList, transcript, stepDetails, stepPanel, filed, stepper };
})());
