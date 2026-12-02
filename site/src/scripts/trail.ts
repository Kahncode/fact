import { token } from "./pencil";

// The graphite trail behind the cursor (site/DESIGN.md, Cursor trail): a faint, short-lived pencil line on a fixed
// canvas over the page. Only for a mouse (off on touch devices) and never under prefers-reduced-motion.

const LIFE_MS = 650;
const ALPHA = 0.28;

interface Point {
  x: number;
  y: number;
  t: number;
}

export function startTrail(reduced: boolean) {
  const canvas = document.querySelector<HTMLCanvasElement>(".pencil-trail");
  const context = canvas?.getContext("2d");
  if (!canvas || !context) return;
  if (reduced || !matchMedia("(hover: hover) and (pointer: fine)").matches) {
    canvas.remove();
    return;
  }
  const colour = token("--graphite");
  const points: Point[] = [];
  let running = false;

  const resize = () => {
    const ratio = devicePixelRatio || 1;
    canvas.width = innerWidth * ratio;
    canvas.height = innerHeight * ratio;
    context.setTransform(ratio, 0, 0, ratio, 0, 0);
  };

  const frame = (now: number) => {
    while (points.length && now - (points[0]?.t ?? now) > LIFE_MS) points.shift();
    context.clearRect(0, 0, innerWidth, innerHeight);
    context.strokeStyle = colour;
    context.lineCap = "round";
    for (let i = 1; i < points.length; i++) {
      const a = points[i - 1];
      const b = points[i];
      if (!a || !b) continue;
      context.globalAlpha = ALPHA * (1 - (now - b.t) / LIFE_MS);
      context.lineWidth = 1.1 + ((i * 7) % 5) / 10;
      context.beginPath();
      context.moveTo(a.x, a.y);
      context.lineTo(b.x, b.y);
      context.stroke();
    }
    running = points.length > 0;
    if (running) requestAnimationFrame(frame);
    else context.clearRect(0, 0, innerWidth, innerHeight);
  };

  resize();
  addEventListener("resize", resize);
  addEventListener(
    "pointermove",
    (event) => {
      if (event.pointerType !== "mouse") return;
      points.push({ x: event.clientX, y: event.clientY, t: performance.now() });
      if (!running) {
        running = true;
        requestAnimationFrame(frame);
      }
    },
    { passive: true },
  );
}
