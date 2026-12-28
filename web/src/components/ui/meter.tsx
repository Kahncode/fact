// How much of a limit is used (docs/design/components.md, Meter): a thin bar under the words that say it.

/** `share` of the limit used, 0 to 1 (more fills the bar), in `status-failed` once `reached`. */
export function Meter({
  label,
  share,
  reached = false,
}: {
  label: string;
  share: number;
  reached?: boolean;
}) {
  const percent = Math.round(Math.min(Math.max(share, 0), 1) * 100);
  return (
    <div
      role="meter"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={percent}
      className="h-1.5 max-w-80 overflow-hidden rounded-full bg-paper-sunken"
    >
      <div
        className={reached ? "h-full bg-status-failed" : "h-full bg-sage"}
        style={{ width: `${String(percent)}%` }}
      />
    </div>
  );
}
