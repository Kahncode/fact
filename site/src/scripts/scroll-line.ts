import rough from "roughjs";
import { token } from "./pencil";

// The scroll-drawn pencil line joining the sections (site/DESIGN.md, Scroll line): one faint line down the left
// margin, from under the hero to the last section, that lengthens as the page scrolls. It lives in the margin, so it
// never crosses the copy or the data, and it is left out where the margin is too narrow for it. Under
// prefers-reduced-motion it shows finished.

const NS = "http://www.w3.org/2000/svg";
const CONTENT = 1160;
const MARGIN = 72;
const SAMPLES = 240;

let onScroll: (() => void) | undefined;

/** A gentle wobble down the margin, with a small swing towards the content at each section's top. */
function points(
  x: number,
  sections: HTMLElement[],
  top: number,
  bottom: number,
): [number, number][] {
  const out: [number, number][] = [[x, top]];
  let y = top;
  let k = 0;
  const starts = sections.map((section) => section.offsetTop + 56);
  while (y < bottom) {
    y = Math.min(bottom, y + 150);
    const swing = starts.some((start) => Math.abs(start - y) < 75) ? 14 : 0;
    out.push([x + Math.sin(k * 1.3) * 7 + swing, y]);
    k += 1;
  }
  return out;
}

/** Draw (or redraw, after a resize) the line, and follow the scroll. */
export function drawScrollLine(reduced: boolean) {
  document.querySelector(".pencil-scroll-line")?.remove();
  if (onScroll) removeEventListener("scroll", onScroll);
  const main = document.querySelector("main");
  const sections = [...document.querySelectorAll<HTMLElement>("main > section")];
  const first = sections[0];
  const last = sections.at(-1);
  const margin = (document.documentElement.clientWidth - CONTENT) / 2;
  if (!main || !first || !last || margin < MARGIN) return;

  const svg = document.createElementNS(NS, "svg");
  svg.setAttribute("class", "pencil-overlay pencil-scroll-line");
  svg.setAttribute("aria-hidden", "true");
  main.append(svg);
  const top = first.offsetTop + first.offsetHeight - 40;
  const bottom = last.offsetTop + last.offsetHeight / 2;
  const curve = rough.svg(svg).curve(points(margin / 2, sections.slice(1), top, bottom), {
    stroke: token("--graphite"),
    strokeWidth: 1.4,
    roughness: 1.2,
    disableMultiStroke: true,
  });
  curve.setAttribute("filter", "url(#pencil-grain)");
  curve.setAttribute("opacity", "0.55");
  svg.append(curve);
  const path = curve.querySelector("path");
  if (!path) return;
  const length = path.getTotalLength();
  path.style.strokeDasharray = String(length);
  path.style.strokeDashoffset = "0";
  if (reduced) return;

  // the path's height at evenly spaced lengths, to find how much of it lies above a given point of the page
  const heights = Array.from(
    { length: SAMPLES + 1 },
    (_, i) => path.getPointAtLength((i / SAMPLES) * length).y,
  );
  const update = () => {
    const reach = scrollY + innerHeight * 0.7 - main.offsetTop;
    const drawn = heights.findIndex((y) => y > reach);
    const fraction = drawn < 0 ? 1 : drawn / SAMPLES;
    path.style.strokeDashoffset = String(length * (1 - fraction));
  };
  let queued = false;
  onScroll = () => {
    if (queued) return;
    queued = true;
    requestAnimationFrame(() => {
      queued = false;
      update();
    });
  };
  addEventListener("scroll", onScroll, { passive: true });
  update();
}
