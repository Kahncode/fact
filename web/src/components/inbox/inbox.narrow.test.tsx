import { fireEvent, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import { OpenInbox, serve, unresolvedList } from "@/components/inbox/inbox.fixtures";
import { NARROW_QUERY } from "@/lib/narrow";
import { notification } from "@/test/fixtures";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// The Inbox on a narrow window (docs/spec/ui-inbox.md, On a narrow window): one pane at a time.

beforeEach(() => {
  vi.stubGlobal("matchMedia", (query: string) => ({
    matches: query === NARROW_QUERY,
    addEventListener: () => undefined,
    removeEventListener: () => undefined,
  }));
});
afterEach(() => {
  vi.unstubAllGlobals();
});

const QUESTION = {
  id: 1,
  human_need: "instruction",
  created_at: new Date(2026, 10, 29, 12).toISOString(),
} as const;
const HELD = {
  id: 2,
  notification_type: "task_held",
  task_key: "gh:Kahncode/fact#31",
  run_id: null,
  title: "gh:Kahncode/fact#31 is held",
  dedupe_key: "held:31",
  created_at: new Date(2026, 10, 29, 11).toISOString(),
} as const;

const page = () => screen.findByRole("region", { name: "Inbox item" });

test("nothing opens by itself; an answer opens the next item, and the list after the last", async () => {
  serve([
    notification(QUESTION),
    notification({ ...QUESTION, ...HELD, notification_type: "error" }),
  ]);
  renderWithRouter(<OpenInbox />);

  const rows = await within(await unresolvedList()).findAllByRole("button");
  expect(rows).toHaveLength(2);
  expect(screen.queryByRole("region", { name: "Inbox item" })).not.toBeInTheDocument();

  fireEvent.click(await screen.findByRole("button", { name: /Plan the login/ }));
  const item = await page();
  expect(screen.queryByRole("region", { name: "Inbox items" })).not.toBeInTheDocument();
  expect(await within(item).findByRole("heading", { level: 1 })).toHaveTextContent(
    "Plan the login",
  );
  fireEvent.change(within(item).getByLabelText("Your answer"), { target: { value: "yes" } });
  fireEvent.click(within(item).getByRole("button", { name: /Answer/ }));
  expect(await screen.findByRole("link", { name: "demo#31" })).toBeInTheDocument();
});

test("a held task released leads to the next item, and after the last one to the list", async () => {
  const items = [
    notification({ ...HELD }),
    notification({ ...HELD, id: 3, task_key: "gh:Kahncode/fact#32", dedupe_key: "held:32" }),
  ];
  serve(items);
  server.use(
    http.post("/api/v1/projects/{project}/tasks/{key}/release", ({ params, response }) => {
      const released = items.find((item) => item.task_key === params.key);
      if (released) released.resolved_at = "2026-11-29T13:00:00Z";
      return response.untyped(Response.json({}));
    }),
  );
  renderWithRouter(<OpenInbox />);
  const [first] = await within(await unresolvedList()).findAllByRole("button");
  if (first) fireEvent.click(first);

  expect(await screen.findByRole("link", { name: "demo#31" })).toBeInTheDocument();
  await screen.findByRole("button", { name: "Done" });
  fireEvent.click(screen.getByRole("button", { name: "Done" }));
  expect(await screen.findByRole("link", { name: "demo#32" })).toBeInTheDocument();
  fireEvent.click(await screen.findByRole("button", { name: "Done" }));
  expect(await screen.findByText("Nothing in your inbox")).toBeInTheDocument();
});

test("a question's Stop is behind `⋯`, Answer and Chat in view", async () => {
  serve([notification(QUESTION)]);
  renderWithRouter(<OpenInbox item={1} />);

  const card = await screen.findByRole("region", { name: "Needs you" });
  expect(within(card).getByRole("button", { name: /^Answer/ })).toBeInTheDocument();
  expect(within(card).getByRole("button", { name: "Chat" })).toBeInTheDocument();
  expect(within(card).queryByRole("button", { name: /^Stop/ })).not.toBeInTheDocument();
  fireEvent.click(within(card).getByRole("button", { name: "More actions" }));
  fireEvent.click(
    within(screen.getByRole("dialog", { name: "More actions" })).getByRole("button", {
      name: /^Stop/,
    }),
  );
  expect(await within(card).findByRole("button", { name: "Stop run" })).toBeInTheDocument();
});

test("a notice says its own title and its message under the task's title", async () => {
  serve([
    notification({
      ...QUESTION,
      notification_type: "step_notice",
      informs: true,
      gate_id: null,
      human_need: null,
      title: "The preview is up",
      body: "It stays for a day.",
    }),
  ]);
  renderWithRouter(<OpenInbox item={1} />);

  const item = await page();
  expect(await within(item).findByRole("heading", { name: "Plan the login" })).toBeInTheDocument();
  expect(within(item).getByText("The preview is up")).toBeInTheDocument();
  expect(within(item).getByText("It stays for a day.")).toBeInTheDocument();
});
