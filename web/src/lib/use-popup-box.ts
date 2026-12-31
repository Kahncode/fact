import { useState, useSyncExternalStore } from "react";

// Where the chat over the page (`ChatPopup`) is and how large: moved and resized by hand, kept whole inside the window
// as that resizes, and remembered in this browser for every chat and tab.

/** Its place in the window, in px. */
export interface Box {
  left: number;
  top: number;
  width: number;
  height: number;
}

export interface WindowSize {
  width: number;
  height: number;
}

/** What is remembered: the box as the person left it, from the window's right edge, where it opens. */
export interface KeptBox extends Omit<Box, "left"> {
  right: number;
}

/** The edges a drag moves: -1 the left or top one, 1 the right or bottom one, 0 neither. */
export interface Edges {
  x: -1 | 0 | 1;
  y: -1 | 0 | 1;
}

export const POPUP_BOX_KEY = "fact:chat-popup-box";
export const MARGIN_PX = 8; // always left between it and the window's edges
export const MIN_WIDTH_PX = 360;
export const MIN_HEIGHT_PX = 400;
export const MAX_WIDTH_PX = 960; // its chat has the narrow layout, made for less than 1024 px

const within = (value: number, min: number, max: number) => Math.min(Math.max(value, min), max);

/** Until it is moved or resized: under the tab row, at the right, shorter on a short window. */
function openingBox(size: WindowSize): KeptBox {
  return { right: 20, top: 104, width: 400, height: Math.min(600, size.height - 124) };
}

/** The remembered box, whole inside a window that may be smaller than the one it was left in. */
export function fitBox(kept: KeptBox, size: WindowSize): Box {
  const room = { width: size.width - 2 * MARGIN_PX, height: size.height - 2 * MARGIN_PX };
  const width = Math.min(within(kept.width, MIN_WIDTH_PX, MAX_WIDTH_PX), room.width);
  const height = Math.min(Math.max(kept.height, MIN_HEIGHT_PX), room.height);
  return moveBox(
    { left: size.width - kept.right - width, top: kept.top, width, height },
    0,
    0,
    size,
  );
}

export function moveBox(box: Box, dx: number, dy: number, size: WindowSize): Box {
  return {
    ...box,
    left: within(box.left + dx, MARGIN_PX, size.width - MARGIN_PX - box.width),
    top: within(box.top + dy, MARGIN_PX, size.height - MARGIN_PX - box.height),
  };
}

/** One side of the box resized from its start (-1) or its end (1): the other end stays where it is. */
function resizeSide(
  { start, length }: { start: number; length: number },
  edge: -1 | 0 | 1,
  by: number,
  { min, max, windowLength }: { min: number; max: number; windowLength: number },
) {
  if (edge === 0) return { start, length };
  const end = start + length;
  const room = edge === 1 ? windowLength - MARGIN_PX - start : end - MARGIN_PX;
  const next = Math.min(within(length + edge * by, min, max), room);
  return { start: edge === 1 ? start : end - next, length: next };
}

export function resizeBox(box: Box, edges: Edges, dx: number, dy: number, size: WindowSize): Box {
  const x = resizeSide({ start: box.left, length: box.width }, edges.x, dx, {
    min: MIN_WIDTH_PX,
    max: MAX_WIDTH_PX,
    windowLength: size.width,
  });
  const y = resizeSide({ start: box.top, length: box.height }, edges.y, dy, {
    min: MIN_HEIGHT_PX,
    max: Infinity,
    windowLength: size.height,
  });
  return { left: x.start, top: y.start, width: x.length, height: y.length };
}

function stored(): KeptBox | undefined {
  try {
    const kept = JSON.parse(localStorage.getItem(POPUP_BOX_KEY) ?? "null") as KeptBox | null;
    if (!kept) return undefined;
    const { right, top, width, height } = kept;
    return [right, top, width, height].every(Number.isFinite) ? kept : undefined;
  } catch {
    return undefined;
  }
}

function store(kept: KeptBox) {
  try {
    localStorage.setItem(POPUP_BOX_KEY, JSON.stringify(kept));
  } catch {
    // no storage (a private window): the box lasts for this page only
  }
}

function onResize(onChange: () => void) {
  window.addEventListener("resize", onChange);
  const scrollbar = new ResizeObserver(onChange); // it comes and goes with the page, and resizes no window
  scrollbar.observe(document.documentElement);
  return () => {
    window.removeEventListener("resize", onChange);
    scrollbar.disconnect();
  };
}

/** The window's width beside the page's scrollbar; jsdom lays nothing out, so has only the window's. */
const pageWidth = () => document.documentElement.clientWidth || window.innerWidth;

/** The popup's box, the window it is in, and how to place it; `save` remembers it. */
export function usePopupBox() {
  const width = useSyncExternalStore(onResize, pageWidth);
  const height = useSyncExternalStore(onResize, () => window.innerHeight);
  const size: WindowSize = { width, height };
  const [kept, setKept] = useState(stored);
  return {
    box: fitBox(kept ?? openingBox(size), size),
    size,
    place: ({ left, ...rest }: Box, save: boolean) => {
      const next = { ...rest, right: width - left - rest.width };
      setKept(next);
      if (save) store(next);
    },
  };
}
