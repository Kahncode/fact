import { act, render, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";

import { ChatTitle } from "@/components/plan/chat-title";

// The chat's title is one line (docs/spec/ui-chats.md, Planning view). jsdom lays nothing out: its widths are stubbed.

afterEach(() => {
  vi.restoreAllMocks();
});

test("a cut title shows whole in a tooltip, by keyboard too", async () => {
  vi.spyOn(Element.prototype, "scrollWidth", "get").mockReturnValue(900);
  vi.spyOn(Element.prototype, "clientWidth", "get").mockReturnValue(300);
  render(<ChatTitle title="A very long first line" />);

  const heading = screen.getByRole("heading", { level: 1, name: "A very long first line" });
  act(() => {
    heading.querySelector<HTMLElement>("[tabindex]")?.focus();
  });
  expect(await screen.findByRole("tooltip")).toHaveTextContent("A very long first line");
});
