import { HandBlob } from "@/components/hand-drawn";
import { cn } from "@/lib/utils";

// The count badge (docs/web/design/DESIGN.md, Components): the hand-drawn amber blob (`badge-fill`) with a mono bold
// 12 px number in ink, 24 px high and as wide as its digits need (`3`, `12`, `99+`).

/** How a count reads in a badge: past 99 it is `99+`. */
function badgeCount(value: number): string {
  return value > 99 ? "99+" : String(value);
}

export function CountBadge({
  value,
  className,
  ...props
}: {
  value: number;
  className?: string;
  "data-testid"?: string;
}) {
  return (
    <span
      {...props}
      className={cn(
        "relative inline-grid h-6 min-w-6 place-items-center px-1.5 font-mono text-xs leading-none font-bold whitespace-nowrap text-ink",
        className,
      )}
    >
      <HandBlob />
      <span className="relative">{badgeCount(value)}</span>
    </span>
  );
}
