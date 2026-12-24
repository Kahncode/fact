import { screen } from "@testing-library/react";
import { sse } from "msw";
import { expect, test, vi } from "vitest";

import type { Schemas } from "@/api/client";
import { UnresolvedBadge } from "@/components/shell/notifications";
import { useLiveUpdates } from "@/lib/live-updates";
import { renderWithQuery } from "@/test/render";
import { http, server } from "@/test/server";

// the stream's hints refetch at the end of a window: a short one here, their real lengths are `live-updates.refetch.test.tsx`'s
vi.mock("@/lib/refresh-times", async (original) => ({
  ...(await original<object>()),
  WINDOW_MS: { chat: 20, open: 20, count: 20, list: 20, insights: 20 },
}));

type Send = (change: Schemas["ChangeEvent"]) => void;

function LiveBadge() {
  useLiveUpdates(["home"]);
  return <UnresolvedBadge />;
}

// The count the API answers, and a way to push a change hint once the page's stream is open.
function serve(counts: number[]) {
  let calls = 0;
  let connected: (send: Send) => void = () => undefined;
  const stream = new Promise<Send>((resolve) => {
    connected = resolve;
  });
  server.use(
    http.get("/api/v1/notifications", ({ response }) =>
      response(200).json({ items: [], count: counts[Math.min(calls++, counts.length - 1)] ?? 0 }),
    ),
    sse(`${window.location.origin}/api/v1/stream`, ({ client }) => {
      connected((change) => {
        client.send({ data: JSON.stringify(change) });
      });
    }),
  );
  return stream;
}

test("the badge shows the unresolved count and follows the stream's notification changes", async () => {
  const stream = serve([3, 4]);

  renderWithQuery(<LiveBadge />);

  expect(await screen.findByTestId("unresolved-badge")).toHaveTextContent("3");
  const send = await stream;
  send({ type: "notification", id: "7", project: "demo" });
  await expect.poll(() => screen.getByTestId("unresolved-badge").textContent).toBe("4"); // at the end of the window the stream coalesces its hints in
});

test("everything refetches once a lost stream is back", async () => {
  let connections = 0;
  server.use(
    http.get("/api/v1/notifications", ({ response }) =>
      response(200).json({ items: [], count: connections > 1 ? 2 : 1 }),
    ),
    sse(`${window.location.origin}/api/v1/stream`, ({ client }) => {
      connections += 1;
      // MSW answers the request once something is sent. A short retry, so it reconnects at once.
      client.send({ retry: 10 });
      if (connections === 1) {
        client.close(); // as the API ends the stream of a client that fell behind
      }
    }),
  );

  renderWithQuery(<LiveBadge />);

  await expect.poll(() => screen.queryByTestId("unresolved-badge")?.textContent).toBe("2");
});
