import { formatChange } from "@/lib/improve";
import { cn } from "@/lib/utils";

/**
 * A change between two medians: for the worse in `status-failed`, for the better in `status-passed`. A rise in cost or
 * time is worse (`better="lower"`, the default), a rise in the runs that succeeded better (`higher`); whether a score
 * should rise only its scorer knows, so it takes no colour (`unknown`).
 */
export function Change({
  fraction,
  better = "lower",
  children,
}: {
  fraction: number | undefined;
  better?: "lower" | "higher" | "unknown";
  /** What it says instead of the percentage (a difference from a median of 0). */
  children?: string;
}) {
  if (fraction === undefined) return null;
  const gain = better === "higher" ? fraction : -fraction;
  return (
    <span
      className={cn(
        "font-mono text-xs whitespace-nowrap",
        (better === "unknown" || Math.abs(gain) <= 0.005) && "text-muted-foreground",
        better !== "unknown" && gain < -0.005 && "text-status-failed",
        better !== "unknown" && gain > 0.005 && "text-status-passed",
      )}
    >
      {children ?? formatChange(fraction)}
    </span>
  );
}
