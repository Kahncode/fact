// Improve: a benchmark task's page (web/src/components/improve/benchmark-task.tsx): its cost and machine time per run
// over its points (`PointsChart`), marked where what ran changed, then its points, or a comparison's.
(() => {
  const C = INSIGHT_CHARTS;
  const I = IMPROVE;
  const TITLE = "Retry flaky checks once";
  // made, config, fact, ran on, cost [low, median, high], time minutes [low, median, high], code_quality, tests_pass
  const POINTS = [
    ["Nov 30", "1c7e40b", "0.27.4", "claude-code 2.3.8 · opus", [2.5, 2.9, 3.4], [19, 22, 26], "0.71", "1.00"],
    ["Dec 3", "9a03f2e", "0.27.4", "claude-code 2.3.8 · opus", [2.4, 2.8, 3.1], [18, 21, 25], "0.74", "1.00"],
    ["Dec 8", "9a03f2e", "0.28.0", "claude-code 2.3.8 · opus", [2.5, 2.7, 3.0], [18, 20, 23], "0.74", "1.00"],
    ["Dec 13", "9a03f2e", "0.28.0", "claude-code 2.4.0 · opus", [2.3, 2.6, 2.9], [17, 20, 22], "0.76", "1.00"],
    ["Dec 17", "4f2a9c1", "0.28.0", "claude-code 2.4.0 · opus", [2.4, 2.62, 2.8], [18, 20, 21], "0.78", "1.00"],
    ["Dec 21", "4f2a9c1", "0.28.3", "claude-code 2.4.0 · sonnet", [2.1, 2.31, 2.6], [16, 19, 20], "0.79", "0.67"],
  ];
  const MARKS = [{ index: 1, label: "config 9a03f2e" }, { index: 2, label: "fact 0.28.0" }, { index: 3, label: "claude-code 2.4.0" }, { index: 4, label: "config 4f2a9c1" }, { index: 5, label: "sonnet" }];
  const STATES = ["Timeline", "A point hovered", "Comparison points", "Task text open", "Too few points", "No points yet", "Loading", "Error", "Public visitor"];

  /** One measure's chart in its card: the median of each point over its lowest to highest run. */
  function chart(title, k, fmt, points, { hover, width }) {
    const cols = points.map((p) => ({ low: p[k][0], median: p[k][1], high: p[k][2] }));
    const marks = MARKS.filter((m) => m.index < points.length);
    const last = cols.at(-1).median;
    const svg = C.narrow(() => C.spread(cols, { labels: points.map((p) => p[0]), marks, fmt, height: 130 }), width);
    const lg = C.legend([{ label: `Median ${k === 4 ? C.usd(last) : `${Math.round(last)}m`}`, color: "var(--sage-ink)", mark: "ln" }, { label: "Lowest to highest run", color: "var(--sage)", mark: "ar" }, ...(marks.length ? [{ label: "A change: config, fact, harness, model", color: "var(--muted-foreground)", mark: "ds" }] : [])]);
    const p = hover !== undefined ? points[hover] : null;
    const tip = p ? C.tip(`config ${p[1]} · fact ${p[2]}`, [["var(--sage-ink)", "Median", k === 4 ? C.usd(p[k][1]) : `${p[k][1]}m`], ["var(--sage)", "Lowest to highest", k === 4 ? `${C.usd(p[k][0])} – ${C.usd(p[k][2])}` : `${p[k][0]}m – ${p[k][2]}m`], ["", "Runs", "3"]], { index: hover, count: points.length }) : "";
    return card(`<section class="fx-chart">${C.head(title, muted("median of each point"), 5)}${lg}<div class="fx-plot-area">${svg}${tip}</div></section>`);
  }

  function pointsTable(points, compared, phone) {
    const rows = [...points].reverse();
    const runs = `<span class="row" style="gap:8px">${[1, 2, 3].map((n) => `<a class="fx-link-mono" href="#"${go("run")} style="font-size:12px">#${n}</a>`).join("")}</span>`;
    if (phone) return list(rows.map((p, i) => ({ title: compared ? `${compared[i]} · config ${p[1]}` : `config ${p[1]} · fact ${p[2]}`, facts: [`3/3 runs`, mono(C.usd(p[4][1])), mono(`${p[5][1]}m`), `code_quality ${p[6]}`, p[0]] })));
    const hint = (h) => `<span class="hint">${h}</span>`;
    const cols = [...(compared ? ["Variant"] : []), "Config", "fact", [hint("Runs"), "num"], ["Succeeded", "num"], ["Cost", "num"], ["Machine time", "num"], [mono("code_quality"), "num"], [mono("tests_pass"), "num"], hint("Ran on"), "Run pages", "Made"];
    return table(cols, rows.map((p, i) => [...(compared ? [tag(compared[i])] : []), mono(p[1]), mono(p[2]), mono("3/3"), mono(p[7] === "1.00" ? "3" : "2"), mono(C.usd(p[4][1])), mono(`${p[5][1]}m`), mono(p[6]), mono(p[7]), `<span class="cap" style="white-space:nowrap">${p[3]}</span>`, runs, muted(p[0])]));
  }

  const subtitle = `Copied from ${mono("gh:acme/atlas#214")} · base ${mono("3e91b0a")} · 3 runs per point`;
  const TEXT = card(`<div class="fx-prose stack" style="gap:8px"><p style="margin:0">A check that fails once and passes on a second try is flaky, not broken. Retry each failed check once before the run counts it as failed.</p><p style="margin:0">Keep the first failure's log beside the retry's, so a person can see both.</p></div>`);

  /** The page's body in a state, at a width. */
  function body(state, phone) {
    if (state === "Loading") return loading("Loading its points…");
    if (state === "Error") return errorBox("Could not load its points.");
    if (state === "No points yet") return empty("clock", "No points yet", "It takes a few laps.", phone ? "section" : "page");
    const points = state === "Too few points" ? POINTS.slice(-1) : POINTS;
    const hover = state === "A point hovered" ? 3 : undefined;
    const width = phone ? 360 : 420;
    const charts = [chart("Cost per run", 4, (t) => `$${t}`, points, { hover, width }), chart("Machine time per run", 5, (t) => `${t}m`, points, { width })];
    const compared = state === "Comparison points" ? ["default", "tool", "default", "tool"] : null;
    const shown = compared ? POINTS.slice(-2).flatMap((p) => [p, p]) : points;
    const switcher = points.length > 1 ? seg(["Default", "verify_tool: variants"], compared ? "verify_tool: variants" : "Default") : "";
    const head = `<div class="fx-section-h" style="align-items:center"><h4>Points <b>${shown.length}</b></h4>${switcher}</div>`;
    const foot = `<p class="cap">${TITLE} keeps one timeline: a new point whenever the config, fact or what ran behind the harness changes.</p>`;
    return `${state === "Task text open" ? TEXT : ""}${phone ? charts.join("") : `<div class="fx-two">${charts.join("")}</div>`}<section class="stack">${head}${pointsTable(shown, compared, phone)}</section>${foot}`;
  }

  const actions = (who, state) => btn("Task text", { aria: state === "Task text open" ? "Task text, open" : undefined }) + I.act("Run", who, { icon: "start" });
  const who = (state) => (state === "Public visitor" ? "public" : "admin");

  screen({
    id: "improve-benchmark",
    area: "Improve",
    name: "Improve: a benchmark task",
    tab: "Improve",
    note: "One benchmark task's timeline: the median cost and machine time of each point, its spread, and where the config, fact, the harness or the model changed.",
    states: STATES,
    desktop: (state) =>
      I.desktop({ view: "Benchmarks", sub: TITLE, subTo: ["improve-benchmark"], title: TITLE, subtitle, actions: state === "Loading" ? "" : actions(who(state), state), body: body(state, false), who: who(state) }),
    phone: (state) => I.phone({ view: "Benchmarks", title: TITLE, actions: actions(who(state), state), body: `<p class="cap">${subtitle}</p>${body(state, true)}`, who: who(state), detail: true }),
    narrow: () => ({ back: true, title: TITLE, line: "Benchmarks" }),
  });
})();
