import { sse } from "msw";
import { afterEach, expect, test, vi } from "vitest";

import { useDesktopNotifications } from "@/lib/desktop-notifications";
import { useLiveUpdates } from "@/lib/live-updates";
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
  useLiveUpdates();
  useDesktopNotifications();
  return null;
}

test("a notification created while the app is open shows on the desktop, and clicking it opens it", async () => {
  vi.stubGlobal("Notification", FakeNotification);
  const before = notification({ id: 1, title: "already there" });
  const created = notification({ id: 2, title: "gh:Kahncode/fact#30 failed", kind: "run_failed" });
  let items = [before];
  let lists = 0;
  let send: (() => void) | undefined;
  server.use(
    http.get("/api/v1/notifications", ({ response }) => {
      lists += 1;
      return response(200).json(items);
    }),
    http.get("/api/v1/projects", ({ response }) =>
      response(200).json([
        {
          id: 1,
          name: "demo",
          home_repo: "o/demo",
          path: null,
          paused: false,
          repositories: [],
          held: [],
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
  await expect.poll(() => lists > 0 && send !== undefined).toBe(true); // the app opened, its stream too
  items = [created, before];
  send?.();

  await expect.poll(() => shown.map((each) => each.title)).toEqual(["gh:Kahncode/fact#30 failed"]);
  shown[0]?.onclick?.();
  await expect.poll(() => router.state.location.href).toBe("/demo/inbox?item=2");
});
