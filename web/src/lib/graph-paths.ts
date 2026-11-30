// The run graph's edge paths, as SVG path data. Forward edges leave and enter their nodes horizontally (strong
// tangents: the control points reach well out along the row, however short the edge), an edge wrapping to the next
// row runs through the gutter between rows with rounded corners, and a loop arcs above the stages it spans.

export interface Point {
  x: number;
  y: number;
}

const TANGENT = 0.6; // how far along each segment its control points reach, as a share of its width
const MIN_REACH = 36; // ... and at least this far, so a short or steep segment still leaves horizontally
const CORNER = 14;

const n = (value: number) => String(Math.round(value * 10) / 10);

/** A smooth path through a left-to-right polyline: each segment an S-curve leaving and entering horizontally. */
export function smoothPath(points: readonly Point[]): string {
  const [first, ...rest] = points;
  if (!first) return "";
  let path = `M ${n(first.x)} ${n(first.y)}`;
  let previous = first;
  for (const point of rest) {
    const reach = Math.max(Math.abs(point.x - previous.x) * TANGENT, MIN_REACH);
    path += ` C ${n(previous.x + reach)} ${n(previous.y)}, ${n(point.x - reach)} ${n(point.y)}, ${n(point.x)} ${n(point.y)}`;
    previous = point;
  }
  return path;
}

/** An orthogonal path through `points` with rounded corners (each turn a quarter curve of up to `CORNER`). */
export function roundedPath(points: readonly Point[]): string {
  const [first, ...rest] = points;
  if (!first) return "";
  let path = `M ${n(first.x)} ${n(first.y)}`;
  rest.forEach((corner, index) => {
    const before = index === 0 ? first : rest[index - 1];
    const after = rest[index + 1];
    if (!before || !after) {
      path += ` L ${n(corner.x)} ${n(corner.y)}`;
      return;
    }
    const inLength = Math.hypot(corner.x - before.x, corner.y - before.y);
    const outLength = Math.hypot(after.x - corner.x, after.y - corner.y);
    const radius = Math.min(CORNER, inLength / 2, outLength / 2);
    const enter = {
      x: corner.x - ((corner.x - before.x) / (inLength || 1)) * radius,
      y: corner.y - ((corner.y - before.y) / (inLength || 1)) * radius,
    };
    const leave = {
      x: corner.x + ((after.x - corner.x) / (outLength || 1)) * radius,
      y: corner.y + ((after.y - corner.y) / (outLength || 1)) * radius,
    };
    path += ` L ${n(enter.x)} ${n(enter.y)} Q ${n(corner.x)} ${n(corner.y)}, ${n(leave.x)} ${n(leave.y)}`;
  });
  return path;
}

/** A loop: from the top of its source up to `top` and down onto the top of its target. */
export function arcPath(source: Point, target: Point, top: number): string {
  return `M ${n(source.x)} ${n(source.y)} C ${n(source.x)} ${n(top)}, ${n(target.x)} ${n(top)}, ${n(target.x)} ${n(target.y)}`;
}
