import { render } from "@testing-library/react";
import { expect, test } from "vitest";

import { PencilImage } from "@/components/pencil-image";
import { Sketch } from "@/components/sketches";
import { pencilMask } from "@/lib/pencil";
import { SKETCH_ASPECTS, SKETCH_NAMES } from "@/lib/sketches";

// The files under `web/public/` the app serves at `/`, listed at build time (never imported).
const PUBLIC_MASKS = new Set(
  Object.keys(import.meta.glob("/public/brand/pencil/*.webp")).map((path) =>
    path.replace(/^\/public/, ""),
  ),
);

test.each(["logomark", ...SKETCH_NAMES] as const)("the %s image has both its masks", (name) => {
  expect(PUBLIC_MASKS).toContain(pencilMask(name, "line"));
  expect(PUBLIC_MASKS).toContain(pencilMask(name, "accent"));
});

test("a pencil image with alt text is an image of that name; without, it is hidden", () => {
  const { getByRole, container } = render(
    <>
      <PencilImage name="logomark" alt="fact" />
      <PencilImage name="boat" />
    </>,
  );

  expect(getByRole("img", { name: "fact" })).toHaveAttribute("data-pencil", "logomark");
  expect(container.querySelector('[data-pencil="boat"]')).toHaveAttribute("aria-hidden", "true");
});

// A box's width and height as multiples of its side (`calc(var(--sketch-side) * n)`, `/ n`).
function sides(box: Element | null): { width: number; height: number } {
  const style = (box as HTMLElement | null)?.style;
  const factor = (value: string | undefined) => Number(/[*/] ([\d.]+)\)/.exec(value ?? "")?.[1]);
  return { width: factor(style?.width), height: 1 / factor(style?.height) };
}

test("a sketch is a decorative drawing of its name, in a box of its aspect, every sketch the same area", () => {
  const { container } = render(
    <>
      <Sketch name="boat" size="page" />
      <Sketch name="signpost" size="page" />
    </>,
  );

  const boat = container.querySelector('[data-sketch="boat"]');
  const signpost = container.querySelector('[data-sketch="signpost"]');
  expect(boat).toHaveAttribute("aria-hidden", "true");
  expect(boat?.querySelector('[data-pencil="boat"]')).not.toBeNull();
  for (const [box, name] of [
    [boat, "boat"],
    [signpost, "signpost"],
  ] as const) {
    const { width, height } = sides(box);
    expect(width / height).toBeCloseTo(SKETCH_ASPECTS[name], 2);
    expect(width * height).toBeCloseTo(1, 2);
  }
});

// Each sketch's line mask, inlined at build time as a data URL (never served from the app).
const LINE_MASKS = import.meta.glob<string>("/public/brand/pencil/*-line.webp", {
  query: "?inline",
  import: "default",
  eager: true,
});

// A lossless WebP's width over its height, from its VP8L header (14 bits each, minus one).
function webpAspect(dataUrl: string): number {
  const bytes = Uint8Array.from(atob(dataUrl.split(",")[1] ?? ""), (char) => char.charCodeAt(0));
  const view = new DataView(bytes.buffer);
  expect(String.fromCharCode(...bytes.slice(12, 16))).toBe("VP8L");
  const bits = view.getUint32(21, true);
  return ((bits & 0x3fff) + 1) / (((bits >>> 14) & 0x3fff) + 1);
}

test.each(SKETCH_NAMES)("the %s sketch's aspect is its masks'", (name) => {
  const mask = LINE_MASKS[`/public${pencilMask(name, "line")}`];

  expect(mask).toBeDefined();
  expect(SKETCH_ASPECTS[name]).toBeCloseTo(webpAspect(mask ?? ""), 1);
});
