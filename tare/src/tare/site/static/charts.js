// The charts of tare's dashboard: what each draws from the series of days, apart from how the page renders them.
// A chart's values come from buckets of days (one day each, or the days of a week): a level (lines of code, a
// complexity) takes the bucket's last day, a flow (churn, commits, net growth) sums its days.
"use strict";

const TareCharts = (() => {
  const get = (record, path) => path.split(".").reduce((value, key) => (value == null ? null : value[key]), record);
  const last = (bucket) => bucket.days[bucket.days.length - 1];
  const level = (path) => (bucket) => get(last(bucket), path);
  const sum = (path) => (bucket) => {
    const found = bucket.days.map((day) => get(day, path)).filter((value) => value != null);
    return found.length ? found.reduce((total, value) => total + value, 0) : null;
  };

  // The Monday of a date's ISO week, as YYYY-MM-DD (dates are UTC days).
  function weekOf(isoDate) {
    const day = new Date(`${isoDate}T00:00:00Z`);
    day.setUTCDate(day.getUTCDate() - ((day.getUTCDay() + 6) % 7));
    return day.toISOString().slice(0, 10);
  }

  function buckets(days, resolution) {
    if (resolution !== "weekly") return days.map((day) => ({ label: day.date, days: [day] }));
    const weeks = new Map();
    for (const day of days) {
      const week = weekOf(day.date);
      if (!weeks.has(week)) weeks.set(week, { label: `week of ${week}`, days: [] });
      weeks.get(week).days.push(day);
    }
    return [...weeks.values()];
  }

  // The lower bound of a distribution's bucket label ("11-25", ">100"), to keep buckets in order.
  const lowerBound = (label) => (label.startsWith(">") ? Infinity : Number.parseInt(label, 10));

  function bucketLabels(days, path) {
    const labels = new Set();
    for (const day of days) Object.keys(get(day, path) || {}).forEach((label) => labels.add(label));
    return [...labels].sort((a, b) => lowerBound(a) - lowerBound(b));
  }

  const summaryLines = (path) => [
    { label: "max", value: level(`${path}.max`) },
    { label: "p95", value: level(`${path}.p95`) },
    { label: "avg", value: level(`${path}.avg`) },
  ];

  function median(values) {
    const ordered = [...values].sort((a, b) => a - b);
    const middle = Math.floor(ordered.length / 2);
    return ordered.length % 2 ? ordered[middle] : (ordered[middle - 1] + ordered[middle]) / 2;
  }

  const moduleSizes = (bucket) => Object.values(level("growth.modules")(bucket) || {});
  const spread = (pick) => (bucket) => {
    const sizes = moduleSizes(bucket);
    return sizes.length ? pick(sizes) : null;
  };

  // The largest entries of the last day keep their own line (and colour, whatever the range); the rest is "other".
  // `pick(day)` gives a day's value per name (null when it holds none), `labelOf(name)` a line's label.
  const OWN_LINES = 7;

  function rankedLines(all, pick, labelOf) {
    const latest = (all.length && pick(all[all.length - 1])) || {};
    const ranked = Object.keys(latest).sort((a, b) => latest[b] - latest[a] || a.localeCompare(b));
    const own = ranked.slice(0, OWN_LINES);
    const lines = own.map((name) => ({ label: labelOf(name), value: (bucket) => pick(last(bucket))?.[name] ?? null }));
    if (ranked.length > OWN_LINES) {
      const rest = (bucket) => {
        const found = pick(last(bucket));
        if (!found) return null;
        return Object.entries(found)
          .filter(([name]) => !own.includes(name))
          .reduce((total, [, value]) => total + (value ?? 0), 0);
      };
      lines.push({ label: "other", value: rest });
    }
    return lines;
  }

  const moduleLines = (all) =>
    rankedLines(all, (day) => day.growth.modules, (name) => (name === "." ? ". (root)" : name));

  // Per package or project (Python packages, TypeScript projects), one count of its module graph.
  function graphLines(field) {
    return (all) => {
      const latest = all.length ? all[all.length - 1].dependencies || {} : {};
      const pick = (day) => {
        if (!day.dependencies || !Object.keys(day.dependencies).length) return null;
        return Object.fromEntries(Object.entries(day.dependencies).map(([key, counts]) => [key, counts[field]]));
      };
      return rankedLines(all, pick, (key) => latest[key]?.label ?? key);
    };
  }

  // The largest value of a count over every package and project of the bucket's last day.
  const graphMax = (field) => (bucket) => {
    const found = Object.values(get(last(bucket), "dependencies") || {})
      .map((counts) => counts[field])
      .filter((value) => value != null);
    return found.length ? Math.max(...found) : null;
  };

  function distribution(path) {
    return (all) =>
      bucketLabels(all, path).map((label, index) => ({
        label,
        value: (bucket) => get(last(bucket), path)?.[label] ?? null,
        ramp: index + 1,
      }));
  }

  // A share (%) of the lines a bucket's days added that met one fate within a window: summed over its days, so a
  // week weighs each day by what it added. None when no day of the bucket has the window matured.
  const fateShare = (window, fate) => (bucket) => {
    const found = bucket.days.map((day) => get(day, `rework.${window}`)).filter((value) => value != null);
    const added = found.reduce((total, value) => total + value.added, 0);
    if (!found.length || !added) return null;
    return Math.round((1000 * found.reduce((total, value) => total + value[fate], 0)) / added) / 10;
  };

  const fateLines = (window) => () => [
    { label: "survived", value: fateShare(window, "survived") },
    { label: "moved", value: fateShare(window, "moved") },
    { label: "reworked", value: fateShare(window, "reworked") },
  ];

  // Every chart: its section, title, a note on what it measures, its form, and its lines (`series(allDays)`).
  // `log`: the scale control applies; `stacked`: bars stacked; `weekly`: always by week, whatever the resolution.
  const CHARTS = [
    { section: "growth", title: "Lines of code", note: "Code lines (no blank or comment lines) per category", log: true,
      series: () => [
        { label: "app", value: level("growth.app") },
        { label: "test", value: level("growth.test") },
        { label: "docs", value: level("growth.docs") },
      ] },
    { section: "growth", title: "Test ratio", note: "Test code lines per app code line",
      series: () => [{ label: "test / app", value: level("growth.test_ratio") }] },
    { section: "growth", title: "Code per module", note: "Code lines of each module, the largest seven apart", log: true,
      series: moduleLines },
    { section: "slop", title: "Markdown lines", note: "Lines of every markdown file", log: true,
      series: () => [{ label: "markdown lines", value: level("slop.markdown_lines") }] },
    { section: "slop", title: "Comment share", note: "Comment lines, % of the app and test code and comment lines",
      series: () => [{ label: "comment %", value: level("slop.comment_share") }] },
    { section: "slop", title: "Agent instruction files", note: "AGENTS.md and CLAUDE.md, estimated tokens (bytes / 4)",
      log: true, series: () => [{ label: "tokens", value: level("slop.agent_tokens") }] },
    { section: "slop", title: "Duplication", note: "Duplicated lines, % of the app and test code (jscpd)",
      series: () => [{ label: "duplicated %", value: level("slop.duplication") }] },
    { section: "slop", title: "Churn", note: "Lines added plus removed, summed per day or week", type: "bar", log: true,
      series: () => [{ label: "churn", value: sum("slop.churn") }] },
    { section: "slop", title: "Net growth per week", note: "Lines added minus removed, summed per week", type: "bar",
      weekly: true, series: () => [{ label: "net lines", value: sum("slop.net") }] },
    { section: "slop", title: "Suppressions", note: "Python comments silencing a linter or the type checker",
      log: true, series: () => [
        { label: "noqa", value: level("slop.suppressions.noqa") },
        { label: "type: ignore", value: level("slop.suppressions.type_ignore") },
      ] },
    { section: "structure", title: "Cyclomatic complexity", note: "Per function (lizard), app and test code", log: true,
      series: () => summaryLines("structure.cyclomatic") },
    { section: "structure", title: "Cognitive complexity", note: "Per Python function (complexipy)", log: true,
      series: () => summaryLines("structure.cognitive") },
    { section: "structure", title: "Function length", note: "Lines per function (lizard)", log: true,
      series: () => summaryLines("structure.length") },
    { section: "structure", title: "Function length distribution", note: "Functions per length bucket, in lines",
      type: "bar", stacked: true, series: distribution("structure.length_distribution") },
    { section: "structure", title: "File size distribution", note: "App and test files per size bucket, in code lines",
      type: "bar", stacked: true, series: distribution("structure.file_size_distribution") },
    { section: "structure", title: "Modules", note: "Modules detected (manifest folders and tare.yaml's)",
      series: () => [{ label: "modules", value: (bucket) => moduleSizes(bucket).length || null }] },
    { section: "structure", title: "Module size spread", note: "Code lines of the largest, median and smallest module",
      log: true, series: () => [
        { label: "largest", value: spread((sizes) => Math.max(...sizes)) },
        { label: "median", value: spread(median) },
        { label: "smallest", value: spread((sizes) => Math.min(...sizes)) },
      ] },
    { section: "rework", title: "Rework rate", note: "Lines added in a week then changed or deleted, % of them",
      weekly: true, series: () => [
        { label: "within 14 days", value: fateShare(14, "reworked") },
        { label: "within 30 days", value: fateShare(30, "reworked") },
      ] },
    { section: "rework", title: "Fate at 14 days", note: "Lines added in a week, % survived, moved or reworked",
      type: "bar", stacked: true, weekly: true, series: fateLines(14) },
    { section: "rework", title: "Fate at 30 days", note: "Lines added in a week, % survived, moved or reworked",
      type: "bar", stacked: true, weekly: true, series: fateLines(30) },
    { section: "dependencies", title: "Import edges", note: "Imports between the modules of each package or project",
      log: true, series: graphLines("edges") },
    { section: "dependencies", title: "Cycle breakers",
      note: "Imports whose removal would leave each package or project without cycles", series: graphLines("cycle_breakers") },
    { section: "dependencies", title: "Fan-in and fan-out",
      note: "Most modules importing one module, and most modules one module imports", series: () => [
        { label: "max fan-in", value: graphMax("fan_in") },
        { label: "max fan-out", value: graphMax("fan_out") },
      ] },
  ];

  return { CHARTS, buckets, get };
})();
