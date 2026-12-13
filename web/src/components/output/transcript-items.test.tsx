import { render } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";

import type { Highlight } from "@/components/output/transcript-highlight";
import { NumberedRow } from "@/components/output/transcript-items";

afterEach(() => vi.restoreAllMocks());

test("a highlighted row mounted again (back into the list's overscan) does not pull the view back", () => {
  const scroll = vi.spyOn(Element.prototype, "scrollIntoView");
  const move: Highlight = { tone: "match" };
  const row = (highlight: Highlight) => (
    <NumberedRow number={1} highlight={highlight}>
      text
    </NumberedRow>
  );

  render(row(move)).unmount();
  render(row(move)).unmount();
  expect(scroll).toHaveBeenCalledTimes(1);

  // a new move to the same row brings it back into view
  render(row({ tone: "match" }));
  expect(scroll).toHaveBeenCalledTimes(2);
});
