import { fireEvent, screen, within } from "@testing-library/react";
import { useState } from "react";
import { expect, test } from "vitest";

import { Shortcuts } from "@/components/shell/shortcuts-help";
import { useShortcuts } from "@/lib/shortcuts";
import { renderWithRouter } from "@/test/render";

/** A page with a key of its own, as the inbox registers its keys. */
function PageKeys() {
  useShortcuts("Inbox", [{ keys: ["a"], label: "Approve", run: () => undefined }]);
  return <input aria-label="Field" />;
}

function Shell({ project }: { project: string | undefined }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <p>A page</p>
      <PageKeys />
      <Shortcuts project={project} open={open} onOpenChange={setOpen} />
    </>
  );
}

async function renderShortcuts(project: string | undefined) {
  const rendered = renderWithRouter(<Shell project={project} />);
  await screen.findByText("A page"); // the router mounted, with the keys registered
  return rendered;
}

test("`?` opens the sheet with the keys of every page and of this one, and Escape closes it", async () => {
  await renderShortcuts("demo");

  fireEvent.keyDown(document.body, { key: "?" });

  const sheet = await screen.findByRole("dialog", { name: "Keyboard shortcuts" });
  const sections = within(sheet).getAllByRole("region");
  expect(sections.map((section) => section.getAttribute("aria-label"))).toEqual([
    "Everywhere",
    "Inbox",
  ]);
  expect(within(sections[0] ?? sheet).getByText("Go to Insights")).toBeInTheDocument();
  expect(
    within(sections[1] ?? sheet)
      .getAllByRole("definition")
      .map((dd) => dd.textContent),
  ).toEqual(["Approve"]);
  fireEvent.keyDown(document.body, { key: "Escape" });
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
});

test.each([
  ["demo", "h", "/demo"],
  ["demo", "i", "/demo/inbox"],
  ["demo", "t", "/demo/tasks"],
  ["demo", "r", "/demo/runs"],
  ["demo", "n", "/demo/insights"],
  ["demo", "s", "/demo/settings"],
  [undefined, "r", "/runs"],
  [undefined, "t", "/projects"],
  [undefined, "s", "/settings"],
])("in project %s, `g` then `%s` goes to %s", async (project, key, path) => {
  const { router } = await renderShortcuts(project);
  fireEvent.keyDown(document.body, { key: "g" });
  fireEvent.keyDown(document.body, { key });

  await expect.poll(() => router.state.location.pathname).toBe(path);
});

test("the second key alone does nothing, and no key acts while typing in a field", async () => {
  const { router } = await renderShortcuts("demo");
  const field = screen.getByRole("textbox", { name: "Field" });

  fireEvent.keyDown(document.body, { key: "t" });
  fireEvent.keyDown(field, { key: "g" });
  fireEvent.keyDown(field, { key: "t" });
  fireEvent.keyDown(field, { key: "?" });

  expect(router.state.location.pathname).toBe("/");
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
});

test("while the sheet is open, the page's keys wait, even with the focus left on the page's body", async () => {
  const { router } = await renderShortcuts("demo");
  fireEvent.keyDown(document.body, { key: "?" });
  await screen.findByRole("dialog", { name: "Keyboard shortcuts" });

  fireEvent.keyDown(document.body, { key: "g" });
  fireEvent.keyDown(document.body, { key: "r" });

  expect(router.state.location.pathname).toBe("/");
});
