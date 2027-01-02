import type { ProjectActivity } from "@/components/projects/summary";
import { cn } from "@/lib/utils";

// A project's change sets merged per day over the last 7 days, as a row of small bars: whether work lands, at a glance. The
// numbers are said beside it in words; the bars are decoration.

export function MergedLine({
  days,
  className,
}: {
  days: ProjectActivity["merged_days"];
  className?: string;
}) {
  const peak = Math.max(1, ...days.map((day) => day.change_sets));
  return (
    <span aria-hidden="true" className={cn("inline-flex h-4 items-end gap-0.5", className)}>
      {days.map((day) => (
        <span
          key={day.day}
          className={day.change_sets ? "w-1 bg-sage" : "w-1 bg-line"}
          style={{
            height: day.change_sets
              ? `${String(Math.max(20, (day.change_sets / peak) * 100))}%`
              : "2px",
          }}
        />
      ))}
    </span>
  );
}
