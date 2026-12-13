import { fireEvent, screen, within } from "@testing-library/react";
import { expect, test } from "vitest";

import { Harness, serve } from "@/routes/run.fixtures";
import { renderWithRouter } from "@/test/render";

test("a row of the steps table opens the side panel with a tab per attempt of its stage", async () => {
  serve();
  renderWithRouter(<Harness />);

  const steps = await screen.findByRole("table", { name: "Steps" });
  const rows = within(steps).getAllByRole("row").slice(1);
  expect(rows.map((row) => row.dataset.step)).toEqual(["s1", "s2", "s3"]); // in the order they ran
  const first = rows[0];
  if (!first) throw new Error("no step row");
  fireEvent.click(within(first).getByText("Passed")); // anywhere in the row

  const panel = screen.getByRole("complementary", { name: "Step Implement" });
  const attempts = within(panel).getByRole("tablist", { name: "Attempts" });
  const tabs = within(attempts).getAllByRole("tab");
  expect(tabs.map((tab) => tab.textContent)).toEqual(["Attempt 1", "Attempt 2"]);
  expect(tabs[0]).toHaveAttribute("aria-selected", "true");
  expect(within(panel).getByRole("tabpanel", { name: "Attempt 1" })).toHaveTextContent(
    "claude-code · sonnet",
  );

  fireEvent.click(within(panel).getByRole("tab", { name: "Attempt 2" }));
  expect(within(panel).getByRole("tab", { name: "Attempt 2" })).toHaveAttribute(
    "aria-selected",
    "true",
  );
  const second = within(panel).getByRole("tabpanel", { name: "Attempt 2" });
  expect(second).toHaveTextContent("claude-code · opus");
  expect(second).toHaveTextContent("Running");
});

test("a graph node opens the side panel at its stage's latest attempt", async () => {
  serve();
  renderWithRouter(<Harness />);

  const graph = await screen.findByRole("region", { name: "Run graph" });
  fireEvent.click(within(graph).getByRole("button", { name: /^Implement, Running, 2 attempts/ }));

  const panel = screen.getByRole("complementary", { name: "Step Implement" });
  expect(within(panel).getByRole("tab", { name: "Attempt 2" })).toHaveAttribute(
    "aria-selected",
    "true",
  );
});

test("the open step closes on Escape and on a click on its row again, once its closing has played", async () => {
  serve();
  renderWithRouter(<Harness />);

  const steps = await screen.findByRole("table", { name: "Steps" });
  const row = () => within(steps).getAllByRole("row")[1];
  const open = () => {
    const first = row();
    if (!first) throw new Error("no step row");
    fireEvent.click(within(first).getByText("Passed"));
  };
  open();
  expect(screen.getByRole("complementary", { name: "Step Implement" })).toBeInTheDocument();
  fireEvent.keyDown(document, { key: "Escape" });
  await expect
    .poll(() => screen.queryByRole("complementary", { name: "Step Implement" }))
    .toBeNull();

  open();
  expect(screen.getByRole("complementary", { name: "Step Implement" })).toBeInTheDocument();
  open(); // the open row again
  await expect
    .poll(() => screen.queryByRole("complementary", { name: "Step Implement" }))
    .toBeNull();
});
