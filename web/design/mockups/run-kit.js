// The run page's parts (web/src/components/run/), shared by the Runs area's files through one name, RUNS_KIT: the
// header, the graph's shape, the steps table and list, and the Needs you card. A run is described as `{ key, title, status,
// state, nodes, ... }`; a node as [label, executor, status, seconds, attempts, cost], status one of the graph's.
const RUNS_KIT = (() => {
  addIcons({
    minus: '<path d="M5 12h14"/>',
    locate: '<line x1="2" x2="5" y1="12" y2="12"/><line x1="19" x2="22" y1="12" y2="12"/><line x1="12" x2="12" y1="2" y2="5"/><line x1="12" x2="12" y1="19" y2="22"/><circle cx="12" cy="12" r="7"/><circle cx="12" cy="12" r="3"/>',
  });

  const { dur, DOT, WORD, EXEC, ran } = RUN_GRAPH;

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
  /** Add instruction and Stop while the run goes, Add to benchmarks behind ⋯ once it succeeded and its task is
   * done (a tracker's task, never fact's own); off, with why in their tooltip, for a viewer who may not act. */
  function actions(run, off) {
    const why = off ? { disabled: true } : {};
    const wrap = (html) => (off ? `<span title="${off}">${html}</span>` : html);
    const bench = run.key?.startsWith("#") && run.ended && run.status === "passed" ? moreBtn({ rows: [["benchmark", "Add to benchmarks"]], ...why }) : "";
    if (run.status === "passed" || run.status === "failed" || run.ended) return bench;
    return wrap(btn("Add instruction", { icon: "instruct", ...why })) + wrap(btn("Stop", { variant: "destructive", icon: "stop", ...why }));
  }
  function header(run, { off, below = "" } = {}) {
    const reason = run.reason ? callout(run.status === "paused" ? "neutral" : "attention", run.status === "paused" ? "held" : "info", run.reason) : "";
    const cost = run.cost + (run.unknown ? "<s>+?</s>" : "");
    const facts = `<span class="row" style="gap:8px">${chip(run.status, run.state, { sm: false })}${reason}</span>${fig("time", "Duration", run.time)}${fig("cost", "Total cost", cost)}${prList(run)}${run.extra ?? ""}`;
    const head = `<div class="stack">${run.above ?? `<span class="row" style="gap:12px">${taskRef(run.key)}</span>`}<h1>${run.title}</h1></div>`;
    return `<header class="fx-rhead"><div class="top">${head}<div class="row" style="gap:8px">${actions(run, off)}</div></div><div class="facts">${facts}</div>${below}</header>`;
  }

  // ---- the graph (run-graph.js): the standard workflow's alternative steps and asking a person ----
  /** `run.alts`: each alternative's [status, seconds, attempts] by label; `run.asked`: the
   * main index of the stage that asked, with the statuses of asking and of reading the answer. Untouched ones are not started, or not needed
   * once the run ended or the stage they leave from passed and the run went on. */
  function shapeOf(run) {
    const idle = run.ended ? "not_needed" : "not_started";
    const alt = (from, label, executor, more) => {
      const passed = run.nodes[from][2] === "passed" && ran(run.nodes[from + 1]?.[2] ?? "not_started");
      const [status = passed ? "not_needed" : idle, seconds = null, attempts = 1] = run.alts?.[label] ?? [];
      return { from, node: [label, executor, status, seconds, attempts], ...more };
    };
    const asked = run.asked;
    return {
      alts: [alt(2, "Address review", "agent", { back: 1 }), alt(4, "Fix CI", "agent", { back: 3 }), alt(5, "Reply to review", "agent", { back: 0 })],
      aside: { nodes: [["Needs human", "gate", asked?.[1] ?? idle, asked?.[3] ?? null, 1], ["Read the answer", "agent", asked?.[2] ?? idle, null, 1]], from: asked?.[0] },
    };
  }
  /** The run's nodes, then the alternatives and the box's stages it ran, for its steps. */
  const ranNodes = (run) => { const { alts, aside } = shapeOf(run); return [...run.nodes, ...alts.map((a) => a.node), ...aside.nodes].filter((n, i) => i < run.nodes.length || ran(n[2])); };
  const graph = (run, opts = {}) => RUN_GRAPH.graph(run.nodes, { loops: run.loops ?? [], ...shapeOf(run), ...opts });
  /** The narrow layout's Graph: the nodes one under the other. */
  function vgraph(nodes, to) {
    const one = ([label, executor, status, seconds, attempts = 1, , limit, warning]) =>
      `<button class="fx-node ${status === "not_started" ? "todo" : status}"${go(...to)}><span class="n">${ran(status) ? dot(DOT[status]) : ""}${icon(EXEC[executor])}<span class="l">${label}</span>${RUN_GRAPH.warnMark(warning)}${attempts > 1 ? `<span class="x">×${attempts}</span>` : ""}</span>${ran(status) ? `<span class="m"><span>${WORD[status]}</span><span>${dur(seconds)}</span></span>` : ""}${RUN_GRAPH.limitLine(limit)}</button>`;
    return `<div class="fx-vgraph">${nodes.map((n, i) => (i ? `<i class="e ${ran(n[2]) ? "" : "u"}"></i>` : "") + one(n)).join("")}</div>`;
  }

  // ---- the steps (steps-table.tsx): each attempt in the order it ran ----
  const OUTCOME = { passed: ["passed", "Passed"], running: ["running", "Running"], waiting: ["waiting", "Waiting"], paused: ["paused", "Paused"], failed: ["failed", "Checks failed"], not_approved: ["queued", "Not approved"], stopped: ["queued", "Stopped"] };
  /** The attempts the nodes ran, in order; a node of n attempts ran n - 1 that failed first (a fix loop), and nodes
   * side by side of the same n attempts took turns (Implement, Checks, Implement again). */
  function attemptsOf([label, executor, status, seconds, attempts = 1, cost], a) {
    const last = a === attempts;
    const s = last ? status : executor === "agent" ? "passed" : "failed";
    return { label, executor, attempt: a, status: s, seconds: last ? seconds : Math.round((seconds ?? 60) * 0.8), cost: executor !== "agent" ? (cost ?? "—") : last ? (cost ?? "$0.40") : "$0.41" };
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
    return list(rows.map((r) => ({ lead: icon(EXEC[r.executor]), title: r.label, facts: [dot(OUTCOME[r.status][0]), r.status === "failed" && r.executor !== "checks" ? "Failed" : OUTCOME[r.status][1], dur(r.seconds), ...(r.cost === "—" ? [] : [r.cost]), ...(r.attempt > 1 ? [`attempt ${r.attempt}`] : [])], to })));
  }
  const switcher = (on = "Steps") => seg(["Steps", "Graph"], on);

  // ---- the Needs you card (needs-you/card.tsx, gate.tsx): what the run waits on a person for ----
  /** need: { lead, icon, reason, asked, label, placeholder, value, buttons, chat: false to leave Chat out } */
  function needsCard(need, off) {
    const why = off ? { disabled: true } : {};
    const note = need.label ? `<div class="stack" style="gap:4px"><span class="fx-label">${need.label}</span>${textarea(need.placeholder ?? "", { rows: 2, value: need.value ?? "", disabled: Boolean(off) })}</div>` : "";
    const asked = need.asked ? `<p style="max-width:72ch;white-space:pre-wrap">${need.asked}</p>` : "";
    const buttons = need.buttons.map(([label, name, variant]) => btn(label, { icon: name, variant, size: "sm", ...why })).join("");
    const chat = need.chat === false ? "" : split("Chat", { size: "sm", ...why, to: off ? undefined : ["chat"] });
    return `<section aria-label="Needs you"><div class="fx-callout attention"><div class="stack" style="gap:8px;width:100%"><p class="row" style="gap:8px;flex-wrap:nowrap"><svg class="fx-icon lg" style="color:var(--status-waiting)" aria-hidden="true"><use href="#i-${need.icon}"/></svg><span><b>${need.lead}</b> ${need.reason}</span></p>${asked}${note}<div class="row" style="gap:8px">${buttons}${chat}</div></div></div></section>`;
  }

  return { dur, nodesOf, header, graph, ranNodes, vgraph, stepsOf, stepsTable, stepsList, switcher, needsCard, prList, fig };
})();
