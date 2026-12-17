import rough from "roughjs";
import type { Options } from "roughjs/bin/core";

// The pencil's annotations (site/DESIGN.md, The pencil): a notebook doodle on the words marked `data-pencil="<doodle>"`
// (an underline, a double underline or emphasis ticks) and arrows from an element marked `data-pencil-arrow="<id>"` to that element. Each section
// (`data-pencil-section`) gets its own overlay; its strokes draw themselves (stroke-dashoffset) when it scrolls into
// view. They go beside or around text, never on data, tables, charts or the run graph (DESIGN.md, principle 2).

const NS = "http://www.w3.org/2000/svg";
const DRAWN = "pencil-drawn";

interface Box {
  x: number;
  y: number;
  w: number;
  h: number;
}

/** A token's value, read from the page so the strokes take the design's colours. */
export function token(name: string): string {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim() || "currentColor";
}

function style(): Options {
  return { stroke: token("--graphite"), strokeWidth: 2.2, roughness: 2, bowing: 0.8 };
}

/** Prepare a stroke to draw itself: hidden behind its own dash, uncovered when its section is drawn. */
function prepare(node: SVGElement, delay: number, reduced: boolean, drawn: boolean) {
  for (const path of node.querySelectorAll("path")) {
    const length = path.getTotalLength();
    path.style.strokeDasharray = String(length);
    path.style.strokeDashoffset = reduced || drawn ? "0" : String(length);
    if (!reduced) {
      const seconds = Math.min(1.6, 0.4 + length / 500);
      path.style.transition = `stroke-dashoffset ${String(seconds)}s ${String(delay)}s ease-out`;
    }
  }
}

/** A curved arrow from `from` to `to`, with its head: up from the top of `from` when `to` is above it, else across. */
function arrowPath(from: Box, to: Box, bend: number): [string, string] {
  let x0: number, y0: number, x1: number, y1: number, cx: number, cy: number;
  if (to.y + to.h < from.y) {
    [x0, y0] = [from.x + from.w * 0.35, from.y - 4];
    [x1, y1] = [to.x + to.w * 0.3, to.y + to.h + 6];
    [cx, cy] = [(x0 + x1) / 2 - 30, (y0 + y1) / 2];
  } else {
    [x0, y0] = [from.x + from.w + 3, from.y + from.h / 2];
    [x1, y1] = [to.x - 5, to.y + to.h / 2];
    [cx, cy] = [(x0 + x1) / 2, (y0 + y1) / 2 + bend];
  }
  const angle = Math.atan2(y1 - cy, x1 - cx);
  const size = Math.min(16, Math.hypot(x1 - x0, y1 - y0) * 0.6); // a short arrow has a small head
  const head = (turn: number) =>
    `${String(x1 - size * Math.cos(angle + turn))} ${String(y1 - size * Math.sin(angle + turn))}`;
  return [
    `M${String(x0)} ${String(y0)}Q${String(cx)} ${String(cy)} ${String(x1)} ${String(y1)}`,
    `M${head(0.5)}L${String(x1)} ${String(y1)}L${head(-0.5)}`,
  ];
}

/** A pen stroke under a box, `at` (a share of its height) down, a little past its ends, rising slightly as a hand does. */
function underPath(r: Box, at: number, inset: number): string {
  const y = r.y + r.h * at;
  return `M${String(r.x - 4 + inset)} ${String(y + 2)}L${String(r.x + r.w + 6 - inset)} ${String(y - 2)}`;
}

/** Three short emphasis ticks off a box's right end, below the line above, the marks a hand draws beside what matters. */
function ticksPath(r: Box): string {
  const [x, y] = [r.x + r.w + 2, r.y + r.h * 0.45];
  return [-0.65, -0.1, 0.45]
    .map((angle, i) => {
      const [from, to] = [8, 26 + (i % 2) * 6];
      const [c, s] = [Math.cos(angle), Math.sin(angle)];
      return `M${String(x + from * c)} ${String(y + from * s)}L${String(x + to * c)} ${String(y + to * s)}`;
    })
    .join("");
}

/** Each doodle's strokes for a box: the paths and the colour they take. */
const DOODLES: Record<string, (r: Box) => { paths: string[]; color: string }> = {
  underline: (r) => ({ paths: [underPath(r, 0.95, 0)], color: "--sage" }),
  double: (r) => ({ paths: [underPath(r, 0.9, 0), underPath(r, 1.14, 14)], color: "--sage" }),
  ticks: (r) => ({ paths: [ticksPath(r)], color: "--graphite" }),
};

