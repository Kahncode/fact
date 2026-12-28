import { fireEvent, screen, within } from "@testing-library/react";

/** Opens the `⋯` menu of the page, or of `inside` (a card, a composer), and returns queries on its rows. */
export async function openMore(inside?: HTMLElement) {
  const scope = inside ? within(inside) : screen;
  fireEvent.click(await scope.findByRole("button", { name: "More actions" }));
  return within(scope.getByRole("dialog", { name: "More actions" }));
}
