import { fireEvent, screen } from "@testing-library/react";
import { expect, test } from "vitest";

import { Shortcuts } from "@/components/shell/shortcuts-help";
import { renderWithRouter } from "@/test/render";

async function renderShortcuts() {
  const rendered = renderWithRouter(
    <>
      <p>A page</p>
      <Shortcuts project="demo" />
    </>,
  );
  await screen.findByText("A page"); // the router mounted, with the listener
  return rendered;
}

test("`?` opens the shortcuts help and Escape closes it", async () => {
  await renderShortcuts();

  fireEvent.keyDown(document.body, { key: "?" });

  const help = await screen.findByRole("dialog", { name: "Keyboard shortcuts" });
  expect(help).toHaveTextContent("Go to the Inbox");
  fireEvent.keyDown(document.body, { key: "Escape" });
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
});

test("`g` then `t` goes to the project's Tasks tab; the second key alone does nothing", async () => {
  const { router } = await renderShortcuts();

  fireEvent.keyDown(document.body, { key: "r" });
  expect(router.state.location.pathname).toBe("/");
  fireEvent.keyDown(document.body, { key: "g" });
  fireEvent.keyDown(document.body, { key: "t" });

  await expect.poll(() => router.state.location.pathname).toBe("/demo/tasks");
});
