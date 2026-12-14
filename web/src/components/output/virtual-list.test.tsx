import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import { VirtualList } from "@/components/output/virtual-list";

// jsdom does not lay out: the list is 200px high, each row 20px, and scrolling the list moves its scrollTop.
const LIST_PX = 200;
const ROW_PX = 20;
// eslint-disable-next-line @typescript-eslint/unbound-method -- put back as it was
const scrollTo = Element.prototype.scrollTo;

beforeEach(() => {
  // virtual-core resets its scrolling state on a 150ms timer it never clears on unmount: a real one could fire
  // after the file's jsdom is gone (`window is not defined`), so the tests run on fake ones, cleared after each
  vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
  vi.spyOn(HTMLElement.prototype, "offsetHeight", "get").mockImplementation(function (
    this: HTMLElement,
  ) {
    return this.getAttribute("role") === "list" ? LIST_PX : ROW_PX;
  });
  vi.spyOn(HTMLElement.prototype, "clientHeight", "get").mockImplementation(function (
    this: HTMLElement,
  ) {
    return this.getAttribute("role") === "list" ? LIST_PX : 0;
  });
  // the rows' full height, which the list sets on its content
  vi.spyOn(HTMLElement.prototype, "scrollHeight", "get").mockImplementation(function (
    this: HTMLElement,
  ) {
    const content = this.firstElementChild;
    if (this.getAttribute("role") !== "list" || !(content instanceof HTMLElement)) return 0;
    return Number.parseFloat(content.style.height);
  });
  Element.prototype.scrollTo = function (this: Element, options?: ScrollToOptions | number) {
    if (typeof options !== "object") return;
    this.scrollTop = Math.max(0, Math.min(options.top ?? 0, this.scrollHeight - this.clientHeight));
    this.dispatchEvent(new Event("scroll"));
  };
});

afterEach(() => {
  cleanup();
  vi.clearAllTimers();
  vi.useRealTimers();
  vi.restoreAllMocks();
  Element.prototype.scrollTo = scrollTo;
});

function List({ count, ended = false }: { count: number; ended?: boolean }) {
  return (
    <VirtualList
      label="Log lines"
      count={count}
      estimate={ROW_PX}
      ended={ended}
      renderRow={(index) => `line ${String(index + 1)}`}
    />
  );
}

const list = () => screen.getByRole("list", { name: "Log lines" });
const bottom = () => list().scrollHeight - list().clientHeight;

function scrollUp() {
  const element = list();
  element.scrollTop = 0;
  fireEvent.scroll(element);
}

test("at the bottom, a new row scrolls into view", () => {
  const { rerender } = render(<List count={30} />);
  expect(list().scrollTop).toBe(30 * ROW_PX - LIST_PX);

  rerender(<List count={31} />);
  expect(list().scrollTop).toBe(31 * ROW_PX - LIST_PX);
  expect(screen.getByText("line 31")).toBeInTheDocument();
  expect(screen.queryByRole("button")).not.toBeInTheDocument();
});

test("scrolled up, new rows leave the view where it is and are counted, and the button follows again", () => {
  const { rerender } = render(<List count={30} />);
  scrollUp();
  for (const count of [31, 32, 33]) rerender(<List count={count} />);

  expect(list().scrollTop).toBe(0);
  const latest = screen.getByRole("button", { name: "3 new" });

  fireEvent.click(latest);
  expect(list().scrollTop).toBe(bottom());
  expect(screen.queryByRole("button")).not.toBeInTheDocument();

  rerender(<List count={34} />);
  expect(list().scrollTop).toBe(34 * ROW_PX - LIST_PX);
});

test("once the step ended, scrolled up, the button reads Latest", () => {
  const { rerender } = render(<List count={30} />);
  scrollUp();
  rerender(<List count={32} />);
  rerender(<List count={32} ended />);

  expect(screen.getByRole("button", { name: "Latest" })).toBeInTheDocument();
});

test("a jump to a row stops following, and the button brings the view back", () => {
  render(
    <VirtualList
      label="Log lines"
      count={30}
      estimate={ROW_PX}
      ended={false}
      scrollTo={2}
      renderRow={(index) => `line ${String(index + 1)}`}
    />,
  );
  expect(list().scrollTop).toBe(0);

  fireEvent.click(screen.getByRole("button", { name: "Latest" }));
  expect(list().scrollTop).toBe(bottom());
});
