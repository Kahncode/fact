// The run graph (run-graph.tsx, graph-parts.tsx, docs/spec/ui-runs.md, Run graph), shared by the run page, the step
// page and Insights through one name, RUN_GRAPH. The main path is the thick line, wrapped like text, green where the
// run went from one stage straight to the next; a jump over skipped stages is a line over the row. An alternative step
// is a chip under the stage it leaves from: an arrow into its left and one back out of its right once a run took it, a
// dashed line until then; a check that failed sends an arrow back from under it, "Failed ×N" beside it; asking a person is a chip under the stage that asked. A node is
// [label, executor, status, seconds, attempts, cost, limit, warning], status one of the graph's, `limit` what a step's
// limit did to the stage ("reached the 60 min limit, resumed (2 of 4)"), which makes that node taller, `warning` what
// the checkpoint after it warned of, a mark with the text in its title.
const RUN_GRAPH = (() => {
  /** formatDuration (lib/format.ts): 45s, 6m 02s, 1h 10m. */
  const dur = (s) => {
    if (s === null || s === undefined) return "—";
    const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), x = Math.floor(s % 60);
    if (h) return `${h}h ${String(m).padStart(2, "0")}m`;
    return m ? `${m}m ${String(x).padStart(2, "0")}s` : `${x}s`;
  };
  const DOT = { not_started: "queued", running: "running", passed: "passed", failed: "failed", skipped: "queued", not_needed: "queued", waiting: "waiting", not_approved: "queued", stopped: "queued", paused: "paused" };
  const WORD = { not_started: "Not started", running: "Running", passed: "Passed", failed: "Failed", skipped: "Skipped", not_needed: "Not needed", waiting: "Waiting for you", not_approved: "Not approved", stopped: "Stopped", paused: "Paused" };
  const EXEC = { agent: "agent", checks: "checks", gate: "gate", github: "pr", script: "script" };
  const ran = (status) => status !== "not_started" && status !== "skipped" && status !== "not_needed";
  const passedBy = (status) => status === "skipped" || status === "not_needed";

  // what each step does (the stage's `description`): its tooltip on the graph, and the top of its panel
  const ABOUT = {
    Plan: "Turns the task into the steps to build it.",
    Implement: "Writes the change the task asks for, and fixes what the checks after it find.",
    Checks: "Runs the repository's lint and test commands on the change.",
    Verify: "Starts the app and checks that the change works.",
    Review: "Reviews the change against the task's acceptance criteria.",
    "Open PR": "Pushes the change and opens the PR, or updates the one already open.",
    "Wait for CI": "Waits for the PR's CI to finish on GitHub.",
    "Fix CI": "Fixes the change when CI fails.",
    "Classify (Jev)": "Asks Jev, a decision model, whether the change needs a person's review, to compare its answer with the LLM's. It decides nothing.",
    "Wait for review": "Waits for a person to review the PR on GitHub, when the change needs one.",
    Merge: "Merges the PR on GitHub once CI is green and any review it needs is approved.",
  };
  const about = (label) => (ABOUT[label] ? `<p class="cap" style="font-size:14px;line-height:20px;margin:0">${ABOUT[label]}</p>` : "");

  const W = 192, H = 64, LIMIT = 20; // run-graph.tsx's SIZE and LIMIT_LINES
  const GX = 44, GY = 38, PAD = 44, TOP = 48; // between columns, between rows, around the graph
  const LANE = 24, STEP = 12; // the first arrow under a row, and each next one
  const round = (v) => Math.round(v * 10) / 10;
  /** An orthogonal line through `points`, its corners rounded, and its arrow head at the end. */
  function line(points) {
    const toward = (a, b, most) => { const l = Math.hypot(b[0] - a[0], b[1] - a[1]) || 1, m = Math.min(most, l / 2); return [round(a[0] + ((b[0] - a[0]) / l) * m), round(a[1] + ((b[1] - a[1]) / l) * m)]; };
    return points.map((p, i) => {
      if (i === 0) return `M${p}`;
      if (i === points.length - 1) return `L${p}`;
      return `L${toward(p, points[i - 1], 8)} Q${p} ${toward(p, points[i + 1], 8)}`;
    }).join(" ");
  }
  function head(points, color) {
    const [x, y] = points.at(-1), [px, py] = points.at(-2);
    const d = px < x ? "l-8 -4.5 v9 z" : px > x ? "l8 -4.5 v9 z" : py > y ? "l-4.5 8 h9 z" : "l-4.5 -8 h9 z";
    return `<path d="M${x} ${y} ${d}" style="fill:${color};stroke:none"/>`;
  }
  const colorOf = (taken) => `var(${taken ? "--graph-taken" : "--graph-untaken"})`;
  const mainEdge = (points, taken) => `<path d="${line(points)}" style="stroke:${colorOf(taken)};stroke-width:2"/>${head(points, colorOf(taken))}`;
  const backEdge = (points, taken = true) => `<g class="back${taken ? " taken" : ""}"><path d="${line(points)}" style="stroke:${colorOf(taken)};stroke-width:2"/>${head(points, colorOf(taken))}</g>`;
  /** Into a chip: an arrow once taken, else a dashed line with no head. */
  const stemEdge = (points, taken, green) => `<path d="${line(points)}" style="stroke:${colorOf(green)};stroke-width:2${taken ? "" : ";stroke-dasharray:4 4"}"/>${taken ? head(points, colorOf(green)) : ""}`;

  const limitLine = (limit) => (limit ? `<span class="lim" title="${limit}">${limit}</span>` : "");

  const warnMark = (warning) => (warning ? `<span title="${warning}" style="display:inline-flex;margin-left:auto;color:var(--status-waiting)"><svg class="fx-icon" style="color:inherit" aria-hidden="true"><use href="#i-error"/></svg></span>` : "");

  function nodeHtml([label, executor, status, seconds, attempts = 1, , limit, warning], at, { selected, to, lines } = {}) {
    const cls = { not_started: "todo", skipped: "skipped", not_needed: "skipped" }[status] ?? status;
    const times = attempts > 1 ? ` <b>×${attempts}</b>` : "";
    const word = (s) => `<span class="m"><span>${WORD[s]}${times}</span><span>${ran(s) && seconds !== null ? dur(seconds) : ""}</span></span>`;
    const meta = lines ? lines.map((l) => `<span class="m"><span>${l}</span></span>`).join("") : ran(status) || passedBy(status) ? word(status) + limitLine(limit) : "";
    const link = to && ran(status) ? go(...to) : "";
    const lead = ran(status) || passedBy(status) ? dot(DOT[status]) : "";
    return `<button class="fx-node ${lines ? "stat" : cls} ${selected ? "selected" : ""}" style="left:${at.x}px;top:${at.y}px;width:${W}px;height:${H + (limit ? LIMIT : 0)}px"${link} aria-pressed="${Boolean(selected)}"><span class="n">${lines ? "" : lead}${icon(EXEC[executor])}<span class="l">${label}</span>${warnMark(warning)}</span>${meta}</button>`;
  }

  /** An alternative step: its name, how often it ran (or its share, on Insights), and where it goes back to. */
  function chipHtml({ node, back, count }, at, to) {
    const [label, , status, , attempts = 1] = node;
    const on = Boolean(count) || ran(status);
    const cls = count ? "stat" : on ? status : "skipped";
    const link = to && on ? go(...to) : "";
    return `<button class="fx-gchip ${cls}" style="left:${at.x}px;top:${at.y}px;width:${W - 20}px;height:${back ? 44 : 28}px"${link}><span class="n"><span class="l">${label}</span>${on ? `<b>${count ?? `×${attempts}`}</b>` : ""}</span>${back ? `<span class="b">↺ back to ${back}</span>` : ""}</button>`;
  }

  /**
   * `loops`: [from, to, taken, share] by main index; `alts`: { from, node, back (a main index), taken, share };
   * `aside`: { nodes, from, share } (`from`: the stage that asked, none without one); `lines(i)`: a node's numbers
   * instead of its status (Insights), where a chip's arrow back shows on hover alone; `pointed`: the node hovered or focused,
   * its links thicker, the rest faded, its tooltip open (after a second).
   */
  function graph(nodes, { cols = 4, loops = [], alts = [], aside, selected, to, lines, pointed } = {}) {
    const rowOf = (i) => Math.floor(i / cols), rows = rowOf(nodes.length - 1) + 1;
    const span = (from, target) => (rowOf(from) === rowOf(target) ? from - target - 1 : 0);
    const failed = loops.filter(([, , taken, label]) => taken || label);
    const asked = aside?.from === undefined ? [] : aside.nodes.filter((n) => lines || ran(n[2])).map((node) => ({ from: aside.from, node, count: aside.share }));
    const chips = [...alts.map((a) => ({ ...a, count: a.share, back: a.back === a.from ? undefined : nodes[a.back]?.[0], target: a.back })), ...asked];
    const at = [], placed = [], bottoms = [];
    let y = TOP;
    for (let row = 0; row < rows; row++) {
      const inRow = nodes.map((_, i) => i).filter((i) => rowOf(i) === row);
      const tall = H + Math.max(0, ...inRow.map((i) => (nodes[i][6] ? LIMIT : 0)));
      let deep = y + tall;
      for (const i of inRow) {
        at[i] = { x: PAD + (i % cols) * (W + GX), y };
        const lanes = loops.filter(([from, target]) => rowOf(from) === row && i <= from && (rowOf(target) !== row || i >= target)).map(([from, target]) => LANE + span(from, target) * STEP + 8);
        let cy = y + tall + Math.max(10, ...lanes);
        deep = Math.max(deep, y + tall + Math.max(0, ...lanes));
        for (const chip of chips.filter((c) => c.from === i)) {
          placed.push({ ...chip, x: at[i].x + 20, y: cy });
          cy += (chip.back ? 44 : 28) + 6;
          deep = Math.max(deep, cy);
        }
      }
      bottoms[row] = deep;
      y = deep + GY;
    }
    // the stage the run went to next: the one after, else the first it did not skip, by a line of its own over the row
    const nextOf = (i) => (!lines && ran(nodes[i][2]) ? nodes.findIndex((n, j) => j > i && ran(n[2])) : -1);
    const taken = (i) => nextOf(i) === i + 1;
    // pointed at: what is not a link of it fades, a chip not taken too, and its links thicken
    const near = new Set([pointed]);
    const link = (html, ...ends) => {
      if (pointed === undefined) return html;
      if (!ends.includes(pointed)) return `<g style="opacity:.3">${html}</g>`;
      ends.forEach((end) => near.add(end));
      return html.replaceAll("stroke-width:2", "stroke-width:3.2");
    };
    const fade = (html, end) => (pointed === undefined || near.has(end) ? html : `<div style="opacity:.3">${html}</div>`);
    const svg = nodes.slice(1).map((_, i) => {
      const a = at[i], b = at[i + 1], my = a.y + H / 2, by = b.y + H / 2;
      if (rowOf(i) === rowOf(i + 1)) return link(mainEdge([[a.x + W, my], [b.x - 1, by]], taken(i)), i, i + 1);
      const gutter = bottoms[rowOf(i)] + 12;
      return link(mainEdge([[a.x + W, my], [a.x + W + 22, my], [a.x + W + 22, gutter], [b.x - 22, gutter], [b.x - 22, by], [b.x - 1, by]], taken(i)), i, i + 1);
    });
    nodes.forEach((_, i) => {
      const j = nextOf(i);
      if (j <= i + 1) return;
      const f = at[i], t = at[j], x = f.x + W * 0.65, over = f.y - 16, side = t.x - (j % cols ? 20 : 30);
      const rest = rowOf(i) === rowOf(j) ? [[t.x + W / 2, over], [t.x + W / 2, t.y - 1]] : [[side, over], [side, t.y + H * 0.8], [t.x - 1, t.y + H * 0.8]];
      svg.push(link(mainEdge([[x, f.y], [x, over], ...rest], true), i, j));
    });
    /** Back to a stage: over the row onto its top, or by the gap at its left from another row. */
    const backTo = (start, from, target, taken = true, gap = at[from].x - 14) => {
      const f = at[from], t = at[target], over = f.y - 10;
      const rest = rowOf(from) === rowOf(target) ? [[t.x + W / 2, over], [t.x + W / 2, t.y - 1]] : [[t.x - (target % cols ? 20 : 30), over], [t.x - (target % cols ? 20 : 30), t.y + H * 0.8], [t.x - 1, t.y + H * 0.8]];
      return backEdge([...start, [gap, start.at(-1)[1]], [gap, over], ...rest], taken);
    };
    const labels = failed.map(([from, target, , label]) => {
      const f = at[from], t = at[target], x = f.x + W / 2, bottom = f.y + H + (nodes[from][6] ? LIMIT : 0), low = bottom + LANE + span(from, target) * STEP;
      const end = t.x + W / 2 - 14 - span(from, target) * 10;
      svg.push(link(rowOf(from) === rowOf(target) ? backEdge([[x, bottom], [x, low], [end, low], [end, t.y + H + 1]], !lines) : backTo([[x, bottom], [x, low]], from, target, !lines), from, target));
      const dim = pointed === undefined || pointed === from || pointed === target ? "" : "opacity:.3;";
      return `<span class="fx-gfail" style="${dim}left:${x + 8}px;top:${bottom + 5}px">Failed ${label ?? `×${Math.max(1, (nodes[from][4] ?? 1) - 1)}`}</span>`;
    });
    const outs = {}; // how many chips of a stage were left by the gap at its right
    const chipHtmls = placed.map((chip, n) => {
      const on = Boolean(chip.count) || ran(chip.node[2]), low = chip.y + (chip.back ? 22 : 14);
      const host = at[chip.from], right = host.x + W, id = `chip${n}`;
      const stem = stemEdge([[host.x + 6, host.y + H], [host.x + 6, low], [chip.x - 1, low]], on, on && !lines);
      // an untaken one goes first: a taken one is drawn over the way down they share
      svg[on ? "push" : "unshift"](on ? link(stem, chip.from, id) : link(stem, id));
      if (on && chip.target !== undefined) {
        const gap = right + 12 + 6 * (outs[chip.from] = (outs[chip.from] ?? -1) + 1);
        const back = chip.back ? backTo([[right, low]], chip.from, chip.target, true, gap) : backEdge([[right, low], [gap, low], [gap, host.y + H * 0.8], [right + 1, host.y + H * 0.8]]);
        svg.push(link(back, id, chip.target));
      }
      return fade(chipHtml(chip, chip, to), id);
    });
    const ctl = `<div class="fx-gctl"><button aria-label="Zoom in">${icon("add")}</button><button aria-label="Zoom out">${icon("minus")}</button>${lines ? "" : `<button aria-label="Follow the run" aria-pressed="true">${icon("locate")}</button>`}</div>`;
    const tip = pointed === undefined ? "" : `<span class="mk-float" style="left:${at[pointed].x + W / 2}px;top:${at[pointed].y - 6}px;width:288px;transform:translate(-50%,-100%);text-align:center"><span class="fx-tip" role="tooltip" style="text-align:left">${ABOUT[nodes[pointed][0]]}</span></span>`;
    const body = nodes.map((n, i) => fade(nodeHtml(n, at[i], { selected: i === selected, to, lines: lines?.(i) }), i)).join("");
    return `<div class="fx-rgraph${lines ? " stats" : ""}" style="--h:${bottoms.at(-1) + PAD}px" role="group" aria-label="${lines ? "Workflow graph" : "Run graph"}"><svg class="edges" aria-hidden="true">${svg.join("")}</svg>${body}${labels.join("")}${chipHtmls.join("")}${ctl}${tip}</div>`;
  }
  return { dur, DOT, WORD, EXEC, ran, graph, about, limitLine, warnMark };
})();
