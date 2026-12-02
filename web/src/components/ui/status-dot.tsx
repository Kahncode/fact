import { STATUS_FILL, type Status } from "@/lib/status";
import { cn } from "@/lib/utils";

// A status dot (docs/web/design/DESIGN.md, Components): one of the round marks the design allows. Never the only
// carrier: pair it with its word or a tooltip.

const SIZES = { 8: "size-2", 10: "size-2.5", 12: "size-3" } as const;

export function StatusDot({
  status,
  size = 10,
  pulse = false,
  className,
}: {
  status: Status;
  size?: keyof typeof SIZES;
  /** It is going on now (a live stream, a running tool call). */
  pulse?: boolean;
  className?: string;
}) {
  return (
    <span
      aria-hidden="true"
      data-status={status}
      className={cn(
        "inline-block shrink-0 rounded-full",
        SIZES[size],
        STATUS_FILL[status],
        pulse && "animate-pulse",
        className,
      )}
    />
  );
}
