// Home's Insights: the projects compared over 7, 30 or 90 days (docs/spec/ui-insights.md, Insights across projects).
// Every chart is split by project, in the project's own colour; a project's own Insights splits by outcome.
(() => {
  const C = INSIGHT_CHARTS;
  const RANGE = { "7 days": 7, "30 days": 30, "90 days": 90 };
  /** The projects, the highest cost of the last 90 days first: the first six have a colour. */
  const FEW = [
    { name: "atlas", size: 5, price: 3.1, auto: 64, human: 31 },
    { name: "ledger", size: 2.4, price: 4.2, auto: 48, human: 44 },
    { name: "harbor", size: 1.2, price: 2.3, auto: 71, human: 22 },
  ];
  const MANY = [...FEW, ["compass", 1.9, 1.3, 80, 15], ["beacon", 1.1, 2.1, 55, 38], ["orchard", 0.9, 2.2, 62, 30], ["quarry", 0.8, 1.9, 50, 41], ["lantern", 0.7, 1.4, 77, 18], ["meadow", 0.6, 0.9, 83, 12]].map((p) => (Array.isArray(p) ? { name: p[0], size: p[1], price: p[2], auto: p[3], human: p[4] } : p));
  const OTHER = "var(--muted-foreground)";
  const colorOf = (i) => (i < 6 ? `var(--chart-project-${i + 1})` : OTHER);

  /** Each project's numbers per day over `n` days. */
  const world = (projects, n) =>
    projects.map((p, i) => {
      const runs = C.series(n, i * 2 + 1, p.size, p.size * 0.5);
      const merged = runs.map((r, d) => Math.max(0, r - ((d + i) % 3 === 0 ? 1 : 0)));
      const cost = runs.map((r, d) => r * p.price * (0.8 + ((d * 7 + i * 3) % 5) / 10));
      const waiting = C.series(n, i + 2, p.size * 0.6, p.size * 0.4);
      const opened = C.series(n, i + 4, p.size * 0.5, p.size * 0.4);
      return { ...p, color: colorOf(i), runs, merged, cost, waiting, opened, done: C.sum(merged) };
    });
  const whole = (v) => String(Math.round(v));
  const money = (v) => (v >= 1000 ? `$${(v / 1000).toFixed(1)}K` : C.usd(v));

  /** A chart's series: one per coloured project, the others added up, last. */
  function buckets(rows, key) {
    const named = rows.filter((r) => r.color !== OTHER).map((r) => ({ label: r.name, color: r.color, values: r[key] }));
    const rest = rows.filter((r) => r.color === OTHER);
    if (!rest.length) return named;
    return [...named, { label: `${rest.length} other projects`, color: OTHER, values: rest[0][key].map((_, d) => C.sum(rest.map((r) => r[key][d]))) }];
  }

  function charts(rows, labels, phone, focused) {
    const day = { labels };
    const last = labels.length - 2;
    const focus = focused ? { index: last, bucket: rows[1].name } : undefined;
    const draw = () => [
      C.dayBars({ ...day, title: "Cost per day", unit: "", one: "", fmt: money, axis: (v) => `$${v}`, buckets: buckets(rows, "cost") }, { focus }),
      C.dayBars({ ...day, title: "Runs per day", unit: "runs", one: "run", buckets: buckets(rows, "runs") }),
      C.dayBars({ ...day, title: "Change sets merged per day", unit: "change sets", one: "change set", buckets: buckets(rows, "merged") }),
      C.dayBars({ ...day, title: "Waiting for you at each day's end", unit: "human actions", one: "human action", total: (values) => String(values.at(-1)), buckets: buckets(rows, "waiting") }, { linked: false }),
    ];
    const [cost, runs, merged, waiting] = C.narrow(draw, phone ? 360 : 560);
    return phone ? cost + runs + merged + waiting : `<div class="fx-two">${cost}${runs}</div><div class="fx-two">${merged}${waiting}</div>`;
  }

  const totals = (rows) => {
    const of = (key) => C.sum(rows.flatMap((r) => r[key]));
    return { cost: of("cost"), runs: of("runs"), merged: of("merged"), done: C.sum(rows.map((r) => r.done)), opened: of("opened") };
  };
  const tiles = (t) => [stat("Total cost", money(t.cost)), stat("Runs", whole(t.runs)), stat("Change sets merged", whole(t.merged)), stat("Tasks done", whole(t.done)), stat("Average cost per task", C.usd(t.cost / t.done)), stat("Human actions", whole(t.opened))];

  const swatch = (color) => `<i style="flex:none;width:10px;height:10px;border-radius:2px;background:${color}"></i>`;
  const named = (r) => `<span class="row" style="gap:8px;flex-wrap:nowrap">${swatch(r.color)}<b style="font-weight:500">${r.name}</b></span>`;
  const share = (part, color) => `<span class="row" style="gap:8px;flex-wrap:nowrap;justify-content:flex-end"><span style="width:72px;height:6px;border-radius:3px;background:var(--paper-sunken)"><i style="display:block;height:6px;border-radius:3px;width:${Math.max(3, part * 100)}%;background:${color}"></i></span>${mono(`${Math.round(part * 100)}%`)}</span>`;

  function byProject(rows, t, phone) {
    const sorted = [...rows].sort((a, b) => C.sum(b.cost) - C.sum(a.cost));
    const to = ["insights"];
    if (phone) return list(sorted.map((r) => ({ lead: swatch(r.color), title: r.name, facts: [mono(money(C.sum(r.cost))), `${Math.round((C.sum(r.cost) / t.cost) * 100)}% of cost`, `${C.sum(r.runs)} runs`, `${C.sum(r.merged)} merged`], to })));
    const cols = ["Project", ["Cost ↓", "num"], ["Share of cost", "num"], ["Runs", "num"], ["Change sets merged", "num"], ["Average cost per task", "num"], ["Auto merged", "num"], ["Needed a human", "num"], ["Human actions", "num"]];
    const row = (r) => ({ to, cells: [named(r), mono(money(C.sum(r.cost))), share(C.sum(r.cost) / t.cost, r.color), mono(C.sum(r.runs)), mono(C.sum(r.merged)), mono(C.usd(C.sum(r.cost) / r.done)), mono(`${r.auto}%`), mono(`${r.human}%`), mono(C.sum(r.opened))] });
    return table(cols, sorted.map(row));
  }

  /** Tokens per harness and model over every project picked: its cost is the page's total. */
  function tokens(t, phone) {
    const parts = [["claude-code / claude-opus-5-5", 0.7, "2.9M", "84.2M", "6.6M", "2.6M"], ["claude-code / claude-sonnet-5-5", 0.19, "1.2M", "31.0M", "2.3M", "840K"], ["codex / gpt-6.2-sol", 0.11, "520K", "7.4M", "—", "310K"]];
    const rows = parts.map(([model, part, ...counts]) => [model, whole(t.runs * part * 7), ...counts, money(t.cost * part), part]);
    if (phone) return list(rows.map((r) => ({ title: r[0], facts: [`${r[1]} steps`, mono(r[6]), `${Math.round(r[7] * 100)}% of cost`] })));
    const cols = ["Harness / model", ["Steps", "num"], ["Uncached input", "num"], ["Cache read", "num"], ["Cache write", "num"], ["Output", "num"], ["Total known cost", "num"], ["Share of cost", "num"]];
    return table(cols, rows.map((r) => [`<b style="font-weight:500;white-space:nowrap">${r[0]}</b>`, ...r.slice(1, 7).map(mono), share(r[7], "var(--sage-ink)")]));
  }

  const STATES = ["7 days", "30 days", "90 days", "A bar segment focused", "Choosing projects", "Two projects picked", "Nine projects", "No runs in this range", "First day", "Loading", "Error"];
  const rangeOf = (state) => (RANGE[state] ? state : "7 days");
  const ranges = (state) => Object.keys(RANGE).map((r) => filter(r, undefined, r === rangeOf(state))).join("");
  const picker = (state) => btn(state === "Two projects picked" ? "2 of 3 projects" : "All projects", { size: "sm", after: "picker" });
  const choices = () => FEW.map((p, i) => checkbox(`<span class="row" style="gap:8px">${swatch(colorOf(i))}${p.name}</span>`, i !== 1)).join("");
  const popover = () => `<div class="fx-popover" style="position:absolute;z-index:30;top:calc(100% + 4px);left:0;width:224px;padding:12px;display:grid;gap:8px">${choices()}</div>`;

  function body(state, phone) {
    if (state === "Loading") return loading("Loading the insights…", { page: true });
    if (state === "Error") return errorBox("Could not load the insights: the API did not answer.");
    if (state === "No runs in this range") return empty("boat", "No runs in this range", "A quiet stretch.", phone ? "section" : "page");
    if (state === "First day") return empty("seedling", "The first numbers show tomorrow", "Insights counts full days, up to yesterday.", phone ? "section" : "page");
    const n = RANGE[rangeOf(state)];
    const all = world(state === "Nine projects" ? MANY : FEW, n);
    const rows = state === "Two projects picked" ? all.filter((r) => r.name !== "atlas") : all;
    const t = totals(rows);
    const section = (title, html) => `<section class="fx-chart">${sectionHead(title)}${html}</section>`;
    return `<div class="${phone ? "fx-stats2" : "fx-stats6"}">${tiles(t).join("")}</div>${section("By project", byProject(rows, t, phone))}${charts(rows, C.days(n), phone, state === "A bar segment focused")}${section("Tokens", tokens(t, phone))}`;
  }

  function desktop(state) {
    const bar = `<div class="fx-rangebar" role="region" aria-label="Projects and time range"><span style="position:relative">${picker(state)}${state === "Choosing projects" ? popover() : ""}</span>${C.spanOf(RANGE[rangeOf(state)])}<div class="end">${ranges(state)}</div></div>`;
    return page(`${pageHead("Insights", "", `<p class="cap" style="font-size:14px;line-height:20px">Your projects, compared</p>`)}${bar}${body(state, false)}`);
  }
  function phone(state) {
    const top = `${C.phoneTitle("Insights")}${picker(state)}<div class="row" style="gap:4px">${ranges(state)}</div>${C.spanOf(RANGE[rangeOf(state)])}`;
    const chosen = state === "Choosing projects" ? sheet([{ title: "Projects" }, { html: `<div class="stack" style="padding:0 12px 8px;gap:12px">${choices()}</div>` }], "Projects") : "";
    return top + body(state, true) + chosen;
  }

  screen({
    id: "home-insights",
    area: "Home",
    name: "Home: Insights",
    frame: "home",
    tab: "Insights",
    note: "Your projects compared: which one costs, runs, merges and waits on you the most, and when. A project's row opens its own Insights; a bar opens that project's runs of the day.",
    states: STATES,
    desktop,
    phone,
  });
})();
