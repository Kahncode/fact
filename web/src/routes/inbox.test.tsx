import { fireEvent, screen, within } from "@testing-library/react";
import { expect, test } from "vitest";

import { inboxPage } from "@/components/inbox/inbox.server.fixtures";
import { notification } from "@/test/fixtures";
import { renderAt, serve } from "@/test/public-view";
import { http, server } from "@/test/server";

// What the Inbox's list shows is in its address, beside the opened item (docs/spec/ui-inbox.md, The list).

const failed = (id: number) =>
  notification({
    id,
    project_id: 1,
    run_id: null,
    gate_id: null,
    notification_type: "error",
    severity: "error",
    read_at: "2026-11-29T09:00:00Z",
    task_key: null,
    title: `login ${String(id)}`,
  });

test("an address keeps the list's choices as an item opens, and a choice adds no history entry", async () => {
  serve("viewer");
  const asked: Record<string, string>[] = [];
  server.use(
    http.get("/api/v1/projects/{project}/inbox", ({ request, response }) => {
      const query = new URL(request.url).searchParams;
      asked.push(Object.fromEntries(query));
      return response(200).json(inboxPage([failed(1), failed(2)], [], query));
    }),
  );
  const router = renderAt("/projects/demo/inbox?q=login&filter=error&sort=newest&resolved=true");
  const chosen = { q: "login", filter: "error", sort: "newest", resolved: true };

  const list = await screen.findByRole("list", { name: "Items" });
  expect(asked[0]).toMatchObject({ ...chosen, resolved: "true" });
  fireEvent.click(within(list).getByRole("button", { name: /login 2/ }));
  await expect.poll(() => router.state.location.search).toEqual({ ...chosen, item: 2 });

  fireEvent.change(screen.getByRole("searchbox"), { target: { value: "12" } });
  await expect.poll(() => router.state.location.search).toEqual({ ...chosen, q: "12", item: 2 });
  fireEvent.click(screen.getByRole("button", { name: /^All/ }));
  await expect
    .poll(() => router.state.location.search)
    .toEqual({ q: "12", sort: "newest", resolved: true, item: 2 });
  expect(router.history.length).toBe(1);
});
