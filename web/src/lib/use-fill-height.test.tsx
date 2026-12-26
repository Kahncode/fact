import { render, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";

import { useFillHeight } from "@/lib/use-fill-height";

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

function Pane() {
  const [ref, height] = useFillHeight<HTMLElement>(0);
  return <main ref={ref} style={{ height }} />;
}

test("what appears above the pane resizes it before the page can paint", async () => {
  // jsdom lays nothing out: the pane stands 49 px lower once something is above it
  vi.spyOn(Element.prototype, "getBoundingClientRect").mockImplementation(function (this: Element) {
    return new DOMRect(0, this.previousElementSibling ? 49 : 0, 0, 0);
  });
  render(<Pane />);
  const pane = screen.getByRole("main");
  expect(pane.style.height).toBe(`${String(window.innerHeight)}px`);

  // as in a browser, where no `act` holds React's updates back
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", false);
  pane.before(document.createElement("aside"));
  await Promise.resolve(); // the observer's microtask; React's scheduler runs in a later task

  expect(pane.style.height).toBe(`${String(window.innerHeight - 49)}px`);
});
