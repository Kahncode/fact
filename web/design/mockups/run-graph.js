// The run graph (run-graph.tsx, graph-parts.tsx, docs/spec/ui-runs.md, Run graph), shared by the run page, the step
// page and Insights through one name, RUN_GRAPH. The main path is the rows, wrapped like text; each alternative path
// hangs under the stage it leaves from, with its edge back where it returns (or a note where it goes far); failure
// loops arc above the row; asking a person sits in its own box, "From any agent step", with no edge into it until a
// run asks. A node is [label, executor, status, seconds, attempts, cost, limit, warning], status one of the graph's,
// `limit` what a step's limit did to the stage ("reached its 60 min limit, resumed (2 of 4)"), which makes that node
// taller and moves no other, `warning` what the checkpoint after it warned of, a mark with the text in its title.
const RUN_GRAPH = (() => {
  /** formatDuration (lib/format.ts): 45s, 6m 02s, 1h 10m. */
  const dur = (s) => {
    if (s === null || s === undefined) return "—";
    const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), x = Math.floor(s % 60);
    if (h) return `${h}h ${String(m).padStart(2, "0")}m`;
    return m ? `${m}m ${String(x).padStart(2, "0")}s` : `${x}s`;
  };
  const DOT = { not_started: "queued", running: "running", passed: "passed", failed: "failed", skipped: "queued", not_needed: "queued", waiting: "waiting" };
  const WORD = { not_started: "Not started", running: "Running", passed: "Passed", failed: "Failed", skipped: "Skipped", not_needed: "Not needed", waiting: "Waiting for you" };
  const EXEC = { agent: "agent", checks: "checks", gate: "gate", github: "pr", script: "script" };
  const ran = (status) => status !== "not_started" && status !== "skipped" && status !== "not_needed";
  const passedBy = (status) => status === "skipped" || status === "not_needed";

  const W = 176, H = 64, LIMIT = 20; // run-graph.tsx's SIZE and LIMIT_LINES
  const GX = 40, GY = 56, PAD = 44, TOP = 48, DROP = 36; // DROP: a stage to its alternative under it
  const arrow = {
    right: (x, y) => `M${x} ${y} l-8 -4.5 v9 z`,
    down: (x, y) => `M${x} ${y} l-4.5 -8 h9 z`,
    up: (x, y) => `M${x} ${y} l-4.5 8 h9 z`,
  };
  const stroke = (taken) => (taken ? "stroke:var(--graph-taken);stroke-width:2.4" : "stroke:var(--graph-untaken);stroke-width:1.25;stroke-dasharray:5 4");
  const fill = (taken) => `fill:var(${taken ? "--graph-taken" : "--graph-untaken"});stroke:none`;
  const edgeSvg = ([line, head], taken) => `<path d="${line}" style="${stroke(taken)}"/><path d="${head}" style="${fill(taken)}"/>`;
  const share = (x, y, text) => (text ? `<text class="share" x="${x}" y="${y}">${text}</text>` : "");

  /** The next stage on the main path: along the row, or through the gutter under the row (and its alternatives). */
  function chainPath(a, b, lane) {
    const y1 = a.y + H / 2, y2 = b.y + H / 2;
    if (a.y === b.y) return [`M${a.x + W} ${y1} H${b.x - 2}`, arrow.right(b.x, y2)];
    const gutter = a.y + H + lane + GY / 2;
    return [`M${a.x + W} ${y1} q12 0 12 12 V${gutter - 12} q0 12 -12 12 H${b.x - 26} q-12 0 -12 12 V${y2 - 12} q0 12 12 12 H${b.x - 2}`, arrow.right(b.x, y2)];
  }
  /** A failure loop back along the row: an arc above it. */
  function loopPath(from, to, level = 0) {
    const sx = from.x + W * 0.65, ex = to.x + W * 0.35, rise = 34 + level * 14;
    return [`M${sx} ${from.y} C${sx} ${from.y - rise} ${ex} ${to.y - rise} ${ex} ${to.y - 2}`, arrow.down(ex, to.y)];
  }

  const limitLine = (limit) => (limit ? `<span class="lim" title="${limit}">${limit}</span>` : "");

  const warnMark = (warning) => (warning ? `<span title="${warning}" style="display:inline-flex;margin-left:auto;color:var(--status-waiting)"><svg class="fx-icon" style="color:inherit" aria-hidden="true"><use href="#i-error"/></svg></span>` : "");

  function nodeHtml([label, executor, status, seconds, attempts = 1, , limit, warning], at, { selected, to, lines } = {}) {
    const cls = { not_started: "todo", skipped: "skipped", not_needed: "skipped" }[status] ?? status;
    const badge = attempts > 1 ? `<span class="x" aria-hidden="true">×${attempts}</span>` : "";
    const word = (s) => `<span class="m"><span>${WORD[s]}</span><span>${ran(s) && seconds !== null ? dur(seconds) : ""}</span></span>`;
    const meta = lines ? lines.map((l) => `<span class="m"><span>${l}</span></span>`).join("") : ran(status) || passedBy(status) ? word(status) + limitLine(limit) : "";
    const link = to && ran(status) ? go(...to) : "";
    const lead = ran(status) || passedBy(status) ? dot(DOT[status]) : "";
    return `<button class="fx-node ${lines ? "stat" : cls} ${selected ? "selected" : ""}" style="left:${at.x}px;top:${at.y}px;width:${W}px;height:${H + (limit ? LIMIT : 0)}px"${link} aria-pressed="${Boolean(selected)}"><span class="n">${lines ? "" : lead}${icon(EXEC[executor])}<span class="l">${label}</span>${warnMark(warning)}${badge}</span>${meta}</button>`;
  }

  /**
   * `loops`: [from, to, taken, share] by main index; `alts`: { from, node, back, note, taken: [in, out], share };
   * `aside`: { nodes, from, taken } (`from`: the stage that asked); `lines(i)`: a node's numbers instead of its status
   * (Insights); `shares`: the main path's edge labels by the index of the stage they leave.
   */
  function graph(nodes, { cols = 4, loops = [], alts = [], aside, selected, to, lines, shares = {} } = {}) {
    const lane = alts.length > 0 ? DROP + H : 0;
    const pitch = H + lane + GY;
    const place = (i) => ({ x: PAD + (i % cols) * (W + GX), y: TOP + Math.floor(i / cols) * pitch });
    const at = nodes.map((_, i) => place(i));
    const taken = (i) => !lines && ran(nodes[i][2]) && ran(nodes[i + 1]?.[2]);
    const svg = [];
    nodes.slice(1).forEach((_, i) => {
      svg.push(edgeSvg(chainPath(at[i], at[i + 1], lane), taken(i)));
      const wrapped = at[i].y !== at[i + 1].y;
      svg.push(wrapped ? share(at[i + 1].x - 22, at[i + 1].y + H / 2 - 8, shares[i]) : share(at[i].x + W + GX / 2, at[i].y + H / 2 - 7, shares[i]));
    });
    loops.forEach(([from, target, done, label], level) => {
      svg.push(edgeSvg(loopPath(at[from], at[target], level), done));
      svg.push(share((at[from].x + at[target].x + W) / 2, at[from].y - 30 - level * 14, label));
    });
    const altHtml = alts.map((alt) => {
      const base = at[alt.from], pos = { x: base.x, y: base.y + H + DROP };
      const self = alt.back === alt.from, inX = base.x + W * (self ? 0.3 : 0.5);
      svg.push(edgeSvg([`M${inX} ${base.y + H} V${pos.y - 2}`, arrow.down(inX, pos.y)], alt.taken?.[0]));
      svg.push(share(inX + 6, base.y + H + DROP / 2 + 4, alt.share));
      if (self) svg.push(edgeSvg([`M${base.x + W * 0.7} ${pos.y} V${base.y + H + 2}`, arrow.up(base.x + W * 0.7, base.y + H)], alt.taken?.[1]));
      else if (alt.back !== undefined) {
        const t = at[alt.back], ex = t.x + W * 0.5, sy = pos.y + H / 2;
        // to an earlier row: up the left margin, along that row's gutter and up into the stage, as loops do
        const mx = PAD - 22, gy = t.y + H + lane + GY / 2 - 12;
        const line = t.y < base.y ? `M${pos.x} ${sy} H${mx + 10} q-10 0 -10 -10 V${gy + 10} q0 -10 10 -10 H${ex - 10} q10 0 10 -10 V${t.y + H + 2}` : `M${pos.x} ${sy} C${ex} ${sy} ${ex} ${sy} ${ex} ${t.y + H + 2}`;
        svg.push(edgeSvg([line, arrow.up(ex, t.y + H)], alt.taken?.[1]));
      }
      const note = alt.note ? `<span class="fx-gnote" style="left:${pos.x + W + 8}px;top:${pos.y + H / 2 - 8}px">${alt.note}</span>` : "";
      return nodeHtml(alt.node, pos, { to, lines: lines && alt.lines }) + note;
    });
    let asideHtml = "";
    if (aside) {
      const slot = nodes.length % cols === 0 ? { x: PAD + cols * (W + GX), y: TOP } : place(nodes.length);
      const box = { x: slot.x - 12, y: slot.y - 30 };
      const inner = aside.nodes.map((n, i) => nodeHtml(n, { x: slot.x, y: slot.y + i * (H + 24) }, { to, lines: lines && aside.lines?.[i] })).join("");
      svg.push(edgeSvg([`M${slot.x + W / 2} ${slot.y + H} V${slot.y + H + 22}`, arrow.down(slot.x + W / 2, slot.y + H + 24)], aside.taken));
      if (aside.from !== undefined && aside.taken) {
        // down from the stage that asked to its row's gutter, along it, and into the box from the left
        const s = at[aside.from], sx = s.x + W * 0.85, gy = s.y + H + lane + GY / 2 - 10, ty = slot.y + H / 2, lx = slot.x - 22;
        svg.push(edgeSvg([`M${sx} ${s.y + H} V${gy - 10} q0 10 10 10 H${lx - 10} q10 0 10 10 V${ty - 10} q0 10 10 10 H${slot.x - 2}`, arrow.right(slot.x, ty)], true));
      }
      const label = aside.share ? `From any agent step · ${aside.share}` : "From any agent step";
      asideHtml = `<div class="fx-gaside" style="left:${box.x}px;top:${box.y}px;width:${W + 24}px;height:${2 * H + 24 + 42}px"><span>${label}</span></div>${inner}`;
    }
    const rows = Math.ceil(nodes.length / cols);
    const height = TOP + rows * pitch - GY + PAD + (aside && nodes.length % cols === 0 && rows < 2 ? H + 24 : 0);
    const ctl = `<div class="fx-gctl"><button aria-label="Zoom in">${icon("add")}</button><button aria-label="Zoom out">${icon("minus")}</button>${lines ? "" : `<button aria-label="Follow the run" aria-pressed="true">${icon("locate")}</button>`}</div>`;
    const body = nodes.map((n, i) => nodeHtml(n, at[i], { selected: i === selected, to, lines: lines?.(i) })).join("");
    return `<div class="fx-rgraph" style="--h:${height}px" role="group" aria-label="${lines ? "Workflow graph" : "Run graph"}"><svg class="edges" aria-hidden="true">${svg.join("")}</svg>${body}${altHtml.join("")}${asideHtml}${ctl}</div>`;
  }
  return { dur, DOT, WORD, EXEC, ran, graph, limitLine, warnMark };
})();
