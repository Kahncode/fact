// Improve: a scorer's page (`improve/scorers/<name>`): what it is and what asks for it, one of its scores over the last
// 90 days, and the runs it scored with the judge's reasons. A scorer that writes several scores shows one at a time.
(() => {
  const C = INSIGHT_CHARTS;
  const I = IMPROVE;
  const STATES = ["Scores", "Several scores", "Score picker open", "Lowest first", "Held", "No live runs", "Nothing scored yet", "No such scorer", "Loading", "Error", "Read viewer"];
  const QUALITY = { name: "code_quality", runsAs: "An agent judges each run, 10 at a time", cost: "$18.40", used: ["verify_tool", "benchmarks"], sample: "10% of the other runs", total: 312 };
  const REWORK = { name: "rework", runsAs: "A script scores each run, 10 at a time", cost: "$0.00", used: ["benchmarks"], sample: "none of the other runs", total: 96 };
  /** The scores `rework` writes, by the words their names read as. */
  const NAMES = ["Address rounds", "Checks fixes", "CI fixes", "Coding minutes", "Criteria unmet", "Review high", "Review low", "Review medium"];
  const WEEKS = ["Sep 28", "Oct 5", "Oct 12", "Oct 19", "Oct 26", "Nov 2", "Nov 9", "Nov 16", "Nov 23", "Nov 30", "Dec 7", "Dec 14", "Dec 21"];
  // task, title, score, why, scored
  const RUNS = [
    ["#214", "Retry flaky checks once", "0.84", "Clear split into modules; one helper repeated in two files.", "2 hours ago"],
    ["#210", "Tidy the header", "0.91", "Small, direct change with its test.", "5 hours ago"],
    ["#198", "Paginate the run list", "0.58", "Three components repeat the same width check.", "yesterday"],
  ];
  const REWORK_RUNS = RUNS.map((r, i) => [r[0], r[1], ["1", "0", "3"][i], "", r[4]]);

  const actions = (who) => I.act("Score past runs", who, { icon: "scorer", after: "picker", variant: "default" });
  function head(scorer, who, phone) {
    const title = `<div class="stack"><div style="font-size:13px;color:var(--ink-muted)">Scorer</div><h1${phone ? ' style="font-size:24px;line-height:32px"' : ""}>${mono(scorer.name)}</h1></div>`;
    const acts = `<div class="acts"${phone ? ' style="justify-content:flex-start"' : ""}>${actions(who)}</div>`;
    const cost = `<div class="fx-figure" role="group" aria-label="Cost over 30 days">${icon("cost")}<span>${scorer.cost}</span></div><span class="cap" style="font-size:14px">over 30 days</span>`;
    const used = `<p class="cap" style="margin:0;font-size:14px">Used by ${scorer.used.map((n) => tag(n, true)).join(" ")} · scores ${scorer.sample} · <a class="fx-link-mono" href="#">.fact/scorers/${scorer.name}.py</a></p>`;
    return `<header class="fx-dhead">${phone ? title + acts : `<div class="top">${title}${acts}</div>`}<div class="facts"><span class="cap" style="font-size:14px">${scorer.runsAs}</span>${cost}</div></header>${used}`;
  }
  function chart(label, value, medians, spread, fmt, phone) {
    const cols = medians.map((m) => ({ low: Math.max(0, m - spread), median: m, high: m + spread }));
    const svg = C.narrow(() => C.spread(cols, { labels: WEEKS, fmt, height: 110 }), phone ? 340 : 900);
    return card(`<section class="fx-chart" style="gap:4px"><span class="fx-label">${label}, median of each week's live runs</span><b style="font:700 20px var(--font-mono)">${value}</b><div class="fx-plot-area">${svg}</div></section>`);
  }
  function runs(rows, total, order, phone) {
    const title = `<div class="fx-section-h" style="align-items:center;flex-wrap:wrap"><h4>Scored runs <b>${total}</b></h4>${seg(["Latest", "Lowest", "Highest"], order)}</div>`;
    const why = rows.some((r) => r[3]);
    const body = phone
      ? list(rows.map((r) => ({ title: r[1], facts: [mono(`<b>${r[2]}</b>`), mono(r[0]), r[4], ...(r[3] ? [r[3]] : [])], to: ["run"] })))
      : table(["Task", ["Score", "num"], ...(why ? ["Why"] : []), ["Scored", "num"]], rows.map((r) => ({ cells: [`${taskRef(r[0])} ${r[1]}`, mono(`<b>${r[2]}</b>`), ...(why ? [r[3]] : []), muted(r[4])], to: ["run"] })));
    return `<section class="stack">${title}${body}<div class="row" style="justify-content:center">${btn("Load more", { size: "sm" })}</div></section>`;
  }
  /** The page's title while no scorer is there to head it: the name in its address. */
  const pageTitle = (phone) => (phone ? C.phoneTitle("code_qualty") : pageHead("code_qualty", "", ""));
  /** Its task is held after three failed scoring runs: the same card as the Inbox's and the task's page. */
  const ERROR = "RuntimeError: docker run failed: Cannot connect to the Docker daemon at unix:///var/run/docker.sock. Is the docker daemon running?";
  const held = (phone) => INBOX.cards.heldByRun({ phone, reason: "The last 3 runs failed in a row.", error: ERROR });
  /** Only benchmark runs were scored: the chart counts live runs alone. */
  const noLive = card(`<section class="fx-chart" style="gap:4px"><span class="fx-label">Code quality, median of each week's live runs</span>${empty("clock", "No live run scored in 90 days", "Only live runs count here.", "small")}</section>`);
  const picker = btn("Checks fixes", { after: "picker", size: "sm", aria: "Score shown" });
  function body(state, phone) {
    if (state === "Loading") return loading("Loading the scorer…");
    if (state === "No such scorer") return pageTitle(phone) + empty("signpost", "There is no such scorer", "Wrong turn?", phone ? "section" : "page");
    if (state === "Error") return errorBox("Could not load the scorer: the API did not answer.");
    const several = state === "Several scores" || state === "Score picker open";
    const top = head(several ? REWORK : QUALITY, I.viewer(state), phone);
    if (state === "Nothing scored yet") return top + empty("folder", "No runs scored yet", "Nobody is keeping score.", "section");
    if (several) return `${top}<div class="row" style="gap:8px"><span class="fx-label">Score</span>${picker}</div>${chart("Checks fixes", "1", [2, 2, 3, 2, 2, 2, 1, 2, 1, 1, 2, 1, 1], 1, String, phone)}${runs(REWORK_RUNS, 96, "Latest", phone)}`;
    if (state === "No live runs") return top + noLive + runs(RUNS.slice(0, 2), 2, "Latest", phone);
    const lowest = state === "Lowest first";
    const rows = lowest ? [...RUNS].sort((a, b) => a[2] - b[2]) : RUNS;
    return top + (state === "Held" ? held(phone) : "") + chart("Code quality", "0.81", [71, 72, 74, 73, 73, 75, 76, 78, 77, 79, 80, 80, 81], 11, (t) => (t / 100).toFixed(1), phone) + runs(rows, 312, lowest ? "Lowest" : "Latest", phone);
  }
  const rows = NAMES.map((n) => ({ row: ["", n], active: n === "Checks fixes" }));

  screen({
    id: "improve-scorer",
    area: "Improve",
    name: "Improve: a scorer",
    tab: "Improve",
    note: "One of the scorer's scores over the last 90 days and the runs it scored, with the judge's reason where it gave one. While its task is held, after three failed scoring runs, the card that releases it comes first, saying what the last run failed on. Nothing is coloured good or bad: fact does not know which way a score is better.",
    states: STATES,
    desktop: (state) => {
      const sub = state === "No such scorer" ? "code_qualty" : state === "Several scores" || state === "Score picker open" ? "rework" : "code_quality";
      const framed = I.desktop({ view: "Scorers", sub, subTo: ["improve-scorer"], body: body(state, false), who: I.viewer(state) });
      return framed + (state === "Score picker open" ? `<div class="mk-float" style="top:346px;left:360px">${menu(rows, 224)}</div>` : "") + I.why(I.viewer(state));
    },
    phone: (state) => I.phone({ view: "Scorers", detail: true, body: body(state, true), who: I.viewer(state) }) + (state === "Score picker open" ? sheet([{ title: "Score" }, ...rows.map((r) => ({ row: r.row, current: r.active }))], "Score") : ""),
    narrow: () => ({ back: true, title: "Scorers", line: "atlas" }),
  });
})();
