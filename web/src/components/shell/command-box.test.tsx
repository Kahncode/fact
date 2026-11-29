import { fireEvent, screen } from "@testing-library/react";
import { expect, test } from "vitest";

import { CommandBox } from "@/components/shell/command-box";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

const TASK = {
  key: "gh:acme/app#12",
  title: "Search box",
  project: "acme",
  can_start: true,
};

test("typing a task key finds the task, and Enter opens its page", async () => {
  const queries: string[] = [];
  server.use(
    http.get("/api/v1/search", ({ query, response }) => {
      queries.push(query.get("q") ?? "");
      return response(200).json({ projects: [], tasks: [TASK], runs: [] });
    }),
  );
  const { router } = renderWithRouter(<CommandBox />);
  const box = await screen.findByRole("combobox", { name: "Search" });

  fireEvent.focus(box);
  fireEvent.change(box, { target: { value: "#12" } });

  const option = await screen.findByRole("option", { name: /Tasks\s*gh:acme\/app#12/ });
  expect(option).toHaveTextContent("Search box");
  expect(screen.getByRole("option", { name: /Start a run for gh:acme\/app#12/ })).toBeVisible();
  expect(queries).toEqual(["#12"]);

  fireEvent.keyDown(box, { key: "ArrowDown" }); // past the start action, to the task
  fireEvent.keyDown(box, { key: "Enter" });
  await expect
    .poll(() => router.state.location.pathname)
    .toBe(`/acme/tasks/${encodeURIComponent(TASK.key)}`);
});

test("Ctrl+K focuses the box from anywhere, and it lists the actions before any text", async () => {
  renderWithRouter(<CommandBox />);
  const box = await screen.findByRole("combobox", { name: "Search" });

  fireEvent.keyDown(document.body, { key: "k", ctrlKey: true });

  expect(box).toHaveFocus();
  expect(screen.getByRole("option", { name: /Go to Projects/ })).toBeVisible();
});
