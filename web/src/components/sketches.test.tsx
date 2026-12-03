import { render } from "@testing-library/react";
import { expect, test } from "vitest";

import { Sketch } from "@/components/sketches";
import { SKETCH_NAMES, SKETCH_WIDTHS, sketchSrc } from "@/lib/sketches";

// The files under `web/public/` the app serves at `/`, listed at build time (never imported).
const PUBLIC_SKETCHES = new Set(
  Object.keys(import.meta.glob("/public/brand/sketches/*.webp")).map((path) =>
    path.replace(/^\/public/, ""),
  ),
);

test.each(SKETCH_NAMES)("the %s sketch's image exists at every width", (name) => {
  for (const width of SKETCH_WIDTHS) {
    expect(PUBLIC_SKETCHES).toContain(sketchSrc(name, width));
  }
});

test("a sketch is a decorative image of its name, sized by its class", () => {
  const { container } = render(<Sketch name="boat" className="h-40 w-60" />);

  const image = container.querySelector("img");
  expect(image).toHaveAttribute("data-sketch", "boat");
  expect(image).toHaveAttribute("alt", "");
  expect(image).toHaveAttribute("src", "/brand/sketches/boat-480.webp");
  expect(image).toHaveClass("h-40", "w-60");
});
