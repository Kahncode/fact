// A line of a few values in a table cell (docs/web/design/DESIGN.md, Charts): a benchmark task's cost over its points,
// one 1.5 px `sage-ink` stroke as Insights draws a cost, scaled to its own range, no axis; `label` names its values.

const WIDTH = 96;
const HEIGHT = 24;
const PAD = 3;

export function Sparkline({ values, label }: { values: readonly number[]; label: string }) {
  if (values.length === 0) return <span className="text-muted-foreground">—</span>;
  const low = Math.min(...values);
  const span = Math.max(...values) - low || 1;
  const x = (index: number) =>
    values.length === 1 ? WIDTH / 2 : PAD + (index / (values.length - 1)) * (WIDTH - 2 * PAD);
  const y = (value: number) => HEIGHT - PAD - ((value - low) / span) * (HEIGHT - 2 * PAD);
  const points = values.map((value, index) => `${String(x(index))},${String(y(value))}`);
  return (
    <svg
      role="img"
      aria-label={label}
      viewBox={`0 0 ${String(WIDTH)} ${String(HEIGHT)}`}
      className="h-6 w-24"
    >
      <polyline
        points={points.join(" ")}
        fill="none"
        className="stroke-sage-ink"
        strokeWidth={1.5}
        strokeLinejoin="round"
        strokeLinecap="round"
      />
    </svg>
  );
}
