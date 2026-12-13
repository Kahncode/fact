// A line of a few values in a table cell (docs/web/design/DESIGN.md, Charts): a benchmark task's cost over its points,
// in `sage-ink` as Insights draws a cost, scaled to its own range, the last value dotted. Decorative: its row's figures carry the numbers.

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
  const last = values.length - 1;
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
        strokeWidth={2}
        strokeLinejoin="round"
        strokeLinecap="round"
      />
      <circle cx={x(last)} cy={y(values[last] ?? 0)} r={2.5} className="fill-sage-ink" />
    </svg>
  );
}
