// The charts of Insights and Improve, drawn as the app draws them (web/src/components/insights/, improve/): stacked
// day bars, cost per day, human actions per day, a spread over days, a sparkline and a change. The one global this
// file adds is INSIGHT_CHARTS, read by insights*.js and improve*.js; every series is invented, the same on each draw.
const INSIGHT_CHARTS = (() => {
  let W = 600;
  /** Draws `draw()` at a narrow plot width, so a phone's chart keeps its 12 px labels. */
  const narrow = (draw, width = 360) => {
    W = width;
    try {
      return draw();
    } finally {
      W = 600;
    }
  };
  const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  /** The last `n` UTC days, ending yesterday (Dec 22 in the mockup's world), where Insights ends. */
  const days = (n) =>
    Array.from({ length: n }, (_, i) => {
      const d = new Date(Date.UTC(2026, 11, 22 - (n - 1 - i)));
      return `${MONTHS[d.getUTCMonth()]} ${d.getUTCDate()}`;
    });
  /** A wave that looks like a week's work: lower at the weekend, never below 0. */
  const series = (n, seed, base, amp) =>
    Array.from({ length: n }, (_, i) => {
      const weekend = (i + seed) % 7 >= 5 ? 0.45 : 1;
      return Math.max(0, Math.round(weekend * (base + amp * Math.sin(i * 0.9 + seed) + amp * 0.6 * Math.sin(i * 2.3 + seed * 2))));
    });
  /** The pinned bar's words: which runs the numbers count. */
  const spanOf = (n) => `<span class="cap">Runs created ${days(n)[0]} to ${days(n)[n - 1]}, UTC</span>`;
  const sum = (values) => values.reduce((a, b) => a + b, 0);
  const niceTop = (max) => 2 * [1, 2, 3, 5, 10, 20, 25, 50, 100, 200, 500].find((step) => step * 2 >= max);
  const usd = (n) => `$${n.toFixed(2)}`;

  /** A legend: entries of { label, color, mark: sw|ar|ln|ds|rg, total, link }. */
  const legend = (entries) =>
    `<ul class="fx-lg">${entries
      .map((e) => {
        const body = `<span class="${e.mark ?? "sw"}" style="--c:${e.color}"></span>${e.label}${e.total === undefined ? "" : ` <b>${e.total}</b>`}`;
        return `<li>${e.link ? `<a href="#"${go("runs")} title="Open these runs">${body}</a>` : body}</li>`;
      })
      .join("")}</ul>`;
  /** A trend chart's headline figures: [label, value, note]. */
  const figures = (rows) => `<dl class="fx-figs">${rows.map(([k, v, n]) => `<div><dt>${k}</dt><dd>${v}${n ? `<small>${n}</small>` : ""}</dd></div>`).join("")}</dl>`;
  /** A chart's data tooltip beside a column: rows of [color, label, value], then its title and a footer line. */
  function tip(title, rows, { index, count, footer }) {
    const side = index < count / 2 ? `left:${((index + 1) / count) * 100}%` : `right:calc(100% - ${(index / count) * 100}%)`;
    const lines = rows.map(([c, label, value]) => `<div class="r">${c ? `<i style="--c:${c}"></i>` : ""}${label}<b>${value}</b></div>`).join("");
    return `<div class="fx-popover fx-datatip" style="${side}"><b>${title}</b>${lines}${footer ? `<span class="cap">${footer}</span>` : ""}</div>`;
  }
  const head = (title, controls = "", level = 4) => `<div class="fx-chart-top"><h${level}>${title}</h${level}>${controls}</div>`;

  /** The stacked bars of one day: its segments from the baseline up, a 2 px gap under each but the first. */
  function column(buckets, i, x, width, top, H) {
    let base = H;
    return buckets
      .filter((b) => b.values[i] > 0)
      .map((b, k) => {
        const h = (b.values[i] / top) * H;
        base -= h;
        const drawn = Math.max(1, h - (k > 0 ? 2 : 0));
        return { b, rect: `<rect x="${x}" y="${base}" width="${width}" height="${drawn}" style="fill:${b.color}"/>`, y: base, h: drawn };
      });
  }

  /**
   * A stacked bar chart per day (`DayCharts`): { title, unit, one, buckets: [{ label, color, values }], labels }.
   * The chart may format its values (`fmt`), its axis (`axis`) and a series' total (`total(values)`).
   * opts: fade(i) for days outside a picked version, focus { index, bucket } for a hovered segment and its tooltip.
   */
  function dayBars(chart, { fade, focus, linked = true, level = 4 } = {}) {
    const H = 176;
    const { fmt = String, axis: tick = fmt, total = (values) => fmt(sum(values)) } = chart;
    const n = chart.labels.length;
    const totals = chart.labels.map((_, i) => sum(chart.buckets.map((b) => b.values[i])));
    const top = niceTop(Math.max(1, ...totals));
    const slot = W / n;
    const width = Math.max(2, Math.min(slot * 0.7, 32));
    const grid = [0, 0.5, 1].map((s) => `<line x1="0" x2="${W}" y1="${H * s}" y2="${H * s}" style="stroke:var(--line)" vector-effect="non-scaling-stroke"/>`).join("");
    let ring = "";
    const bars = chart.labels.map((_, i) => {
      const x = i * slot + (slot - width) / 2;
      const segs = column(chart.buckets, i, x, width, top, H);
      const hit = focus && focus.index === i ? segs.find((s) => s.b.label === focus.bucket) : null;
      if (hit) ring = `<rect x="${x}" y="${hit.y}" width="${width}" height="${hit.h}" style="fill:var(--foreground);fill-opacity:.1;stroke:var(--ring);stroke-opacity:.5;stroke-width:3" vector-effect="non-scaling-stroke"/>`;
      return `<g${fade && fade(i) ? ' opacity="0.3"' : ""}>${segs.map((s) => s.rect).join("")}</g>`;
    });
    const entries = chart.buckets.map((b) => ({ label: b.label, color: b.color, total: total(b.values), link: linked }));
    const tipHtml = focus
      ? tip(focus.title ?? chart.labels[focus.index], [...chart.buckets.map((b) => [b.color, b.label, fmt(b.values[focus.index])]), ["", "Total", `${fmt(totals[focus.index])} ${totals[focus.index] === 1 ? chart.one : chart.unit}`]], { index: focus.index, count: n, footer: linked ? "Click: open these runs" : "" })
      : "";
    const svg = `<svg class="stretch" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" role="img" aria-label="${chart.title}: ${fmt(sum(totals))} ${chart.unit} over ${n} days">${grid}${bars.join("")}${ring}</svg>`;
    const axis = `<div class="fx-yaxis"><span>${tick(top)}</span><span>${tick(top / 2)}</span><span>${tick(0)}</span></div>`;
    const x = `<div class="fx-xaxis"><span>${chart.labels[0]}</span><span>${chart.labels[n - 1]}</span></div>`;
    return `<section class="fx-chart">${head(chart.title, "", level)}${legend(entries)}<div class="fx-plot">${axis}<div class="fx-plot-area">${svg}${tipHtml}${x}</div></div></section>`;
  }

  /** The x of each day's column centre, between gutters. */
  const columns = (n, left, right) => (i) => left + ((W - left - right) / n) * (i + 0.5);
  const yGrid = (ticks, y, left, fmt) =>
    ticks.map((t) => `<line x1="${left}" x2="${W - 8}" y1="${y(t)}" y2="${y(t)}" style="stroke:var(--line)"/><text x="${left - 8}" y="${y(t) + 4}" text-anchor="end" class="fx-svgtext">${fmt(t)}</text>`).join("");

  /** Cost per day (`CostChart`): the daily cost as a soft area, its 7-day average as the line, rings on unknown days. */
  function costChart(labels, costs, { unknown = [] } = {}) {
    const TOP = 8, PLOT = 150, BASE = TOP + PLOT, LANE = BASE + 12, H = LANE + 26;
    const n = labels.length;
    const top = niceTop(Math.max(...costs));
    const y = (v) => BASE - (v / top) * PLOT;
    const cx = columns(n, 56, 64);
    const avg = costs.map((_, i) => sum(costs.slice(Math.max(0, i - 6), i + 1)) / Math.min(7, i + 1));
    const pts = (values) => values.map((v, i) => `${cx(i)},${y(v)}`).join(" ");
    const area = `<path d="M ${cx(0)} ${BASE} L ${pts(costs).replace(/ /g, " L ")} L ${cx(n - 1)} ${BASE} Z" style="fill:var(--sage);fill-opacity:.4"/>`;
    const lines = `<polyline points="${pts(costs)}" style="fill:none;stroke:var(--sage);stroke-width:1"/><polyline points="${pts(avg)}" style="fill:none;stroke:var(--sage-ink);stroke-width:2.5;stroke-linejoin:round;stroke-linecap:round"/>`;
    const rings = unknown.map((i) => `<circle cx="${cx(i)}" cy="${LANE}" r="3.5" style="fill:var(--card);stroke:var(--status-waiting);stroke-width:2"/>`).join("");
    const last = avg[n - 1];
    const end = `<circle cx="${cx(n - 1)}" cy="${y(last)}" r="4.5" style="fill:var(--sage-ink);stroke:var(--card);stroke-width:2"/><text x="${cx(n - 1) + 10}" y="${y(last) + 4}" class="fx-svgtext ink">${usd(last)}</text>`;
    const xs = `<text x="${cx(0)}" y="${H - 4}" class="fx-svgtext sans" text-anchor="middle">${labels[0]}</text><text x="${cx(n - 1)}" y="${H - 4}" class="fx-svgtext sans" text-anchor="middle">${labels[n - 1]}</text>`;
    const grid = yGrid([0, top / 2, top], y, 56, (t) => `$${t}`);
    const total = sum(costs);
    const peak = costs.indexOf(Math.max(...costs));
    const unknownSteps = unknown.length * 2;
    const figs = figures([[`Over ${n} days`, `$${total.toFixed(2)}${unknown.length ? "+" : ""}`, unknown.length ? `${unknownSteps} steps reported no cost` : ""], ["Average per day", usd(total / n)], [`Peak, ${labels[peak]}`, usd(costs[peak])]]);
    const lg = legend([{ label: "Daily cost", color: "var(--sage)", mark: "ar", link: true }, { label: "7-day average", color: "var(--sage-ink)", mark: "ln" }, ...(unknown.length ? [{ label: "No cost reported", color: "var(--status-waiting)", mark: "rg" }] : [])]);
    const svg = `<svg class="fit" viewBox="0 0 ${W} ${H}" role="img" aria-label="Cost per day">${grid}${area}${lines}${rings}${end}${xs}</svg>`;
    return `<section class="fx-chart">${head("Cost per day")}${figs}${lg}${svg}</section>`;
  }

  /** Human actions per day (`ActionsChart`): what waits at each day's end, and a strip of opened over resolved. */
  function actionsChart(labels, opened, resolved) {
    const TOP = 8, BACKLOG = 120, BASE = TOP + BACKLOG, HALF = 30, ZERO = BASE + 30 + HALF, H = ZERO + HALF + 30;
    const n = labels.length;
    const cx = columns(n, 36, 40);
    const slot = (W - 76) / n;
    const backlog = sum(opened) < 5 ? opened.map((v) => (v ? 1 : 0)) : series(n, 2, 5, 2).map((v) => v + 1);
    const top = niceTop(Math.max(1, ...backlog));
    const y = (v) => BASE - (v / top) * BACKLOG;
    const step = backlog.map((v, i) => `${i === 0 ? "M" : "H"} ${cx(i) - slot / 2} ${i === 0 ? y(v) : `V ${y(v)}`}`).join(" ") + ` H ${cx(n - 1) + slot / 2}`;
    const backlogArea = `<path d="${step} V ${BASE} H ${cx(0) - slot / 2} Z" style="fill:var(--foreground);fill-opacity:.1"/><path d="${step}" style="fill:none;stroke:var(--foreground);stroke-width:2;stroke-linejoin:round"/>`;
    const largest = Math.max(1, ...opened, ...resolved);
    const bw = Math.max(3, Math.min(slot - 4, 18));
    const flow = labels.map((_, i) => {
      const ho = (opened[i] / largest) * HALF, hr = (resolved[i] / largest) * HALF, x = cx(i) - bw / 2;
      return `${opened[i] ? `<rect x="${x}" y="${ZERO - 1 - ho}" width="${bw}" height="${ho}" rx="2" style="fill:var(--chart-opened)"/>` : ""}${resolved[i] ? `<rect x="${x}" y="${ZERO + 1}" width="${bw}" height="${hr}" rx="2" style="fill:var(--chart-resolved)"/>` : ""}`;
    });
    const axis = `<text x="36" y="${BASE + 22}" class="fx-svgtext ink sans">Opened and resolved</text><text x="28" y="${ZERO - HALF + 4}" text-anchor="end" class="fx-svgtext">${largest}</text><text x="28" y="${ZERO + HALF + 4}" text-anchor="end" class="fx-svgtext">${largest}</text><line x1="36" x2="${W - 40}" y1="${ZERO}" y2="${ZERO}" style="stroke:var(--muted-foreground)"/><text x="${W - 32}" y="${ZERO - HALF + 4}" class="fx-svgtext" style="fill:var(--chart-opened)">in</text><text x="${W - 32}" y="${ZERO + HALF - 4}" class="fx-svgtext" style="fill:var(--chart-resolved)">out</text>`;
    const now = backlog[n - 1];
    const end = `<text x="${W - 32}" y="${y(now) + 4}" class="fx-svgtext ink">${now}</text>`;
    const xs = `<text x="${cx(0)}" y="${H - 4}" class="fx-svgtext sans" text-anchor="middle">${labels[0]}</text><text x="${cx(n - 1)}" y="${H - 4}" class="fx-svgtext sans" text-anchor="middle">${labels[n - 1]}</text>`;
    const figs = figures([[`Waiting, end of ${labels[n - 1]}`, now], ["Opened", sum(opened)], ["Resolved", sum(resolved)]]);
    const lg = legend([{ label: "Waiting at day's end", color: "var(--foreground)", mark: "sw" }, { label: "Opened", color: "var(--chart-opened)" }, { label: "Resolved", color: "var(--chart-resolved)" }]);
    const svg = `<svg class="fit" viewBox="0 0 ${W} ${H}" role="img" aria-label="Human actions per day">${yGrid([0, top / 2, top], y, 36, String)}${backlogArea}${flow.join("")}${axis}${end}${xs}</svg>`;
    return `<section class="fx-chart">${head("Human actions per day")}${figs}${lg}${svg}</section>`;
  }

  /**
   * A spread over columns (`SpreadChart`, `MeasureChart`): each column's median as the line over a band from `low` to
   * `high`; null leaves a gap. opts: marks [{ index, label }] (dashed, labelled), fade(i), rings [i], fmt, labels, max (the top, when not the highest value).
   */
  function spread(cols, { labels, marks = [], fade, rings = [], fmt = String, height = 150, picked, max } = {}) {
    const TOP = 36, BASE = TOP + height, H = BASE + (rings.length ? 38 : 24);
    const n = cols.length;
    const top = max ?? niceTop(Math.max(...cols.filter(Boolean).map((c) => c.high)));
    const y = (v) => BASE - (v / top) * height;
    const cx = columns(n, 48, 16);
    const runs = [];
    cols.forEach((c, i) => {
      if (!c) return;
      if (runs.at(-1)?.end !== i - 1) runs.push({ items: [] });
      runs.at(-1).items.push([c, i]);
      runs.at(-1).end = i;
    });
    const band = runs.map((r) => (r.items.length > 1 ? `<polygon points="${[...r.items.map(([c, i]) => `${cx(i)},${y(c.high)}`), ...[...r.items].reverse().map(([c, i]) => `${cx(i)},${y(c.low)}`)].join(" ")}" style="fill:var(--sage);fill-opacity:.4"/>` : "")).join("");
    const line = runs.map((r) => `<polyline points="${r.items.map(([c, i]) => `${cx(i)},${y(c.median)}`).join(" ")}" style="fill:none;stroke:var(--sage-ink);stroke-width:2;stroke-linejoin:round"/>`).join("");
    const dots = cols.map((c, i) => (c ? `<circle cx="${cx(i)}" cy="${y(c.median)}" r="${n > 12 ? 2 : 3.5}" style="fill:var(--sage-ink)"${fade && fade(i) ? ' opacity="0.3"' : ""}/>` : "")).join("");
    const ends = [-Infinity, -Infinity]; // each label row's right end, so two labels never overlap
    const mk = marks.map((m) => {
      const x = cx(m.index) - (W - 64) / n / 2;
      const row = ends[1] < x ? 1 : 0;
      ends[row] = x + 8 + m.label.length * 6.5;
      const strong = picked !== undefined && m.version === picked;
      return `<line x1="${x}" x2="${x}" y1="${TOP - 4}" y2="${BASE}" style="stroke:${strong ? "var(--sage-ink)" : "var(--muted-foreground)"};stroke-dasharray:3 3"/><text x="${x + 4}" y="${row ? 26 : 12}" class="fx-svgtext sans">${m.label}</text>`;
    }).join("");
    const rg = rings.map((i) => `<circle cx="${cx(i)}" cy="${BASE + 12}" r="3.5" style="fill:var(--card);stroke:var(--status-waiting);stroke-width:2"/>`).join("");
    const xs = `<text x="${cx(0)}" y="${H - 4}" class="fx-svgtext sans" text-anchor="middle">${labels[0]}</text><text x="${cx(n - 1)}" y="${H - 4}" class="fx-svgtext sans" text-anchor="middle">${labels[n - 1]}</text>`;
    return `<svg class="fit" viewBox="0 0 ${W} ${H}" role="img">${yGrid([0, top / 2, top], y, 48, fmt)}${band}${line}${dots}${mk}${rg}${xs}</svg>`;
  }

  /** A row's line of a few values (`Sparkline`): 96 by 24, `sage-ink`, scaled to its own range; none reads —. */
  function sparkline(values) {
    if (!values.length) return muted("—");
    const low = Math.min(...values), span = Math.max(...values) - low || 1;
    const x = (i) => (values.length === 1 ? 48 : 3 + (i / (values.length - 1)) * 90);
    const pts = values.map((v, i) => `${x(i)},${21 - ((v - low) / span) * 18}`).join(" ");
    return `<svg class="fx-spark" viewBox="0 0 96 24" role="img" aria-label="${values.join(", ")}"><polyline points="${pts}" style="fill:none;stroke:var(--sage-ink);stroke-width:1.5;stroke-linejoin:round;stroke-linecap:round"/></svg>`;
  }
  /** A `Change`: "−12%" better, "+8%" worse (lower is better for cost and time, higher for a score), or "too few". */
  const change = (text, higherIsBetter = false) => {
    if (text === "few") return `<span class="fx-change few">too few</span>`;
    const up = text.startsWith("+"), down = text.startsWith("−");
    const tone = (higherIsBetter ? up : down) ? "better" : (higherIsBetter ? down : up) ? "worse" : "";
    return `<span class="fx-change ${tone}">${text}</span>`;
  };

  /** A tab with a left sidebar (`WithSidebar`): the sidebar, then the page's title and body in the main column. */
  const withSide = (nav, body) => `<div style="display:grid;grid-template-columns:13rem minmax(0,1fr);gap:24px;align-items:start">${nav}<div class="stack" style="gap:24px;min-width:0">${body}</div></div>`;
  /** Makes sidebar items links: `links` maps an item's label to [screen, state]. */
  const linkNav = (html, links) =>
    Object.entries(links).reduce((out, [label, to]) => out.replace(new RegExp(`(<a href="#"[^>]*)>(<svg[^>]*><use href="#i-[^"]+"/></svg>${label})(?=<)`), `$1${go(...to)}>$2`), html);
  /** The page banner of a viewer who cannot act: a public visitor or a signed-in reader. */
  const banner = (who) =>
    who === "public"
      ? callout("neutral", "info", "Public view, read only. Sign in to interact.", btn("Sign in", { size: "sm", to: ["login"] })).replace('class="fx-callout ', 'class="fx-callout fx-banner ')
      : callout("neutral", "user", "Read only. You can view this project. Your access comes from GitHub: write access to the repository lets you act here.").replace('class="fx-callout ', 'class="fx-callout fx-banner ');
  /** The narrow layout's sidebar: one button with the current view (`Queue ▾`), opening its sheet. */
  const pickerBtn = (label, name, count) => btn(`${label}${count === undefined ? "" : ` ${mono(`<b>${count}</b>`)}`}`, { icon: name, after: "picker", size: "lg" });
  const phoneTitle = (title, actions = "") => `<div class="row" style="justify-content:space-between"><h2 style="font-size:24px;line-height:32px">${title}</h2>${actions}</div>`;

  return { narrow, withSide, linkNav, banner, pickerBtn, phoneTitle, days, spanOf, series, sum, legend, figures, tip, head, dayBars, costChart, actionsChart, spread, sparkline, change, usd };
})();
