// The picked workflow version's days under a per-day chart's axis (docs/spec/11-ui-and-notifications.md, Workflow
// dashboard): a short bar under each of its days, in full colour, while the chart fades the other days.

/** Whether a day is one of the picked version's; undefined with every version shown. */
export type Highlight = ((day: string) => boolean) | undefined;

/** The picked version's days, marked under the axis; the bars of the other days fade. */
export function DayMarks({
  days,
  highlight,
}: {
  days: readonly { day: string }[];
  highlight: Highlight;
}) {
  if (!highlight) return null;
  return (
    <div aria-hidden="true" className="relative mt-1 h-[3px]">
      {days.map(
        (day, index) =>
          highlight(day.day) && (
            <span
              key={day.day}
              className="absolute inset-y-0 rounded-full bg-sage-ink"
              style={{
                left: `calc(${String((index / days.length) * 100)}% + 1px)`,
                width: `calc(${String(100 / days.length)}% - 2px)`,
              }}
            />
          ),
      )}
    </div>
  );
}
