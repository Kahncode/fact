// The run page's parts (web/src/components/run/), shared by the Runs area's files through one name, RUNS_KIT: the
// header, the graph, the steps table and list, and the Needs you card. A run is described as `{ key, title, status,
// state, nodes, ... }`; a node as [label, executor, status, seconds, attempts, cost], status one of the graph's.
const RUNS_KIT = (() => {
  addIcons({
    minus: '<path d="M5 12h14"/>',
    locate: '<line x1="2" x2="5" y1="12" y2="12"/><line x1="19" x2="22" y1="12" y2="12"/><line x1="12" x2="12" y1="2" y2="5"/><line x1="12" x2="12" y1="19" y2="22"/><circle cx="12" cy="12" r="7"/><circle cx="12" cy="12" r="3"/>',
  });

  /** formatDuration (lib/format.ts): 45s, 6m 02s, 1h 10m. */
  const dur = (s) => {
    if (s === null || s === undefined) return "—";
    const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), x = Math.floor(s % 60);
    if (h) return `${h}h ${String(m).padStart(2, "0")}m`;
    return m ? `${m}m ${String(x).padStart(2, "0")}s` : `${x}s`;
  };
  const DOT = { not_started: "queued", running: "running", passed: "passed", failed: "failed", skipped: "queued", waiting: "waiting" };
  const WORD = { not_started: "Not started", running: "Running", passed: "Passed", failed: "Failed", skipped: "Skipped", waiting: "Waiting for you" };
  const EXEC = { agent: "agent", checks: "checks", gate: "gate", github: "pr", script: "script" };
  const ran = (status) => status !== "not_started" && status !== "skipped";

  /** The standard workflow's stages, every one not started: a run's own nodes replace the first of them. */
  const STAGES = [["Implement", "agent"], ["Checks", "checks"], ["Review", "agent"], ["Open PR", "github"], ["Wait for CI", "github"], ["Wait for review", "github"], ["Merge", "github"]];
  const nodesOf = (done) => STAGES.map((stage, i) => done[i] ?? [...stage, "not_started", null, 1]);

  // ---- the header (run-header.tsx, DetailHeader) ----
  const fig = (name, label, value) => `<div class="fx-fig" role="group" aria-label="${label}">${icon(name)}<b>${value}</b></div>`;
  function prList(run) {
    if (!run.prs) return "";
    const many = new Set(run.prs.map((p) => p.repo)).size > 1;
    const item = (p) => `<li class="c"><a class="fx-pr" href="#" title="acme/${p.repo}#${p.n}"><svg class="fx-icon" style="color:var(--pr-${p.state})" aria-hidden="true"><use href="#i-pr"/></svg><span>${many ? `<span class="repo">${p.repo}</span>` : ""}#${p.n}</span></a></li>`;
    const how = run.merged ? `<li class="cap" style="font-size:14px" aria-label="How it merged">${run.merged}</li>` : "";
    return `<ul class="fx-prs" aria-label="Pull requests">${run.prs.map(item).join("")}${how}</ul>`;
  }
  /** Add instruction and Stop while the run goes; off, with why in their tooltip, for a viewer who may not act. */
  function actions(run, off) {
    if (run.status === "passed" || run.status === "failed" || run.ended) return "";
    const why = off ? { disabled: true } : {};
    const wrap = (html) => (off ? `<span title="${off}">${html}</span>` : html);
    return wrap(btn("Add instruction", { icon: "instruct", ...why })) + wrap(btn("Stop", { variant: "destructive", icon: "stop", ...why }));
  }
  function header(run, { off, below = "" } = {}) {
    const reason = run.reason ? callout("attention", "info", run.reason) : "";
    const cost = run.cost + (run.unknown ? "<s>+?</s>" : "");
    const facts = `<span class="row" style="gap:8px">${chip(run.status, run.state, { sm: false })}${reason}</span>${fig("time", "Duration", run.time)}${fig("cost", "Total cost", cost)}${prList(run)}${run.extra ?? ""}`;
    const head = `<div class="stack">${run.above ?? `<span class="row" style="gap:12px">${taskRef(run.key)}</span>`}<h1>${run.title}</h1></div>`;
    return `<header class="fx-rhead"><div class="top">${head}<div class="row" style="gap:8px">${actions(run, off)}</div></div><div class="facts">${facts}</div>${below}</header>`;
  }

  // ---- the graph (run-graph.tsx, graph-parts.tsx): nodes placed in rows that wrap, edges in one SVG under them ----
  const W = 176, H = 64, GX = 40, GY = 48, PAD = 24, TOP = 40;
  const place = (i, cols) => ({ x: PAD + (i % cols) * (W + GX), y: TOP + Math.floor(i / cols) * (H + GY) });
  const arrowRight = (x, y) => `M${x} ${y} l-8 -4.5 v9 z`;
  const arrowDown = (x, y) => `M${x} ${y} l-4.5 -8 h9 z`;
  function edgePath(a, b) {
    const y1 = a.y + H / 2, y2 = b.y + H / 2;
    if (a.y === b.y) return [`M${a.x + W} ${y1} H${b.x - 2}`, arrowRight(b.x, y2)];
    const gutter = a.y + H + GY / 2;
    return [`M${a.x + W} ${y1} h12 V${gutter} H${b.x - 14} V${y2} H${b.x - 2}`, arrowRight(b.x, y2)];
  }
  function loopPath(from, to) {
    const sx = from.x + W * 0.65, ex = to.x + W * 0.35, rise = 30;
    return [`M${sx} ${from.y} C${sx} ${from.y - rise} ${ex} ${to.y - rise} ${ex} ${to.y - 2}`, arrowDown(ex, to.y)];
  }
  const stroke = (taken) => (taken ? "stroke:var(--graph-taken);stroke-width:2.4" : "stroke:var(--graph-untaken);stroke-width:1.25;stroke-dasharray:5 4");
  const fill = (taken) => `fill:var(${taken ? "--graph-taken" : "--graph-untaken"});stroke:none`;
  const edgeSvg = ([line, head], taken) => `<path d="${line}" style="${stroke(taken)}"/><path d="${head}" style="${fill(taken)}"/>`;

  function nodeHtml([label, executor, status, seconds, attempts = 1], at, { selected, to } = {}) {
    const cls = { not_started: "todo", skipped: "skipped" }[status] ?? status;
    const badge = attempts > 1 ? `<span class="x" aria-hidden="true">×${attempts}</span>` : "";
    const meta = ran(status) ? `<span class="m"><span>${WORD[status]}</span><span>${seconds === null ? "" : dur(seconds)}</span></span>` : "";
    const link = to ? go(...to) : "";
    return `<button class="fx-node ${cls} ${selected ? "selected" : ""}" style="left:${at.x}px;top:${at.y}px"${link} aria-pressed="${Boolean(selected)}"><span class="n">${ran(status) ? dot(DOT[status]) : ""}${icon(EXEC[executor])}<span class="l">${label}</span>${badge}</span>${meta}</button>`;
  }
  /** `loops`: [from, to, taken] by node index; `selected`: a node's index; `to`: the screen a node opens. */
  function graph(nodes, { cols = 4, loops = [], selected, to } = {}) {
    const at = nodes.map((_, i) => place(i, cols));
    const edges = nodes.slice(1).map((n, i) => edgeSvg(edgePath(at[i], at[i + 1]), ran(nodes[i][2]) && ran(n[2])));
    const backs = loops.map(([from, target, taken]) => edgeSvg(loopPath(at[from], at[target]), taken));
    const rows = Math.ceil(nodes.length / cols);
    const height = TOP + rows * H + (rows - 1) * GY + PAD;
    const ctl = `<div class="fx-gctl"><button aria-label="Zoom in">${icon("add")}</button><button aria-label="Zoom out">${icon("minus")}</button><button aria-label="Follow the run" aria-pressed="true">${icon("locate")}</button></div>`;
    const body = nodes.map((n, i) => nodeHtml(n, at[i], { selected: i === selected, to })).join("");
    return `<div class="fx-rgraph" style="--h:${height}px" role="group" aria-label="Run graph"><svg class="edges" aria-hidden="true">${edges.join("")}${backs.join("")}</svg>${body}${ctl}</div>`;
  }
  /** The narrow layout's Graph: the nodes one under the other. */
  function vgraph(nodes, to) {
    const one = ([label, executor, status, seconds, attempts = 1]) =>
      `<button class="fx-node ${status === "not_started" ? "todo" : status}"${go(...to)}><span class="n">${ran(status) ? dot(DOT[status]) : ""}${icon(EXEC[executor])}<span class="l">${label}</span>${attempts > 1 ? `<span class="x">×${attempts}</span>` : ""}</span>${ran(status) ? `<span class="m"><span>${WORD[status]}</span><span>${dur(seconds)}</span></span>` : ""}</button>`;
    return `<div class="fx-vgraph">${nodes.map((n, i) => (i ? `<i class="e ${ran(n[2]) ? "" : "u"}"></i>` : "") + one(n)).join("")}</div>`;
  }

  // ---- the steps (steps-table.tsx): each attempt in the order it ran ----
  const OUTCOME = { passed: ["passed", "Passed"], running: ["running", "Running"], waiting: ["waiting", "Waiting"], failed: ["failed", "Checks failed"] };
  /** The attempts the nodes ran, in order; a node of n attempts ran n - 1 that failed first (a fix loop), and nodes
   * side by side of the same n attempts took turns (Implement, Checks, Implement again). */
  function attemptsOf([label, executor, status, seconds, attempts = 1, cost], a) {
    const last = a === attempts;
    const s = last ? status : executor === "agent" ? "passed" : "failed";
    return { label, executor, attempt: a, status: s, seconds: last ? seconds : Math.round((seconds ?? 60) * 0.8), cost: executor !== "agent" ? "—" : last ? (cost ?? "$0.40") : "$0.41" };
  }
  function stepsOf(nodes) {
    const ranNodes = nodes.filter((n) => ran(n[2]));
    const rows = [];
    for (let i = 0; i < ranNodes.length; i++) {
      const n = ranNodes[i], next = ranNodes[i + 1], times = n[4] ?? 1;
      const pair = next && times > 1 && (next[4] ?? 1) === times;
      for (let a = 1; a <= times; a++) rows.push(attemptsOf(n, a), ...(pair ? [attemptsOf(next, a)] : []));
      if (pair) i++;
    }
    return rows;
  }
  function stepsTable(nodes, { selected, ago = "today", to = ["run-step"] } = {}) {
    const rows = stepsOf(nodes);
    if (rows.length === 0) return empty("boat", "No steps yet", "", "small");
    const wait = (r) => (r.status === "waiting" ? "12m 40s" : "—");
    const outcome = (r) => `<span class="row" style="gap:6px;flex-wrap:nowrap">${dot(OUTCOME[r.status][0])}${r.status === "failed" && r.executor !== "checks" ? "Failed" : OUTCOME[r.status][1]}</span>`;
    const name = (r) => `<span class="row" style="gap:6px;font-weight:500;flex-wrap:nowrap" title="${r.executor} step">${icon(EXEC[r.executor])}${r.label}</span>`;
    const cells = (r, i) => ({ cells: [muted(i + 1), name(r), r.attempt, outcome(r), `<span class="fx-nw">${ago}</span>`, `<span class="fx-nw">${mono(dur(r.seconds))}</span>`, mono(wait(r)), mono(r.cost)], to, selected: selected === i });
    return table([["#", "num"], "Step", ["Attempt", "num"], "Outcome", "Started", ["Duration", "num"], ["Wait", "num"], ["Cost", "num"]], rows.map(cells));
  }
  /** The narrow layout's Steps: one row per attempt, its state, time and cost; a row opens the step's own page. */
  function stepsList(nodes, to = ["run-step"]) {
    const rows = stepsOf(nodes);
    if (rows.length === 0) return empty("boat", "No steps yet", "", "small");
    return list(rows.map((r) => ({ lead: icon(EXEC[r.executor]), title: r.label, facts: [dot(OUTCOME[r.status][0]), OUTCOME[r.status][1], dur(r.seconds), ...(r.cost === "—" ? [] : [r.cost]), ...(r.attempt > 1 ? [`attempt ${r.attempt}`] : [])], to })));
  }
  const switcher = (on = "Steps") => seg(["Steps", "Graph"], on);

  // ---- the Needs you card (needs-you/card.tsx, gate.tsx): what the run waits on a person for ----
  /** need: { lead, icon, reason, asked, label, placeholder, value, buttons } */
  function needsCard(need, off) {
    const why = off ? { disabled: true } : {};
    const note = need.label ? `<div class="stack" style="gap:4px"><span class="fx-label">${need.label}</span>${textarea(need.placeholder ?? "", { rows: 2, value: need.value ?? "", disabled: Boolean(off) })}</div>` : "";
    const asked = need.asked ? `<p style="max-width:72ch;white-space:pre-wrap">${need.asked}</p>` : "";
    const buttons = need.buttons.map(([label, name, variant]) => btn(label, { icon: name, variant, size: "sm", ...why })).join("");
    const chat = btn("Chat", { icon: "ai", size: "sm", ...why, to: off ? undefined : ["chat"] });
    return `<section aria-label="Needs you"><div class="fx-callout attention"><div class="stack" style="gap:8px;width:100%"><p class="row" style="gap:8px;flex-wrap:nowrap"><svg class="fx-icon lg" style="color:var(--status-waiting)" aria-hidden="true"><use href="#i-${need.icon}"/></svg><span><b>${need.lead}</b> ${need.reason}</span></p>${asked}${note}<div class="row" style="gap:8px">${buttons}${chat}</div></div></div></section>`;
  }

  return { dur, nodesOf, header, graph, vgraph, stepsOf, stepsTable, stepsList, switcher, needsCard, prList, fig };
})();
