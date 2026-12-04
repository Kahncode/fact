import { render } from "@testing-library/react";
import { expect, test } from "vitest";

import { PencilImage } from "@/components/pencil-image";
import { Sketch } from "@/components/sketches";
import { pencilMask } from "@/lib/pencil";
import { SKETCH_NAMES } from "@/lib/sketches";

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

test("a sketch is a decorative drawing of its name, sized by its class", () => {
  const { container } = render(<Sketch name="boat" className="h-40 w-60" />);

  const sketch = container.querySelector("[data-sketch]");
  expect(sketch).toHaveAttribute("data-sketch", "boat");
  expect(sketch).toHaveAttribute("aria-hidden", "true");
  expect(sketch).toHaveClass("h-40", "w-60");
  expect(sketch?.querySelector('[data-pencil="boat"]')).not.toBeNull();
});
