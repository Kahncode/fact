import type { ProjectActivity } from "@/components/projects/summary";
import { cn } from "@/lib/utils";

// A project's PRs merged per day over the last 7 days, as a row of small bars: whether work lands, at a glance. The
// numbers are said beside it in words; the bars are decoration.

export function MergedLine({
  days,
  className,
}: {
  days: ProjectActivity["merged_days"];
  className?: string;
}) {
  const peak = Math.max(1, ...days.map((day) => day.prs));
  return (
    <span aria-hidden="true" className={cn("inline-flex h-4 items-end gap-0.5", className)}>
      {days.map((day) => (
        <span
          key={day.day}
          className={cn("w-1 rounded-[1px]", day.prs ? "bg-sage" : "bg-line")}
          style={{ height: day.prs ? `${String(Math.max(20, (day.prs / peak) * 100))}%` : "2px" }}
        />
      ))}
    </span>
  );
}
