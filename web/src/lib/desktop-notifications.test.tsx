import { useIsFetching } from "@tanstack/react-query";
import { screen } from "@testing-library/react";
import { sse } from "msw";
import { afterEach, expect, test, vi } from "vitest";

import { useDesktopNotifications } from "@/lib/desktop-notifications";
import { COALESCE_MS, useLiveUpdates } from "@/lib/live-updates";
import { notification } from "@/test/fixtures";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

const shown: FakeNotification[] = [];

class FakeNotification {
  static permission: NotificationPermission = "granted";
  onclick: (() => void) | null = null;
  constructor(
    readonly title: string,
    readonly options?: NotificationOptions,
  ) {
    shown.push(this);
  }
  close() {
    return undefined;
  }
}

afterEach(() => {
  shown.length = 0;
  vi.unstubAllGlobals();
});

function Desktop() {
  useLiveUpdates(["home"]);
  useDesktopNotifications();
  // Rendered once the first lists are in and the hook has taken their newest id as already seen: a change hint sent
  // earlier would refetch them first, and what they then hold would count as there before the app opened.
  return useIsFetching() === 0 ? <p>settled</p> : null;
}

/** Waits until the app has opened its stream and read what was there before it. */
async function opened(lists: () => number, send: () => (() => void) | undefined) {
  await expect.poll(() => lists() > 0 && send() !== undefined).toBe(true);
  await screen.findByText("settled");
}

function serveStream(onOpen: (send: () => void) => void) {
  server.use(
    http.get("/api/v1/projects", ({ response }) => response(200).json([])),
    sse(`${window.location.origin}/api/v1/stream`, ({ client }) => {
      onOpen(() => {
        client.send({ data: JSON.stringify({ type: "notification", id: "1", project: "demo" }) });
      });
      client.send({ retry: 10_000 });
    }),
  );
}

test("more new notifications than one page all show, paged back to the last one seen", async () => {
  vi.stubGlobal("Notification", FakeNotification);
  let items = [notification({ id: 1, title: "already there" })];
  let lists = 0;
  let send: (() => void) | undefined;
  serveStream((each) => {
    send = each;
  });
  server.use(
    http.get("/api/v1/notifications", ({ request, response }) => {
      lists += 1;
      const query = new URL(request.url).searchParams;
      const offset = Number(query.get("offset") ?? 0);
      const page = items.slice(offset, offset + Number(query.get("limit")));
      return response(200).json({ items: page, count: items.length });
    }),
  );

  renderWithRouter(<Desktop />);
  await opened(
    () => lists,
    () => send,
  );
  const created = Array.from({ length: 45 }, (_, at) =>
    notification({ id: 46 - at, title: `new ${String(46 - at)}` }),
  );
  items = [...created, ...items]; // newest first, 45 new over three pages
  send?.();

  await expect.poll(() => shown.length, { timeout: COALESCE_MS + 2_000 }).toBe(45); // the hint refetches at the end of its window
  expect(shown.map((each) => each.title)).toEqual(
    Array.from({ length: 45 }, (_, at) => `new ${String(at + 2)}`),
  );
});

test("a notification created while the app is open shows on the desktop, and clicking it opens it", async () => {
  vi.stubGlobal("Notification", FakeNotification);
  const before = notification({ id: 1, title: "already there" });
  const created = notification({
    id: 2,
    title: "gh:Kahncode/fact#30 failed",
    notification_type: "run_failed",
  });
  let items = [before];
  let lists = 0;
  let send: (() => void) | undefined;
  server.use(
    http.get("/api/v1/notifications", ({ response }) => {
      lists += 1;
      return response(200).json({ items, count: items.length });
    }),
    http.get("/api/v1/projects", ({ response }) =>
      response(200).json([
        {
          id: 1,
          name: "demo",
          home_repo: "o/demo",
          status: "active",
          path: null,
          paused: false,
          repositories: [],
          held: [],
          visibility: "private",
          access: "write",
          open_runs: 0,
          quiet: false,
          first_sync_requested: false,
        },
      ]),
    ),
    sse(`${window.location.origin}/api/v1/stream`, ({ client }) => {
      send = () => {
        client.send({ data: JSON.stringify({ type: "notification", id: "2", project: "demo" }) });
      };
      client.send({ retry: 10_000 });
    }),
  );

  const { router } = renderWithRouter(<Desktop />);
  await opened(
    () => lists,
    () => send,
  );
  items = [created, before];
  send?.();

  await expect
    .poll(() => shown.map((each) => each.title), { timeout: COALESCE_MS + 2_000 })
    .toEqual(["gh:Kahncode/fact#30 failed"]);
  shown[0]?.onclick?.();
  await expect.poll(() => router.state.location.href).toBe("/projects/demo/inbox?item=2");
});
