// The run graph's edge paths, as SVG path data: straight stretches with rounded corners.

export interface Point {
  x: number;
  y: number;
}

const CORNER = 8;

const n = (value: number) => String(Math.round(value * 10) / 10);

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
