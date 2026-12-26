import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";

import { Callout } from "@/components/ui/callout";

// A page banner's one line (docs/design/components-product.md, Page banners): a cut text is a button that shows it
// whole. jsdom lays nothing out: the text's widths are stubbed.

function widths(scroll: number, client: number) {
  vi.spyOn(Element.prototype, "scrollWidth", "get").mockReturnValue(scroll);
  vi.spyOn(Element.prototype, "clientWidth", "get").mockReturnValue(client);
}

afterEach(() => {
  vi.restoreAllMocks();
});

function banner() {
  return render(
    <Callout banner actions={<button type="button">Resume</button>}>
      A long line naming <a href="#file">the file</a>
    </Callout>,
  );
}

test("a cut text is a button: pressed, by pointer or keyboard, it shows whole and then cuts back", () => {
  widths(500, 100);
  banner();
  const text = screen.getByRole("button", { name: /A long line/ });
  expect(text).toHaveAttribute("aria-expanded", "false");

  fireEvent.click(text);
  expect(text).toHaveAttribute("aria-expanded", "true");
  fireEvent.keyDown(text, { key: "Enter" });
  expect(text).toHaveAttribute("aria-expanded", "false");
  fireEvent.keyDown(text, { key: " " });
  expect(text).toHaveAttribute("aria-expanded", "true");
});

test("a link inside a cut text opens its page and shows nothing more", () => {
  widths(500, 100);
  banner();
  fireEvent.click(screen.getByText("the file"));
  expect(screen.getByRole("button", { name: /A long line/ })).toHaveAttribute(
    "aria-expanded",
    "false",
  );
});

test("a text that fits is no button", () => {
  widths(100, 100);
  banner();
  expect(screen.getAllByRole("button").map((button) => button.textContent)).toEqual(["Resume"]);
});
