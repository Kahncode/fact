import type { CSSProperties } from "react";

import type { Schemas } from "@/api/client";
import { formatDuration, formatExact } from "@/lib/format";
import { stepState, stepTone } from "@/lib/run-status";
import { layoutTimeline, type Bar } from "@/lib/timeline";
import { cn } from "@/lib/utils";

type Run = Schemas["RunDetail"];
type Step = Schemas["StepOut"];

// Every step attempt in order (docs/spec/11-ui-and-notifications.md, Pages, refined: Run detail): one row per stage
// in the graph's order, each attempt a bar on its stage's row, waits hatched, long waits shortened with a break mark.

const HATCH: CSSProperties = {
  backgroundImage:
    "repeating-linear-gradient(135deg, transparent 0 4px, color-mix(in oklch, var(--paper-raised) 70%, transparent) 4px 7px)",
};

const clock = new Intl.DateTimeFormat(undefined, { timeStyle: "short" });

function times(step: Step, now: Date): string {
  const start = step.started_at ?? step.queued_at;
  if (!start) return "not started";
  const from = new Date(start);
  const to = step.ended_at ? new Date(step.ended_at) : null;
  const length = formatDuration(((to ?? now).getTime() - from.getTime()) / 1000);
  return `${clock.format(from)}–${to ? clock.format(to) : "now"} (${length})`;
}

/** "Implement, attempt 2: 10:01–10:05 (4m 00s), Passed": what hovering a bar shows. */
function barText(label: string, step: Step, now: Date): string {
  return `${label}, attempt ${String(step.attempt)}: ${times(step, now)}, ${stepState(step)}`;
}

function TimelineBar({
  bar,
  label,
  now,
  selected,
  onSelect,
}: {
  bar: Bar;
  label: string;
  now: Date;
  selected: boolean;
  onSelect: (step: Step) => void;
}) {
  const text = barText(label, bar.step, now);
  return (
    <button
      type="button"
      aria-label={text}
      aria-pressed={selected}
      title={text}
      data-attempt={bar.step.attempt}
      onClick={() => {
        onSelect(bar.step);
      }}
      className={cn(
        "absolute inset-y-1 overflow-hidden rounded-sm hover:brightness-110 focus-visible:ring-[3px] focus-visible:ring-ring/50",
        stepTone(bar.step),
        selected && "ring-2 ring-ink",
      )}
      style={{
        left: `${String(bar.left)}%`,
        width: `${String(bar.width)}%`,
        ...(bar.wait ? HATCH : {}),
      }}
    >
      {bar.breaks.map((at) => (
        <span
          key={at}
          aria-hidden="true"
          className="absolute inset-y-0 w-1.5 -skew-x-12 bg-background"
          style={{ left: `${String(at)}%` }}
        />
      ))}
    </button>
  );
}

function Axis({ start, end, breaks }: { start: Date; end: Date; breaks: number[] }) {
  return (
    <div className="relative ml-40 h-5 text-xs text-muted-foreground">
      <time dateTime={start.toISOString()} title={formatExact(start)} className="absolute left-0">
        {clock.format(start)}
      </time>
      {breaks.map((at) => (
        <span
          key={at}
          aria-hidden="true"
          className="absolute -translate-x-1/2"
          style={{ left: `${String(at)}%` }}
        >
          ≈
        </span>
      ))}
      <time dateTime={end.toISOString()} title={formatExact(end)} className="absolute right-0">
        {clock.format(end)}
      </time>
    </div>
  );
}

export function RunTimeline({
  run,
  now,
  selected,
  onSelect,
}: {
  run: Run;
  now: Date;
  selected: string | undefined;
  onSelect: (step: Step) => void;
}) {
  const timeline = layoutTimeline(run.manifest, run.steps, now);
  if (timeline.rows.length === 0) {
    return <p className="text-sm text-muted-foreground">No steps yet.</p>;
  }
  return (
    <section aria-label="Timeline" className="flex flex-col gap-1 overflow-x-auto">
      <div className="min-w-[40rem]">
        {timeline.rows.map((row, index) => (
          <div
            key={row.stage}
            data-stage={row.stage}
            className="flex h-8 items-stretch border-b border-dashed"
          >
            <span className="w-40 shrink-0 truncate py-1.5 pr-2 text-sm" title={row.stage}>
              {row.label}
            </span>
            <div role="group" aria-label={row.label} className="relative flex-1">
              {timeline.bars
                .filter((bar) => bar.row === index)
                .map((bar) => (
                  <TimelineBar
                    key={bar.step.id}
                    bar={bar}
                    label={row.label}
                    now={now}
                    selected={bar.step.id === selected}
                    onSelect={onSelect}
                  />
                ))}
            </div>
          </div>
        ))}
        {timeline.start && timeline.end && (
          <Axis start={timeline.start} end={timeline.end} breaks={timeline.breaks} />
        )}
      </div>
    </section>
  );
}
