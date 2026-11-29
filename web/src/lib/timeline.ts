import type { Schemas } from "@/api/client";

// The run page's timeline (docs/spec/11-ui-and-notifications.md, Pages, refined: Run detail): one row per stage in the
// graph's order, each step attempt a bar on its stage's row. Waits on a person or a review are marked, and a long
// stretch with nothing but waiting (days in `wait_for_review`) is drawn shortened, with a break mark.

type Step = Schemas["StepOut"];
type Stage = Schemas["ManifestStage"];

/** Stages whose steps wait on a person or a review, whatever their kind. */
const WAIT_STAGES = new Set(["wait_for_review", "needs_human"]);

/** A stretch of waiting alone longer than this is shortened to it. */
const MIN_BREAK_MS = 5 * 60_000;
/** ... or than this share of the active time, so active work keeps most of the width. */
const BREAK_SHARE = 0.25;

export interface Row {
  stage: string;
  label: string;
}

export interface Bar {
  step: Step;
  row: number;
  left: number; // percent of the timeline's width
  width: number; // percent, at least `MIN_WIDTH` so a short step stays clickable
  wait: boolean;
  breaks: number[]; // where the bar is shortened, in percent of the bar's own width
}

export interface Timeline {
  rows: Row[];
  bars: Bar[];
  breaks: number[]; // where the time axis is shortened, in percent of the width
  start: Date | null;
  end: Date | null;
}

const MIN_WIDTH = 0.6;

export function isWait(step: Step): boolean {
  return step.kind === "gate" || WAIT_STAGES.has(step.stage_id);
}

/** The manifest's stages in order, then any stage a step ran that the manifest does not list, in order of its steps. */
export function timelineRows(
  manifest: readonly Stage[] | null | undefined,
  steps: readonly Step[],
): Row[] {
  const rows: Row[] = (manifest ?? []).map((stage) => ({ stage: stage.id, label: stage.label }));
  for (const step of steps) {
    if (!rows.some((row) => row.stage === step.stage_id)) {
      rows.push({ stage: step.stage_id, label: step.name ?? step.stage_id });
    }
  }
  return rows;
}

interface Span {
  step: Step;
  from: number;
  to: number;
}

function spanOf(step: Step, now: number): Span | null {
  const start = step.started_at ?? step.queued_at;
  if (!start) return null;
  const from = Date.parse(start);
  const to = step.ended_at ? Date.parse(step.ended_at) : step.status === "finished" ? from : now;
  return { step, from, to: Math.max(from, to) };
}

/** The stretches between `from` and `to` that no active (non-wait) step covers. */
function idle(spans: readonly Span[], from: number, to: number): [number, number][] {
  const active = spans
    .filter((span) => !isWait(span.step))
    .map((span): [number, number] => [span.from, span.to])
    .sort((a, b) => a[0] - b[0]);
  const gaps: [number, number][] = [];
  let cursor = from;
  for (const [start, end] of active) {
    if (start > cursor) gaps.push([cursor, start]);
    cursor = Math.max(cursor, end);
  }
  if (to > cursor) gaps.push([cursor, to]);
  return gaps;
}

/** Map a time to its position on the shortened axis: each long idle stretch counts as `cap` long. */
function axis(gaps: readonly [number, number][], from: number, cap: number) {
  const long = gaps.filter(([start, end]) => end - start > cap);
  const position = (time: number) => {
    let shown = time - from;
    for (const [start, end] of long) {
      if (time <= start) break;
      const inside = Math.min(time, end) - start;
      shown -= inside - (inside / (end - start)) * cap;
    }
    return shown;
  };
  return { position, long };
}

/** Lay the steps out: rows in graph order, bars placed on a time axis whose long waits are shortened. */
export function layoutTimeline(
  manifest: readonly Stage[] | null | undefined,
  steps: readonly Step[],
  now: Date,
): Timeline {
  const rows = timelineRows(manifest, steps);
  const spans = steps.map((step) => spanOf(step, now.getTime())).filter((span) => span !== null);
  if (spans.length === 0) return { rows, bars: [], breaks: [], start: null, end: null };
  const from = Math.min(...spans.map((span) => span.from));
  const to = Math.max(...spans.map((span) => span.to));
  const gaps = idle(spans, from, to);
  const activeMs = to - from - gaps.reduce((sum, [start, end]) => sum + end - start, 0);
  const cap = Math.max(MIN_BREAK_MS, activeMs * BREAK_SHARE);
  const { position, long } = axis(gaps, from, cap);
  const total = Math.max(position(to), 1);
  const percent = (time: number) => (position(time) / total) * 100;
  const middles = long.map(([start, end]) => percent((start + end) / 2));
  const bars = spans.map((span): Bar => {
    const left = percent(span.from);
    const right = percent(span.to);
    const width = Math.max(right - left, MIN_WIDTH);
    const inside = middles.filter((middle) => middle > left && middle < right);
    return {
      step: span.step,
      row: rows.findIndex((row) => row.stage === span.step.stage_id),
      left: Math.min(left, 100 - width),
      width,
      wait: isWait(span.step),
      breaks: inside.map((middle) => ((middle - left) / width) * 100),
    };
  });
  return { rows, bars, breaks: middles, start: new Date(from), end: new Date(to) };
}
