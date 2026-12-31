import { fireEvent, screen, within } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";

import { OpenInbox, reads, serve, unresolvedList } from "@/components/inbox/inbox.fixtures";
import { NARROW_QUERY } from "@/lib/narrow";
import { notification } from "@/test/fixtures";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// The Inbox's search (docs/spec/ui-inbox.md, Search).

afterEach(() => {
  vi.unstubAllGlobals();
});

/** A question about "Plan the login", then a failed run of a task the mirror does not hold: news. */
const items = () => [
  notification({ id: 1, human_need: "instruction", created_at: "2026-11-29T10:00:00Z" }),
  notification({
    id: 2,
    notification_type: "run_failed",
    informs: true,
    gate_id: null,
    severity: "error",
    task_key: "gh:Kahncode/fact#31",
    title: "gh:Kahncode/fact#31 failed",
    created_at: "2026-11-29T09:00:00Z",
  }),
];
const field = () => screen.findByRole("searchbox", { name: "Search the inbox" });
const type = async (value: string) => fireEvent.change(await field(), { target: { value } });
const rows = async () =>
  (await within(await unresolvedList()).findAllByRole("button")).map((row) => row.textContent);

test("a search that leaves the open item out keeps it in the pane, and reads no other", async () => {
  serve(items());
  renderWithRouter(<OpenInbox />);
  const pane = await screen.findByRole("complementary", { name: "Inbox item" });
  fireEvent.change(within(pane).getByLabelText("Your answer"), { target: { value: "half" } });

  await type("#31");
  await expect.poll(rows).toEqual([expect.stringContaining("Run failed")]);
  expect(await screen.findByRole("button", { name: "Errors 1" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Needs instruction 0" })).toBeInTheDocument();
  await type("kafka");
  expect(await screen.findByText('No item matches "kafka"')).toBeInTheDocument();
  expect(screen.getByLabelText("Your answer")).toHaveValue("half"); // the same item, as it was
  expect(reads).toEqual([1]);

  fireEvent.click(screen.getByRole("button", { name: "Clear filters" }));
  await expect.poll(async () => (await rows()).length).toBe(2);
  expect(await field()).toHaveValue("");
});

test("typing with nothing open opens nothing; a filter chosen then does", async () => {
  serve(items());
  renderWithRouter(<OpenInbox q="kafka" />);
  await screen.findByText('No item matches "kafka"');

  await type("#31");
  await expect.poll(rows).toHaveLength(1);
  expect(screen.queryByRole("complementary")).not.toBeInTheDocument();
  expect(reads).toEqual([]);
  fireEvent.click(screen.getByRole("button", { name: "Errors 1" }));
  expect(await screen.findByRole("complementary", { name: "Inbox item" })).toBeInTheDocument();
});

test("on a narrow window a button opens the field, and closing it clears the search", async () => {
  vi.stubGlobal("matchMedia", (query: string) => ({
    matches: query === NARROW_QUERY,
    addEventListener: () => undefined,
    removeEventListener: () => undefined,
  }));
  serve(items());
  renderWithRouter(<OpenInbox q="login" />);
  const button = await screen.findByRole("button", { name: "Search the inbox" });
  expect(await field()).toHaveValue("login"); // a link that carries a search shows it
  await expect.poll(rows).toHaveLength(1);

  fireEvent.click(button);
  expect(screen.queryByRole("searchbox")).not.toBeInTheDocument();
  expect(button).toHaveAttribute("aria-expanded", "false");
  await expect.poll(rows).toHaveLength(2);
  fireEvent.click(button);
  expect(await field()).toHaveValue("");
});

test("a project's problem shows in Home's Inbox only when its title matches, its count following", async () => {
  serve(items());
  const problem = { severity: "error" as const, more: 0, since: "2026-11-29T10:00:00Z" };
  server.use(
    http.get("/api/v1/problems-to-fix", ({ response }) =>
      response(200).json([
        { ...problem, project: "demo", headline: "No runner connected" },
        { ...problem, project: "login", headline: "`main` is red" },
      ]),
    ),
  );
  renderWithRouter(<OpenInbox home />);
  expect(await screen.findByRole("button", { name: "All 4" })).toBeInTheDocument();

  await type("Connected runner");
  expect(await screen.findByRole("button", { name: "All 1" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Errors 1" })).toBeInTheDocument();
  const problems = screen.getByRole("list", { name: "Project problems" });
  expect(within(problems).getByRole("link")).toHaveTextContent("No runner connected");
  await type("login"); // a project's name is not its problem's title
  await expect.poll(() => screen.queryByRole("list", { name: "Project problems" })).toBeNull();
});