/** An element's box in its section's coordinates; `null` when it is not shown (the hero's right side on a phone). */
function boxIn(element: Element, section: DOMRect): Box | null {
  const r = element.getBoundingClientRect();
  if (r.width === 0 && r.height === 0) return null;
  return { x: r.left - section.left, y: r.top - section.top, w: r.width, h: r.height };
}

/** The last line of a marked text in its section's coordinates: where a title wraps, only that line is underlined. */
function lastLineIn(element: Element, section: DOMRect): Box | null {
  const box = boxIn(element, section);
  if (!box) return null;
  const range = document.createRange();
  range.selectNodeContents(element);
  const lines = [...range.getClientRects()].filter((r) => r.width > 1);
  const last = lines.at(-1);
  const height = parseFloat(getComputedStyle(element).lineHeight);
  if (!last || !height || box.h < height * 1.5) return box;
  return { x: last.left - section.left, y: box.y + box.h - height, w: last.width, h: height };
}

function annotate(section: HTMLElement, reduced: boolean) {
  const bounds = section.getBoundingClientRect();
  const svg = document.createElementNS(NS, "svg");
  svg.setAttribute("class", "pencil-overlay");
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("viewBox", `0 0 ${String(bounds.width)} ${String(bounds.height)}`);
  const group = document.createElementNS(NS, "g");
  group.setAttribute("filter", "url(#pencil-grain)");
  svg.append(group);
  section.append(svg);
  const pen = rough.svg(svg);
  const base = style();
  const drawn = section.classList.contains(DRAWN);
  const add = (node: SVGElement, delay: number) => {
    group.append(node);
    prepare(node, delay, reduced, drawn);
  };

  for (const word of section.querySelectorAll<HTMLElement>("[data-pencil]")) {
    const doodle = DOODLES[word.dataset.pencil ?? ""];
    const r = lastLineIn(word, bounds);
    if (!doodle || !r) continue;
    const { paths, color } = doodle(r);
    const ink = {
      ...base,
      roughness: 0.7,
      bowing: 1,
      stroke: token(color),
      strokeWidth: 3.2,
      disableMultiStroke: true,
    };
    paths.forEach((d, i) => {
      add(pen.path(d, ink), 0.2 + i * 0.35);
    });
  }
  section.querySelectorAll<HTMLElement>("[data-pencil-arrow]").forEach((source, i) => {
    const target = document.getElementById(source.dataset.pencilArrow ?? "");
    const from = boxIn(source, bounds);
    const to = target && boxIn(target, bounds);
    if (!from || !to) return;
    const [line, head] = arrowPath(from, to, Number(source.dataset.pencilBend ?? -30));
    const delay = 0.8 + i * 0.5;
    // the hand's wobble is in pixels: over a short gap it would scribble the arrow out, so one steadier stroke
    const short = to.x - from.x - from.w < 70;
    const hand = short ? { ...base, roughness: 0.5, disableMultiStroke: true } : base;
    add(pen.path(line, short ? hand : { ...base, roughness: 1.6 }), delay);
    add(pen.path(head, short ? hand : { ...base, roughness: 1.2 }), delay + 0.5);
  });
}

/** Draw (or redraw, after a resize) every section's annotations. */
export function drawAnnotations(reduced: boolean) {
  for (const old of document.querySelectorAll(".pencil-overlay")) old.remove();
  for (const section of document.querySelectorAll<HTMLElement>("[data-pencil-section]")) {
    annotate(section, reduced);
  }
}

/** Uncover a section's strokes once a fifth of it is in view. */
export function watchSections(reduced: boolean) {
  const sections = document.querySelectorAll<HTMLElement>("[data-pencil-section]");
  if (reduced) {
    for (const section of sections) section.classList.add(DRAWN);
    return;
  }
  const observer = new IntersectionObserver(
    (entries) => {
      for (const entry of entries) {
        if (!entry.isIntersecting) continue;
        const section = entry.target as HTMLElement;
        section.classList.add(DRAWN);
        for (const path of section.querySelectorAll<SVGPathElement>(".pencil-overlay path")) {
          path.style.strokeDashoffset = "0";
        }
        observer.unobserve(section);
      }
    },
    { threshold: 0.2 },
  );
  for (const section of sections) observer.observe(section);
}
