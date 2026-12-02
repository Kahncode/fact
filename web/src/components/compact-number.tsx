import { Tooltip, TooltipTarget } from "@/components/ui/tooltip";
import { formatCompact, formatCompactUsd, formatCount, formatUsd } from "@/lib/format";

// An aggregate figure in its compact form (docs/spec/11-ui-and-notifications.md, Compact numbers): `1.2K`, `$3.4M`,
// with the exact value in a tooltip that opens on hover and on keyboard focus. Below 1,000 (a cost below $1,000) the
// figure is already exact: no tooltip and no tab stop. Per-run views (the step panel, usage tables, the transcript)
// stay exact and never use it.

export function CompactNumber({
  value,
  usd = false,
  suffix = "",
}: {
  /** A count, or with `usd` an amount in dollars (the API's decimal string or a number). */
  value: number | string;
  usd?: boolean;
  /** Text after the figure and its exact value, such as `+` for a cost some steps did not report. */
  suffix?: string;
}) {
  const amount = Number(value);
  const shown = (usd ? formatCompactUsd(amount) : formatCompact(amount)) + suffix;
  const exact = (usd ? formatUsd(amount) : formatCount(amount)) + suffix;
  if (shown === exact) return <>{shown}</>;
  return (
    <Tooltip content={exact}>
      <TooltipTarget>{shown}</TooltipTarget>
    </Tooltip>
  );
}
